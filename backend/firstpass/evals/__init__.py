"""Eval scorer (REQUIREMENTS.md section 6): match stored pipeline output against a case's answer key."""
from .score import TARGETS, Stored, match_duplicates, match_events, match_findings, match_refs, match_summaries, score

__all__ = ["TARGETS", "Stored", "match_duplicates", "match_events", "match_findings", "match_refs", "match_summaries",
           "score"]
