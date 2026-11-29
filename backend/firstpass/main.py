"""HTTP API. Endpoints are added as the pipeline lands (REQUIREMENTS.md section 7)."""
from fastapi import FastAPI

from . import config, db

app = FastAPI(title="First Pass")


@app.get("/api/health")
def health() -> dict:
    checks = {"database": "unknown"}
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:  # details go to logs, not to the client (SEC-5)
        checks["database"] = "unavailable"
    return {"status": "ok" if checks["database"] == "ok" else "degraded", "checks": checks,
            "models": {"small": config.SMALL_MODEL_ID, "frontier": config.FRONTIER_MODEL_ID}}
