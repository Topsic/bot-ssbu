"""
Fonctions de récompense utilisées par l'apprentissage en direct (learner.py).

Le détail mathématique est expliqué dans docs/ARCHITECTURE.md. En résumé :

  Échange :   r_t = (Δ%_adversaire - Δ%_bot) / 10  +  3·(vie prise)  -  3·(vie perdue)

  Remontée (reward shaping par potentiel, Ng et al. 1999 : ne change pas la politique optimale) :
      Φ(s)   = -d(s)/D  -  2·[sous la limite de mort probable]
      r_t    = γ·Φ(s_{t+1}) - Φ(s_t)  +  R_fin
      R_fin  = +1 si le bot attrape le rebord / pose le pied sur la scène,
               -3 s'il perd une vie, 0 sinon
  où d = distance au point de rebord le plus proche, D = 100 unités, γ = 0.99.
"""

from __future__ import annotations

import math

from .stage import StageModel
from .telemetry import Fighter

GAMMA = 0.99
DIST_SCALE = 100.0
DEATH_DEPTH = 60.0        # sous floor - 60, la remontée est presque toujours ratée


def exchange_reward(prev_bot: Fighter, prev_opp: Fighter, bot: Fighter, opp: Fighter) -> float:
    dealt = max(0.0, opp.percent - prev_opp.percent)
    taken = max(0.0, bot.percent - prev_bot.percent)
    r = (dealt - taken) / 10.0
    if opp.stocks < prev_opp.stocks:
        r += 3.0
    if bot.stocks < prev_bot.stocks:
        r -= 3.0
    return r


def recovery_potential(f: Fighter, stage: StageModel) -> float:
    side = 1.0 if f.x >= 0 else -1.0
    ledge_x = stage.ledge_x(side)
    d = math.hypot(f.x - ledge_x, f.y - stage.floor)
    deep = f.y < stage.floor - DEATH_DEPTH
    return -d / DIST_SCALE - (2.0 if deep else 0.0)


def recovery_step_reward(prev: Fighter, cur: Fighter, stage: StageModel) -> float:
    r = GAMMA * recovery_potential(cur, stage) - recovery_potential(prev, stage)
    if cur.stocks < prev.stocks:
        return r - 3.0
    if (cur.on_ledge or (cur.grounded and abs(cur.x) <= stage.edge)) and not (
            prev.on_ledge or prev.grounded):
        return r + 1.0
    return r
