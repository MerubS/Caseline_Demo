"""Accept or reject a finding from the command line, as a reviewer would in the app (REV-1).

Usage (from backend/):
    python -m firstpass.review <finding_id> accept [--note "..."]
    python -m firstpass.review <finding_id> reject --reason not_supported [--note "..."]
Reasons: wrong_date, not_supported, duplicate, not_relevant, other (other needs --note).
"""
import argparse
import sys

from . import db
from .db.repo import reviews


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("finding_id")
    ap.add_argument("decision", choices=["accept", "reject"])
    ap.add_argument("--reason", choices=sorted(reviews.REASONS))
    ap.add_argument("--note")
    ap.add_argument("--reviewer", default="cli")
    args = ap.parse_args(argv)
    try:
        with db.tx() as c:
            out = reviews.review_finding(c, args.finding_id, f"{args.decision}ed", args.reason, args.note, args.reviewer)
    except reviews.ReviewError as e:
        print(e, file=sys.stderr)
        return 2
    finally:
        db.close_pool()
    print(f"{args.finding_id} {args.decision}ed" + (f"; task {out['task_id']}" if out["task_id"] else "")
          + (f"; regression case {out['eval_case_id']}" if out["eval_case_id"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
