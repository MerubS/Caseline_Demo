"""Database fixtures. DB tests run only when TEST_DATABASE_URL is set (CI, or `make test-db` locally).

Each session gets its own schema (search_path = <schema>, public; pgvector lives in public), dropped at the
end. The `conn` fixture wraps each test in a transaction that is rolled back.
"""
import os
import uuid
from urllib.parse import quote

import psycopg
import pytest
from psycopg import sql

from firstpass import db

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def default_providers(monkeypatch):
    """Tests use fake clients for the default providers; a developer's backend/.env must not switch them."""
    from firstpass import config

    for name, value in (("LLM_PROVIDER", "bedrock"), ("EMBED_PROVIDER", "bedrock"), ("OPENAI_BASE_URL", ""),
                        ("EMBED_BASE_URL", ""), ("EMBED_SEND_DIMENSIONS", False), ("EMBED_DIMENSIONS", 1024)):
        monkeypatch.setattr(config, name, value)


def url_with_schema(url: str, schema: str) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}options={quote(f'-c search_path={schema},public')}"


@pytest.fixture(scope="session")
def db_url():
    """URL of a fresh, uniquely named schema with schema.sql applied."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    name = f"t_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public")
        c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
    url = url_with_schema(TEST_DATABASE_URL, name)
    with db.connect(url) as c:
        db.apply_schema(c)
    yield url
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as c:
        c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def open_conn(url: str) -> psycopg.Connection:
    c = psycopg.connect(url)
    db.configure(c)
    return c


@pytest.fixture
def conn(db_url):
    """A configured connection; everything the test writes is rolled back."""
    c = open_conn(db_url)
    try:
        yield c
    finally:
        c.rollback()
        c.close()
