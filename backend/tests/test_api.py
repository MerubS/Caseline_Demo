from fastapi.testclient import TestClient

from firstpass import db
from firstpass.main import app


def test_health_degrades_without_database(monkeypatch):
    def fail(*a, **k):
        raise OSError("no db")
    monkeypatch.setattr(db, "connect", fail)
    body = TestClient(app).get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == "unavailable"
    assert "no db" not in str(body)  # no internals leak to the client
