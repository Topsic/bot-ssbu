"""
Optimiseur Matériel Multi-Générations NVIDIA GeForce RTX (Turing, Ampere, Ada, Blackwell).
Calibré en priorité pour :
1. NVIDIA GeForce RTX 3050 Laptop GPU (Ampere SM 8.6, 4 Go / 6 Go GDDR6, 16-20 SMs) :
   - Chargement paresseux des noyaux (`CUDA_MODULE_LOADING=LAZY`) économisant ~300 Mo de VRAM
     pour laisser toute la marge nécessaire aux shaders Vulkan de Ryujinx sur 4 Go de VRAM.
   - Plafond VRAM sécurisé (65 % sur 4 Go), Tensor Cores TF32 + Mixed Precision BF16 sans underflow.
   - Suppression des barrières `cudaStreamSynchronize` de validation (`validate_args=False` -> gain ~15-20x).
   - Parallélisme auto-calibré : 32 arènes simultanées (n_steps=128, batch_size=1024).

2. NVIDIA GeForce RTX 5060 Laptop GPU (Blackwell SM 12.0 / sm_120, 8 Go GDDR7, Tensor Cores 5e Gén) :
   - Vérification native des noyaux Blackwell `sm_120` (CUDA 12.8+ / `cu128`).
   - Exploitation massive de la bande passante GDDR7 et du cache L2 : 64 arènes simultanées
     (n_steps=128, batch_size=2048), Tensor Cores TF32 + BF16 natif haute cadence.

Couvre également toutes les autres cartes NVIDIA RTX :
- RTX 20xx (Turing SM 7.5 : Tensor Cores FP16 + GradScaler, sans TF32)
- RTX 3060 / 3070 / 3080 / 3090 (Ampere SM 8.6)
- RTX 4050 / 4060 / 4070 / 4080 / 4090 (Ada Lovelace SM 8.9)
- RTX 5050 / 5070 / 5080 / 5090 (Blackwell SM 12.0)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional, Tuple

# Doit être défini avant l'initialisation complète des modules CUDA pour économiser ~300 Mo de VRAM (crucial sur RTX 3050 4 Go)
os.environ.setdefault("CUDA_MODULE_LOADING", "LAZY")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import torch
from torch.distributions import Distribution


@dataclass(frozen=True)
class RTXHardwareProfile:
    """Profil d'optimisation GPU auto-calibré selon l'architecture exacte de la carte RTX."""

    device_str: str
    gpu_name: str
    architecture: str
    compute_capability: Tuple[int, int]
    vram_gb: float
    sm_count: int
    supports_tf32: bool
    supports_bf16: bool
    amp_dtype_name: str               # "bfloat16", "float16" ou "float32"
    vram_fraction_cap: float          # Protège Ryujinx contre la saturation VRAM sur Laptop 4 Go
    recommended_league_envs: int      # Arènes parallèles pour 3_ENTRAINER_BOT_PRO.bat
    recommended_gui_envs: int         # Arènes parallèles pour l'onglet UI PyQt6
    recommended_n_steps: int          # Longueur de séquence LSTM par arène
    recommended_batch_size: int       # Taille mini-batch Tensor Cores
    online_rl_amp_enabled: bool       # Autocast BF16/FP16 ultra-rapide (< 1.2 ms) en match Live 60 FPS
    kernel_arch_compatible: bool      # True si le binaire PyTorch embarque sm_XX pour ce GPU
    diagnostic_note: str = ""

    @property
    def amp_dtype(self) -> torch.dtype:
        if self.amp_dtype_name == "bfloat16":
            return torch.bfloat16
        if self.amp_dtype_name == "float16":
            return torch.float16
        return torch.float32

    @property
    def short_label(self) -> str:
        if not self.device_str.startswith("cuda"):
            return "CPU"
        return (
            f"CUDA — {self.gpu_name} [{self.architecture} | "
            f"{self.vram_gb:.1f} Go VRAM | {self.amp_dtype_name.upper()}+{'TF32' if self.supports_tf32 else 'FP16'}]"
        )


def classify_rtx_profile_from_specs(
    gpu_name: str,
    major: int,
    minor: int,
    vram_gb: float,
    sm_count: int,
    compiled_archs: Optional[list[str]] = None,
    bf16_hw_ok: bool = True,
) -> RTXHardwareProfile:
    """
    Calcule les hyperparamètres matériels optimaux pour n'importe quelle carte NVIDIA RTX
    à partir de sa Compute Capability (SM major.minor), de sa VRAM et de son nombre de SMs.
    """
    name_lower = gpu_name.lower()

    # Identification précise de la génération d'architecture NVIDIA RTX
    if major >= 12 or (major == 10):
        arch = "Blackwell (RTX 50xx)"
    elif major == 8 and minor >= 9:
        arch = "Ada Lovelace (RTX 40xx)"
    elif major == 9:
        arch = "Hopper"
    elif major == 8:
        arch = "Ampere (RTX 30xx)"
    elif major == 7 and minor >= 5:
        arch = "Turing (RTX 20xx)"
    elif major == 7:
        arch = "Volta"
    else:
        arch = f"CUDA SM {major}.{minor}"

    supports_tf32 = major >= 8
    supports_bf16 = (major >= 8) and bf16_hw_ok
    if supports_bf16:
        amp_dtype_name = "bfloat16"
    elif major >= 7:
        amp_dtype_name = "float16"
    else:
        amp_dtype_name = "float32"

    # Vérification de compatibilité binaire CUDA (notamment sm_120 requis pour RTX 5060 Blackwell)
    kernel_ok = True
    note = ""
    if compiled_archs:
        target_sm = f"sm_{major}{minor}"
        target_major_prefix = f"sm_{major}"
        has_exact_or_major = any(
            a == target_sm or a.startswith(target_major_prefix) or a == f"compute_{major}{minor}"
            for a in compiled_archs
        )
        if not has_exact_or_major and major >= 12:
            # Une RTX 50xx Blackwell (sm_120) nécessite PyTorch compilé avec CUDA 12.8+ (cu128)
            kernel_ok = False
            note = (
                "GPU Blackwell RTX 50xx (sm_120) détecté sur un binaire PyTorch antérieur à CUDA 12.8 : "
                "relancez 1_INSTALLER_PREMIERE_FOIS.bat pour activer les noyaux cu128 natifs."
            )

    # -------------------------------------------------------------------------
    # CALIBRAGE FIN PAR MODÈLE / PALIER DE VRAM & STREAMING MULTIPROCESSORS
    # -------------------------------------------------------------------------
    is_3050 = "3050" in name_lower
    is_5060 = "5060" in name_lower

    if is_3050 or vram_gb <= 4.6:
        # Priorité #1 : RTX 3050 Laptop (4 Go GDDR6, 16 SMs) & GPU 4 Go
        # Réserve 35 % de la VRAM pour Windows 11 + Ryujinx Vulkan en simultané !
        vram_cap = 0.65
        league_envs = 32
        gui_envs = 16
        n_steps = 128          # 32 * 128 = 4 096 frames/rollout (divise tous les presets)
        batch_size = 1024      # 4 gros mini-batches Tensor Cores par époque (~95 Mo VRAM seulement)
        if not note:
            note = "Profil prioritaire RTX 3050 Laptop (VRAM protégée 65% pour Ryujinx + TF32/BF16 + 32 arènes)."
    elif is_5060 or (major >= 10 and vram_gb <= 9.0):
        # Priorité #2 : RTX 5060 Laptop (Blackwell SM 12.0, 8 Go GDDR7) & RTX 5050/5070 Laptop 8 Go
        vram_cap = 0.82
        league_envs = 64
        gui_envs = 32
        n_steps = 128          # 64 * 128 = 8 192 frames/rollout
        batch_size = 2048      # Exploite pleinement les Tensor Cores 5e Gén & la GDDR7
        if not note:
            note = "Profil prioritaire RTX 5060 Laptop Blackwell (GDDR7 + BF16/TF32 + 64 arènes haute cadence)."
    elif vram_gb <= 6.6:
        # Palier Laptop 6 Go (ex: RTX 3050 6 Go, RTX 3060 Laptop, RTX 4050 Laptop, RTX 2060)
        vram_cap = 0.75
        league_envs = 48 if major >= 8 else 32
        gui_envs = 24 if major >= 8 else 16
        n_steps = 128
        batch_size = 1536 if major >= 8 else 1024
        if not note:
            note = f"Profil RTX Laptop 6 Go ({arch}, {league_envs} arènes parallèles)."
    elif vram_gb <= 9.0:
        # Palier RTX 8 Go (ex: RTX 3060 Ti / 3070 Laptop / 4060 Laptop / 4070 Laptop / 2070 / 2080)
        vram_cap = 0.82
        league_envs = 64 if sm_count >= 24 else 48
        gui_envs = 32 if sm_count >= 24 else 24
        n_steps = 128
        batch_size = 2048 if sm_count >= 24 else 1536
        if not note:
            note = f"Profil RTX 8 Go ({arch}, {league_envs} arènes parallèles)."
    else:
        # Palier RTX Haut de Gamme 10-32 Go (RTX 3080/3090, 4070 Ti/4080/4090, 5070 Ti/5080/5090)
        vram_cap = 0.88
        league_envs = 64
        gui_envs = 32
        n_steps = 128
        batch_size = 2048
        if not note:
            note = f"Profil RTX Haute Capacité ({arch}, {vram_gb:.0f} Go VRAM, {league_envs} arènes)."

    return RTXHardwareProfile(
        device_str="cuda" if kernel_ok else "cpu",
        gpu_name=gpu_name,
        architecture=arch,
        compute_capability=(major, minor),
        vram_gb=round(vram_gb, 2),
        sm_count=sm_count,
        supports_tf32=supports_tf32 and kernel_ok,
        supports_bf16=supports_bf16 and kernel_ok,
        amp_dtype_name=amp_dtype_name if kernel_ok else "float32",
        vram_fraction_cap=vram_cap,
        recommended_league_envs=league_envs if kernel_ok else 8,
        recommended_gui_envs=gui_envs if kernel_ok else 4,
        recommended_n_steps=n_steps,
        recommended_batch_size=batch_size if kernel_ok else 256,
        online_rl_amp_enabled=kernel_ok,
        kernel_arch_compatible=kernel_ok,
        diagnostic_note=note,
    )


_CACHED_PROFILE: Optional[RTXHardwareProfile] = None


def get_optimal_rtx_profile(requested_device: str = "auto") -> RTXHardwareProfile:
    """
    Détecte le GPU NVIDIA actif, applique une seule fois tous les réglages bas-niveau CUDA/Tensor Cores,
    vérifie l'exécution réelle d'un noyau matriciel sur le GPU, et retourne le `RTXHardwareProfile`.
    """
    global _CACHED_PROFILE

    # Optimisation universelle #1 : supprime les 3 synchronisations GPU->CPU par frame dans MultiCategorical !
    Distribution.set_default_validate_args(False)

    req = (requested_device or "auto").strip().lower()
    if req == "cpu" or not torch.cuda.is_available():
        return RTXHardwareProfile(
            device_str="cpu",
            gpu_name="CPU",
            architecture="CPU Fallback",
            compute_capability=(0, 0),
            vram_gb=0.0,
            sm_count=os.cpu_count() or 4,
            supports_tf32=False,
            supports_bf16=False,
            amp_dtype_name="float32",
            vram_fraction_cap=1.0,
            recommended_league_envs=8,
            recommended_gui_envs=4,
            recommended_n_steps=128,
            recommended_batch_size=256,
            online_rl_amp_enabled=False,
            kernel_arch_compatible=True,
            diagnostic_note="Exécution CPU demandée ou aucun GPU NVIDIA CUDA détecté.",
        )

    if _CACHED_PROFILE is not None and req in ("auto", "gpu", "cuda", "cuda:0"):
        return _CACHED_PROFILE

    props = torch.cuda.get_device_properties(0)
    vram_gb = props.total_memory / (1024 ** 3)
    compiled_archs = []
    try:
        compiled_archs = list(torch.cuda.get_arch_list())
    except Exception:
        pass

    bf16_ok = False
    try:
        bf16_ok = bool(torch.cuda.is_bf16_supported())
    except Exception:
        pass

    profile = classify_rtx_profile_from_specs(
        gpu_name=props.name,
        major=props.major,
        minor=props.minor,
        vram_gb=vram_gb,
        sm_count=props.multi_processor_count,
        compiled_archs=compiled_archs,
        bf16_hw_ok=bf16_ok,
    )

    # Test réel d'exécution d'un micro-noyau sur le GPU (filet de sécurité absolu sur tout driver/GPU)
    if profile.device_str.startswith("cuda"):
        try:
            torch.backends.cudnn.benchmark = True
            if profile.supports_tf32:
                torch.backends.cuda.matmul.allow_tf32 = True
                torch.backends.cudnn.allow_tf32 = True
                torch.set_float32_matmul_precision("high")
            else:
                torch.backends.cuda.matmul.allow_tf32 = False
                if hasattr(torch.backends.cuda.matmul, "allow_fp16_reduced_precision_reduction"):
                    torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = True

            # Application du plafond VRAM (protège Ryujinx sur les RTX 3050 Laptop 4 Go)
            try:
                torch.cuda.set_per_process_memory_fraction(profile.vram_fraction_cap, 0)
            except Exception:
                pass

            # Micro-sonde Tensor Core / cuBLAS pour confirmer la compatibilité sm_XX réelle
            probe = torch.ones((4, 4), device="cuda", dtype=torch.float32)
            _ = (probe @ probe).sum().item()

            # Évite que PyTorch ne monopolise tous les coeurs CPU en attente active pendant les calculs GPU
            torch.set_num_threads(2)
        except Exception as exc:
            # Bascule propre sur CPU au lieu d'un crash brutal si le driver NVIDIA est obsolète
            profile = RTXHardwareProfile(
                device_str="cpu",
                gpu_name=props.name,
                architecture=profile.architecture,
                compute_capability=profile.compute_capability,
                vram_gb=profile.vram_gb,
                sm_count=profile.sm_count,
                supports_tf32=False,
                supports_bf16=False,
                amp_dtype_name="float32",
                vram_fraction_cap=1.0,
                recommended_league_envs=8,
                recommended_gui_envs=4,
                recommended_n_steps=128,
                recommended_batch_size=256,
                online_rl_amp_enabled=False,
                kernel_arch_compatible=False,
                diagnostic_note=f"Bascule CPU sécurisée (erreur noyau CUDA sur {props.name} : {exc})",
            )

    if req in ("auto", "gpu", "cuda", "cuda:0"):
        _CACHED_PROFILE = profile
    return profile
