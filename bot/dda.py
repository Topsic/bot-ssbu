"""
Dynamic Difficulty Adjustment : garde le bot "juste un peu meilleur que toi".

Mesure de l'avantage du bot (en "vies") :
      A = (vies_bot - vies_toi) + (%_toi - %_bot) / 100

Un régulateur PID vise A* = +0.25 (le bot mène légèrement) et ajuste le niveau
continu `skill` (0 = Débutant, 1 = Parfait) une fois par seconde :
      e = A* - A
      skill += Kp·e + Ki·Σe + Kd·Δe
Si tu domines, e > 0 : le bot monte en niveau. S'il t'écrase, il redescend.
"""

from __future__ import annotations

from .telemetry import Fighter

TARGET = 0.25
KP, KI, KD = 0.06, 0.004, 0.02
PERIOD = 60   # frames


class DifficultyController:
    def __init__(self, skill: float = 0.45) -> None:
        self.skill = skill
        self._integral = 0.0
        self._last_error = 0.0
        self._ticks = 0
        self.advantage = 0.0

    def update(self, bot: Fighter, opp: Fighter) -> bool:
        """Retourne True quand le niveau a changé (une fois par seconde)."""
        self._ticks += 1
        if self._ticks % PERIOD:
            return False
        self.advantage = (bot.stocks - opp.stocks) + (opp.percent - bot.percent) / 100.0
        error = TARGET - self.advantage
        self._integral = max(-20.0, min(20.0, self._integral + error))
        derivative = error - self._last_error
        self._last_error = error
        self.skill = max(0.05, min(1.0, self.skill + KP * error + KI * self._integral
                                   + KD * derivative))
        return True
