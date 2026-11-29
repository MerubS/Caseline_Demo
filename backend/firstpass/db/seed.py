"""Create a claim and its batches from synthetic case facts. No pages or events: ingest fills those.

Safe to run twice: the claim id comes from the case facts and each batch has a fixed idempotency key.

Usage:
    python -m firstpass.db.seed ../data/cases/file_a/case_facts.yaml
"""
import argparse
from datetime import date
from pathlib import Path

from .. import config
from ..synthetic.casefacts import load, validate
from . import apply_schema, configure, connect
from .repo import batches, claims

REPO_ROOT = Path(__file__).resolve().parents[3]


def _pdf_key(facts_path: Path, batch_id: str) -> str:
    """The batch PDF's path, relative to the repo when inside it (rendered/ is git-ignored and made by `make render`)."""
    pdf = (facts_path.parent / "rendered" / f"{batch_id}.pdf").resolve()
    try:
        return pdf.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return pdf.as_posix()


def seed(facts_path: str | Path, url: str | None = None) -> dict:
    facts_path = Path(facts_path)
    cf = load(facts_path)
    if errors := validate(cf):
        raise ValueError("invalid case facts:\n" + "\n".join(errors))
    pages = cf.page_map()
    case = cf.case
    with connect(url) as conn:
        apply_schema(conn)
        configure(conn)
        with conn.transaction():
            existed = claims.get_claim(conn, case["id"]) is not None
            claims.create_claim(conn, id=case["id"], title=case["title"], claimant=case["claimant"]["name"],
                                claim_number=case["claim_number"], adj_number=case["adj_number"],
                                injury_date=date.fromisoformat(str(case["date_of_injury"])), body_parts=case["body_parts"])
            ids = []
            for b in cf.batches:
                docs = [d for d in cf.documents if d.batch == b.id]
                ids.append(batches.create_batch(
                    conn, claim_id=case["id"], label=b.label, received=b.received, pdf_key=_pdf_key(facts_path, b.id),
                    first_page=min(pages[d.id][0] for d in docs), last_page=max(pages[d.id][1] for d in docs),
                    idempotency_key=f"seed:{case['id']}:{b.id}"))
    return {"claim_id": case["id"], "claim_existed": existed, "batch_ids": ids}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path", help="case_facts.yaml")
    args = ap.parse_args(argv)
    out = seed(args.path)
    host = config.DATABASE_URL.rsplit("@", 1)[-1]  # never print the password
    state = "already existed" if out["claim_existed"] else "created"
    print(f"claim {out['claim_id']} {state} on {host}; batches: {', '.join(out['batch_ids'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
