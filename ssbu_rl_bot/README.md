# Tutoriel Complet — Bot IA Super Smash Bros. Ultimate sur Ryujinx (Édition Portable Windows 11)

Bienvenue dans le guide complet du **Bot IA Reinforcement Learning (`RecurrentPPO` + `LSTM`)** pour **Super Smash Bros. Ultimate (v13.0.3)** sur l'émulateur **Ryujinx** (Windows 11).

> **100 % Clé-en-main sur Windows 11 :** Aucun besoin d'avoir Python, Rust ou Visual Studio préinstallés sur le PC. Le plugin ARM64 Nintendo Switch (`prebuilt/`) et le modèle neuronal pré-entraîné (`checkpoints/base_policy.zip`) sont déjà inclus !

---

## Table des Matières
1. [Installation en 1 Clic sur un nouveau PC Windows 11](#1-installation-en-1-clic-sur-un-nouveau-pc-windows-11)
2. [Configurer les Manettes dans Ryujinx (Toi en J1 vs Bot en J2)](#2-configurer-les-manettes-dans-ryujinx-toi-en-j1-vs-bot-en-j2)
3. [Lancer un Match 1v1 contre le Bot (Étape par Étape)](#3-lancer-un-match-1v1-contre-le-bot-étape-par-étape)
4. [Comprendre et Utiliser les 4 Modes du Bot](#4-comprendre-et-utiliser-les-4-modes-du-bot)
5. [Programme Complet pour Entraîner un Bot Très Fort (Self-Play + Ryujinx Live)](#5-programme-complet-pour-entraîner-un-bot-très-fort-self-play--ryujinx-live)
6. [Dépannage Rapide (FAQ)](#6-dépannage-rapide-faq)

---

## 1. Installation en 1 Clic sur un nouveau PC Windows 11

1. Décompresse le dossier du projet où tu veux sur le PC (ex: `Bureau\ssbu_rl_bot` ou `Documents\ssbu_rl_bot`).
2. Double-clique sur **`1_INSTALLER_PREMIERE_FOIS.bat`** (accepte la fenêtre Administrateur Windows lorsqu'elle apparaît pour installer le pilote de manette virtuelle Xbox 360 **ViGEmBus**).
   Ce script installe automatiquement :
   - Un environnement Python 3.12 isolé (`.venv`) avec `PyTorch`, `Stable-Baselines3`, `sb3-contrib`, `Pymem`, `vgamepad` et `PyQt6`.
   - Le pilote Windows **`ViGEmBus`** (requis pour créer la manette virtuelle du bot).
   - Le runtime **`Skyline`** et le plugin RAM 60 FPS **`libssbu_ai_telemetry.nro`** directement dans ton `%APPDATA%\Ryujinx`.
   *(Note : Si Windows vient d'installer `ViGEmBus` pour la toute première fois et que la manette virtuelle n'apparaît pas immédiatement, redémarre une fois le PC).*
3. *(Cas particulier Ryujinx Portable)* : Si ton Ryujinx utilise un dossier `portable\` à côté de `Ryujinx.exe` au lieu de `%APPDATA%\Ryujinx`, clique simplement sur le bouton **`📦 Installer Plugin Skyline dans Ryujinx...`** dans la fenêtre du Bot et sélectionne ton dossier `portable` !

---

## 2. Configurer les Manettes dans Ryujinx (Toi en J1 vs Bot en J2)

> **Important :** Ouvre toujours le Bot **avant** de configurer les manettes dans Ryujinx, car c'est l'ouverture du Bot qui branche la manette virtuelle `XInput Controller` dans Windows !

1. Double-clique sur **`2_LANCER_LE_BOT.bat`** pour ouvrir l'interface du Bot.
   - Vérifie que la ligne Gamepad affiche : `✅ Xbox 360 Virtuelle active (ViGEmBus)`.
2. Ouvre **Ryujinx** :
   - Fais un **Clic droit** sur *Super Smash Bros. Ultimate* -> **`Gérer les Mods`** (*Manage Mods*) -> vérifie que **`skyline`** est bien **coché**, puis sauvegarde.
   - Va dans **`Options`** -> **`Paramètres`** (*Settings*) -> **`Contrôles`** (*Input*) :
     - **Onglet `Player 1` (TOI)** : Sélectionne ta vraie manette (ex: `PS4 Controller (0)`, `DualSense`, etc.) ou ton Clavier, en type **`Pro Controller`**.
     - **Onglet `Player 2` (LE BOT IA)** :
       - Périphérique d'entrée (*Input Device*) : Sélectionne **`XInput Controller (0)`** *(la manette Xbox virtuelle créée par le Bot)*.
       - Type de manette (*Controller Type*) : **`Pro Controller`**.
       - Si les touches sont vides (`Unbound`), clique sur **`Charger` (*Load*)** pour remplir le profil par défaut, puis clique sur **`Appliquer` / `Sauvegarder`**.

---

## 3. Lancer un Match 1v1 contre le Bot (Étape par Étape)

1. Dans la colonne de gauche de la fenêtre du Bot :
   - **Source** : `Ryujinx.exe (RAM Pymem 60 FPS Live)`
   - **Slot Bot** : Passe-le sur **`Joueur 2 (Player2)`** *(indispensable si tu joues en Joueur 1 !)*.
   - **Mapping** : `Nintendo Positionnel (Config.json)`.
   - **Mode d'IA** : Choisis `Mode 1 : God Mode`, `Mode 2 : Human-Like` ou `Mode 3 : Adaptive Coaching`.
2. **Lance Super Smash Bros. Ultimate (v13.0.3)** dans Ryujinx :
   - Regarde les FPS tout en bas de Ryujinx : s'ils dépassent **60 FPS** (`Unbounded`), appuie sur **`F1`** (ou clique sur `VSync` en bas de Ryujinx) pour verrouiller le jeu à **60.00 FPS**.
   - Va dans **`Smash`** -> **`Combat`** (ex: 3 Vies, Sans Objets) -> choisis **Champ de bataille** (*Battlefield*) ou **Destination Finale**.
3. **À l'écran de sélection des personnages** :
   - Choisis ton personnage avec ta manette en **J1**.
   - Passe la case du Joueur 2 sur **`J2` / `P2` (Humain — surtout pas `ORD` / `CPU` !)** en cliquant sur `ORD` avec ton gant J1 si nécessaire.
   - Dans la fenêtre du Bot en bas à gauche (`4. Télécommande Menu SSBU`), clique sur **`🤖 Activer J2 (L+R) & Auto-Choisir un Perso`** (ou utilise `◀ ▲ ▼ ▶` + `A Valider`) : Ryujinx revient automatiquement au premier plan et la main `J2` choisit son combattant !
   - Lance le match (`+` / `Options` sur ta manette J1).
4. **Dès que le combat démarre (`3, 2, 1, PARTEZ !`)** :
   - Dans la fenêtre du Bot, clique sur **`Lier à Ryujinx.exe & Tester vgamepad`** -> la ligne **RAM** passe au vert (`Connecté à Ryujinx RAM`).
   - Clique sur **`▶ Démarrer le Bot (60 FPS)`** : Ryujinx revient automatiquement au premier plan et le Bot t'affronte en direct !
   - *(À la fin du combat, clique sur **`■ Arrêter`** avant de naviguer dans les menus).*

---

## 4. Comprendre et Utiliser les 4 Modes du Bot

Tu peux basculer entre les 4 modes **en plein match** :

- **Mode 1 — `God Mode (1-Frame Parfait)`** : Réaction en **1 frame** (16.6 ms), politique 100 % déterministe. Réussit 100 % de ses *Perfect Parries*, *Techs au sol / Wall-Techs*, *Recoveries Sweetspot*, punitions *Two-Frame* au rebord et *Out-of-Shield*.
- **Mode 2 — `Human-Like Mode (Lag 12-18 frames)`** : Ajoute un temps de réaction humain réaliste (200–300 ms réglable) + un bruit moteur continu sur le stick gauche (micro-erreurs de spacing) et des combos variés parfois sous-optimaux.
- **Mode 3 — `Adaptive Coaching Mode (Online RL + DDA)`** :
  - **Analyseur d'Habitudes Live** : Traque tes réflexes défensifs (*Roll-In*, *Spot-Dodge*, *Shield Camp*, *Jump Out*). Dès qu'une habitude dépasse **52 %**, le Bot la pré-punit (`HABIT HARD-READ PUNISH`) et affiche un conseil en jaune pour t'aider à corriger ton défaut !
  - **Dynamic Difficulty Adjustment (DDA)** : Calibre automatiquement son niveau en temps réel pour rester toujours légèrement meilleur que toi sans t'écraser 3-0.
- **Mode 4 — `Live Pro Training (1-Frame + Online RL Auto-Save)`** :
  - Combine la **pleine puissance 1-Frame sans aucun handicap** avec **l'apprentissage Online PPO en direct** sur le vrai moteur de Super Smash Bros. Ultimate et sauvegarde automatiquement ses progrès dans `checkpoints/base_policy.zip` !

---

## 5. Programme Complet pour Entraîner un Bot Très Fort (Self-Play + Ryujinx Live)

Pour transformer le bot en monstre compétitif, combine ces **2 méthodes complémentaires** :

### Étape A : La Ligue d'Entraînement 4-Phases + Self-Play sur GPU NVIDIA RTX (`3_ENTRAINER_BOT_PRO.bat`)
Double-clique simplement sur **`3_ENTRAINER_BOT_PRO.bat`**. L'optimiseur matériel (`src/brain/rtx_gpu_optimizer.py`) détecte automatiquement l'architecture exacte de ta carte **NVIDIA GeForce RTX** :
- **RTX 3050 Laptop (Ampere SM 8.6, 4–6 Go GDDR6)** : Chargement CUDA paresseux (`LAZY`, -300 Mo VRAM), plafond VRAM à **65 %** pour ne jamais saturer Ryujinx Vulkan en parallèle, Tensor Cores `TF32` + `BF16`, **32 arènes parallèles** (`batch_size=1024`, > 2 300 FPS).
- **RTX 5060 Laptop & RTX 50xx (Blackwell SM 12.0 `sm_120`, 8+ Go GDDR7)** : Noyaux natifs **CUDA 12.8 (`cu128`)**, Tensor Cores 5e Gén `BF16` + `TF32`, **64 arènes parallèles** (`batch_size=2048`, Self-Play GPU entièrement batché).
- **RTX 20xx (Turing SM 7.5)** & **RTX 40xx (Ada Lovelace SM 8.9)** : Auto-calibrage dédié (`FP16 + GradScaler` sur RTX 20xx, `BF16 + TF32` sur RTX 40xx, bascule CPU sécurisée si aucun GPU NVIDIA n'est présent).

Les 4 phases d'entraînement progressives :
1. **Phase 1 (Survie & Edgeguard)** : 55 % d'éjections profondes off-stage face à un *Edgeguarder* qui cherche le spike et le Two-Frame.
2. **Phase 2 (Bouclier, Parry & Out-of-Shield)** : Pression rapprochée intense contre un style *Aggressive Rushdown* pour automatiser les *Perfect Parries* et punitions *OoS*.
3. **Phase 3 (Neutral, Grabs & Combos)** : Affronte simultanément des *Shield Campers* (force l'usage du **Grab** et des combos post-projection), des *Habit Rollers* et des *Spacers*.
4. **Phase 4 (Ligue Self-Play Neuronal)** : Le bot affronte **ses propres clones neuronaux** (comme AlphaStar / OpenAI Five) tout en conservant les 5 styles adverses pour éliminer toute faiblesse.
- Choisis l'option **`[3] Elite (~12 min)`** ou laisse tourner **`[4] Nuit Complète (~50 min, 1.23 million de frames)`** pour obtenir une politique ultra-solide !

### Étape B : L'Entraînement Réel dans Ryujinx contre un CPU Niveau 9 (Méthode Turbo !)
Une fois la Ligue terminée, affine le bot sur les **vraies hitboxes exactes de ton personnage préféré** dans SSBU v13.0.3 :
1. Dans SSBU sur Ryujinx, crée une règle **99 Vies (99 Stocks), Sans Objets, Terrain Champ de Bataille / Destination Finale**.
2. À l'écran des personnages :
   - Mets **`Joueur 1` = `ORD` (`CPU`) Niveau 9** (ex: Lucina, Fox, Wolf, Mario ou Kazuya Niv.9).
   - Mets **`Joueur 2` = `J2` (Le Bot)**.
3. Dans la fenêtre du Bot :
   - Sélectionne **`Slot Bot : Joueur 2 (Player2)`**.
   - Sélectionne **`Mode 4 : Live Pro Training (1f + Online RL vs CPU Niv.9)`**.
4. Lance le match de 99 vies, clique sur **`Lier à Ryujinx.exe`** puis **`▶ Démarrer le Bot (60 FPS)`**.
5. **Astuce Turbo** : Appuie sur **`F1`** dans Ryujinx pour passer la VSync en **`Unbounded`** -> le match tourne en accéléré et le Bot apprend en direct toutes les 360 frames tout en **sauvegardant automatiquement** `checkpoints/base_policy.zip` toutes les ~50 secondes !
6. Après un ou deux matchs de 99 vies, repasse en **`Mode 1 : God Mode`** (et remets `F1` à 60 FPS) pour affronter le résultat final !

---

## 6. Dépannage Rapide (FAQ)

| Symptôme | Solution |
| :--- | :--- |
| **Attaque (A) et Spécial (B) inversés sur le Bot** | Change `Mapping` de `Nintendo Positionnel` vers `Xbox Direct` dans la fenêtre du Bot. |
| **Le Bot ne bouge pas en match** | 1. Vérifie que le Joueur 2 est bien en **`J2 / P2` (Humain)** et non `ORD / CPU`.<br>2. Vérifie que `Slot Bot` est bien sur **`Joueur 2 (Player2)`**.<br>3. Vérifie que `XInput Controller (0)` est bien assigné à `Player 2` dans Ryujinx. |
| **`Beacon SSBUAI_V non détecté`** | Clique sur **`📦 Installer Plugin Skyline dans Ryujinx...`** en pointant vers ton dossier Ryujinx (`%APPDATA%\Ryujinx` ou `portable`), vérifie que le mod `skyline` est coché sur SSBU (version **13.0.3**), et lance un match avant de cliquer sur *Lier à Ryujinx*. |
| **`PermissionError` à la connexion RAM** | Si Ryujinx tourne en Administrateur, fais Clic droit sur `2_LANCER_LE_BOT.bat` -> *Exécuter en tant qu'administrateur*. |
