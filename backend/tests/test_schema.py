"""Applies the schema to a real Postgres + pgvector. Runs in CI (service container) and locally
after `make db-up`; skipped when no database is reachable."""
import os

import pytest

from firstpass import db


@pytest.fixture(scope="module")
def conn():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    with db.connect(url) as c:
        yield c


def test_schema_applies_twice(conn):
    db.apply_schema(conn)
    db.apply_schema(conn)  # idempotent
    tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"claims", "pages", "events", "findings", "agent_steps", "audit_log", "eval_runs"} <= tables
    cols = {r[0]: r[1] for r in conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'pages'")}
    assert cols["ocr_lines"] == "jsonb" and cols["text_source"] == "text" and "ocr_conf" in cols


def test_vector_column_and_fulltext(conn):
    db.apply_schema(conn)
    conn.execute("INSERT INTO claims (id, name) VALUES ('t', 'test') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO batches (id, claim_id, label) VALUES ('tb', 't', 'b') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO pages (id, batch_id, claim_id, n, text) VALUES ('tp', 'tb', 't', 1, 'x') ON CONFLICT DO NOTHING")
    vec = "[" + ",".join(["0.01"] * 1024) + "]"
    conn.execute("INSERT INTO chunks (page_id, claim_id, text, embedding) VALUES ('tp', 't', 'lumbar disc protrusion', %s)", (vec,))
    hit = conn.execute("SELECT text FROM chunks WHERE tsv @@ plainto_tsquery('english', 'protrusion') LIMIT 1").fetchone()
    assert hit[0] == "lumbar disc protrusion"
    conn.rollback()
