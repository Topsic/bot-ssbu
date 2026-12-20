"""
Apprentissage en direct (online reinforcement learning) pendant que tu joues.

Pourquoi pas un gros réseau PPO ? Parce qu'il lui faut des dizaines de millions de frames :
dans le vrai jeu, à 60 images/s, ça fait des semaines de combat non-stop. L'ancien bot
contournait ça avec un faux simulateur, et ce qu'il y apprenait ne marchait pas dans Smash.

Ici, le bot apprend au niveau des *décisions* (quelle approche, quel piège au rebord, quelle
remontée...) : c'est un bandit contextuel. Pour chaque situation, il garde une valeur
Q(situation, option) mise à jour avec la récompense réellement obtenue contre TOI :

      Q ← Q + α · (R - Q)

et choisit avec un softmax sur Q (plus la température est basse, plus il exploite).
Quelques dizaines d'essais suffisent pour qu'il repère ce qui marche contre toi.
Les valeurs sont sauvegardées entre les sessions.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .rewards import exchange_reward, recovery_step_reward
from .stage import StageModel
from .telemetry import Fighter

ALPHA = 0.15
WINDOW = 120          # frames observées après une décision (2 s)
BACKOFF = 6           # « poids » de l'expérience générale tant qu'un matchup a peu d'essais


def _general(context: str) -> Optional[str]:
    """« approche|k7 » (contre Fox) -> « approche » (contre tout le monde)."""
    return context.split("|", 1)[0] if "|" in context else None


@dataclass
class _Pending:
    context: str
    option: str
    start_tick: int
    last_bot: Fighter
    last_opp: Fighter
    total: float = 0.0


@dataclass
class OptionLearner:
    temperature: float = 0.35
    explore: float = 0.5        # bonus pour les options peu essayées (monte quand le bot stagne)
    q: Dict[str, Dict[str, float]] = field(default_factory=dict)
    n: Dict[str, Dict[str, int]] = field(default_factory=dict)
    pending: List[_Pending] = field(default_factory=list)
    updates: int = 0
    log: Optional[list] = None   # journal du match : (contexte, option, récompense) à enregistrer

    # ------------------------------------------------------------ choix
    def choose(self, context: str, options: Sequence[str], priors: Sequence[float],
               rng: random.Random) -> str:
        """Softmax sur Q + un a priori (les poids du cerveau) pour les options jamais testées."""
        qs = self.q.setdefault(context, {})
        ns = self.n.setdefault(context, {})
        general = _general(context)
        gq = self.q.get(general, {}) if general else {}
        total_prior = sum(priors) or 1.0
        scores = []
        for opt, prior in zip(options, priors):
            base = math.log(max(prior / total_prior, 1e-6))
            n_spec = ns.get(opt, 0)
            if general:
                # matchup peu connu : on s'appuie sur l'expérience générale, puis le spécifique prend le dessus
                value = (n_spec * qs.get(opt, 0.0) + BACKOFF * gq.get(opt, 0.0)) / (n_spec + BACKOFF)
            else:
                value = qs.get(opt, 0.0)
            bonus = value / max(self.temperature, 1e-3)
            explore = self.explore / math.sqrt(1 + n_spec)   # pousse à essayer ce qui l'est peu
            scores.append(base + bonus + explore)
        m = max(scores)
        weights = [math.exp(s - m) for s in scores]
        return rng.choices(list(options), weights)[0]

    def record(self, context: str, option: str, tick: int, bot: Fighter, opp: Fighter) -> None:
        self.pending.append(_Pending(context, option, tick, bot, opp))

    # ------------------------------------------------------------ mise à jour
    def observe(self, tick: int, bot: Fighter, opp: Fighter, stage: StageModel) -> None:
        still = []
        for p in self.pending:
            if p.context.startswith("remontee"):
                p.total += recovery_step_reward(p.last_bot, bot, stage)
                landed = bot.on_ledge or bot.grounded
            else:
                p.total += exchange_reward(p.last_bot, p.last_opp, bot, opp)
                landed = False
            died = bot.stocks < p.last_bot.stocks
            p.last_bot, p.last_opp = bot, opp
            if tick - p.start_tick >= WINDOW or landed or died:
                self._update(p.context, p.option, p.total)
            else:
                still.append(p)
        self.pending = still[-32:]

    def _update(self, context: str, option: str, reward: float) -> None:
        if self.log is not None and "|k" in context:
            self.log.append((context, option, round(float(reward), 3)))
        general = _general(context)
        if general:
            self._update(general, option, reward)   # l'expérience sert aussi contre les autres persos
            self.updates -= 1
        qs = self.q.setdefault(context, {})
        ns = self.n.setdefault(context, {})
        old = qs.get(option, 0.0)
        qs[option] = old + ALPHA * (max(-5.0, min(5.0, reward)) - old)
        ns[option] = ns.get(option, 0) + 1
        self.updates += 1

    def experience(self) -> int:
        return sum(n for ns in self.n.values() for n in ns.values())

    def adapt(self, recent_results: Sequence[str]) -> str:
        """Après chaque match : pas de plafond, pas de stagnation.

        - Plus il a d'expérience, plus il exploite ce qui marche (température qui baisse sans fin).
        - S'il perd plusieurs matchs, il ne s'entête pas : il remonte l'exploration pour trouver
          d'autres solutions contre toi. Dès qu'il regagne, il exploite à nouveau."""
        base = 0.35 / (1.0 + self.experience() / 400.0)
        losses = sum(1 for r in recent_results[:5] if r == "toi")
        if len(recent_results) >= 3 and losses >= 3:
            self.temperature, self.explore = max(base, 0.5), 1.2
            return "cherche une nouvelle stratégie"
        if len(recent_results) >= 2 and losses >= 2:
            self.temperature, self.explore = max(base, 0.3), 0.8
            return "ajuste sa stratégie"
        self.temperature, self.explore = base, 0.5
        return "exploite ce qui marche"

    def best(self, context: str) -> Optional[str]:
        qs = self.q.get(context)
        if not qs:
            return None
        return max(qs, key=qs.get)

    # ------------------------------------------------------------ sauvegarde
    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"q": self.q, "n": self.n}, indent=1, ensure_ascii=False),
                        encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "OptionLearner":
        learner = cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            learner.q = {k: dict(v) for k, v in data.get("q", {}).items()}
            learner.n = {k: dict(v) for k, v in data.get("n", {}).items()}
        except (OSError, ValueError):
            pass
        return learner
