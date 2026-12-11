"""Moteur modulaire de Reward Shaping (Recovery PBRS, Défense/Tech/Parry, Spacing/Grab, OoS)."""

from .composite_reward import CompositeRewardEngine, RewardWeights
from .defense_tech_reward import DefenseTechReward
from .offense_spacing_reward import OffenseSpacingReward
from .oos_punish_reward import OutOfShieldPunishReward
from .recovery_reward import RecoveryLedgeReward

__all__ = [
    "CompositeRewardEngine",
    "DefenseTechReward",
    "OffenseSpacingReward",
    "OutOfShieldPunishReward",
    "RecoveryLedgeReward",
    "RewardWeights",
]
