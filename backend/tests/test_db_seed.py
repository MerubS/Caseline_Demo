"""Seeding from case facts is idempotent and produces the frontend's Claim shape."""
from pathlib import Path

from conftest import open_conn
from ts_types import interfaces

from firstpass.db.repo import claims
from firstpass.db.seed import seed

FACTS = Path(__file__).resolve().parents[2] / "data" / "cases" / "file_a" / "case_facts.yaml"


def test_seed_is_idempotent_and_matches_types_ts(db_url):
    first = seed(FACTS, db_url)
    second = seed(FACTS, db_url)
    assert not first["claim_existed"] or second["claim_existed"]
    assert second["claim_existed"] and first["batch_ids"] == second["batch_ids"]
    with open_conn(db_url) as c:
        assert c.execute("SELECT count(*) AS n FROM batches WHERE claim_id = 'file_a'").fetchone()["n"] == 2
        claim = claims.get_claim(c, "file_a")
    j = claim.to_json()
    assert set(j) == interfaces()["Claim"][0]
    assert j["title"] == "Ortega v. Harbor Crest Distribution" and j["adjNumber"] == "ADJ99000417"
    assert j["pagesTotal"] == 42
    b1, b2 = j["batches"]
    assert (b1["firstPage"], b1["lastPage"], b1["received"]) == (1, 23, "2026-06-24")
    assert (b2["firstPage"], b2["lastPage"]) == (24, 42)
    assert b2["pdfUrl"] == "data/cases/file_a/rendered/b2.pdf" and b2["status"] == "pending"
