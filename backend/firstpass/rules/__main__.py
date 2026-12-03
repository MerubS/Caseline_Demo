"""Run the rule checks on an ingested synthetic case and print the findings.

Usage (from backend/):
    python -m firstpass.rules ../data/cases/file_a [--batch b1]
Without --batch the checks see every batch ingested so far; with it, the file as of that batch. Batches run in
order: a batch older than one that already has a rules run is refused.
"""
import argparse
import logging
import sys
from pathlib import Path

from .. import db
from ..db.seed import seed
from ..synthetic.casefacts import load
from .run import newer_rules_batch, run_rules_in


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("case_dir")
    ap.add_argument("--batch", help="batch id from the case facts (b1, b2)")
    args = ap.parse_args(argv)

    facts = Path(args.case_dir) / "case_facts.yaml"
    seeded = seed(facts)  # idempotent: maps the case's batch ids to database ids
    ids = dict(zip([b.id for b in load(facts).batches], seeded["batch_ids"], strict=True))
    if args.batch and args.batch not in ids:
        print(f"unknown batch {args.batch!r}; the case has {list(ids)}", file=sys.stderr)
        return 2
    with db.tx() as conn:
        if args.batch and (newer := newer_rules_batch(conn, seeded["claim_id"], ids[args.batch])):
            label = {v: k for k, v in ids.items()}.get(newer, newer)
            print(f"batch {args.batch} is older than batch {label}, which already has a rules run. Batches run in "
                  f"order; run with --batch {label} or without --batch.", file=sys.stderr)
            return 2
        run_id, rows = run_rules_in(conn, seeded["claim_id"], ids.get(args.batch))
    print(f"run {run_id}: {len(rows)} findings ({sum(r['stored'] == 'new' for r in rows)} new)")
    print(f"{'kind':21} {'verified':8} {'stored':20} {'pages':14} title")
    for r in rows:
        pages = ", ".join(map(str, r["pages"]))
        print(f"{r['kind']:21} {('yes' if r['verified'] else 'NO'):8} {r['stored']:20} {pages:14} {r['title']}")
    db.close_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
