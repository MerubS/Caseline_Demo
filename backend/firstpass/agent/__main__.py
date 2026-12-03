"""Run a review (rule checks, then the agent) on an ingested synthetic case, printing steps as they happen.

Usage (from backend/):
    python -m firstpass.agent ../data/cases/file_a [--batch b2]
"""
import argparse
import logging
import sys
import time
from pathlib import Path

from .. import config, db
from ..db.repo import findings, runs
from ..db.seed import seed
from ..rules.run import newer_rules_batch
from ..synthetic.casefacts import load
from .loop import create_review_run
from .runner import LocalRunner


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("case_dir")
    ap.add_argument("--batch", help="batch id from the case facts (b1, b2)")
    args = ap.parse_args(argv)

    facts = Path(args.case_dir) / "case_facts.yaml"
    seeded = seed(facts)
    claim_id = seeded["claim_id"]
    ids = dict(zip([b.id for b in load(facts).batches], seeded["batch_ids"], strict=True))
    if args.batch and args.batch not in ids:
        print(f"unknown batch {args.batch!r}; the case has {list(ids)}", file=sys.stderr)
        return 2
    batch_id = ids.get(args.batch)
    with db.tx() as c:
        if batch_id and (newer := newer_rules_batch(c, claim_id, batch_id)):
            label = {v: k for k, v in ids.items()}.get(newer, newer)
            print(f"batch {args.batch} is older than batch {label}, which already has a run. Batches run in order.",
                  file=sys.stderr)
            return 2
        run_id = create_review_run(c, claim_id, batch_id)
    print(f"run {run_id}: model {config.AGENT_MODEL_ID}; limits {config.AGENT_MAX_STEPS} steps, "
          f"{config.AGENT_MAX_TOKENS:,} tokens, {config.AGENT_TIMEOUT_S:.0f} s")
    thread = LocalRunner().start(claim_id, batch_id, run_id)
    seen, started = 0, time.monotonic()
    while True:
        alive = thread.is_alive()
        with db.tx() as c:
            for s in runs.steps_after(c, run_id, seen):
                print(f"{s.seq:3}  {s.tool:24} {s.output_summary[:70]:70} {s.tokens:7,} tok {s.ms:7,} ms", flush=True)
                seen = s.seq
        if not alive:
            break
        time.sleep(0.5)
    with db.tx() as c:
        run = runs.get_run(c, run_id)
        rows = findings.current_findings(c, claim_id)
    print(f"\nrun {run_id}: {run.status}; {run.tokens:,} tokens, ${run.cost_usd:.4f}, "
          f"{time.monotonic() - started:.0f} s")
    print(f"{'kind':21} {'status':11} {'pages':16} title")
    for f in rows:
        pages_ = ", ".join(str(p) for p in sorted({x.page for x in f.citations}))
        print(f"{f.kind:21} {f.status:11} {pages_:16} {f.title}")
    db.close_pool()
    return 0 if run.status in ("done", "limited") else 1


if __name__ == "__main__":
    raise SystemExit(main())
