"""Deterministic rule checks that produce cited findings (AGT-4, AGT-9). No model calls."""
from .checks import CHECKS, Candidate, ClaimData, all_candidates, fingerprint
from .run import run_rules, run_rules_in

__all__ = ["CHECKS", "Candidate", "ClaimData", "all_candidates", "fingerprint", "run_rules", "run_rules_in"]
