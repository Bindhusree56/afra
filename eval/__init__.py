"""Evaluation framework and 8-challenge benchmark package."""

from eval.challenges import CHALLENGES, get_challenge_presets, run_all_challenges
from eval.evaluator import FinancialAgentEvaluator

__all__ = ["FinancialAgentEvaluator", "CHALLENGES", "get_challenge_presets", "run_all_challenges"]
