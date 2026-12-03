"""HTTP API for the reviewer app (REQUIREMENTS.md section 7). Paths match frontend/src/lib/api.ts (`httpApi`); bodies
match frontend/src/lib/types.ts via `schemas.py` (camelCase).

Errors are `{error, message, requestId}`. Details go to the log with the request id, never to the client, and the log
never carries page or document text (SEC-5). Slow work (a review run) starts in the background and returns 202.
"""
import logging
import secrets
import threading
import time
import traceback
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config, db
from .agent import LocalRunner, create_review_run
from .db.repo import batches, changes, claims, documents, evals, events, findings, pages, refs, reviews, runs
from .db.seed import REPO_ROOT
from .rules import create_rules_run, newer_rules_batch, run_rules
from .schemas import ApiModel, Batch, Claim, ReviewInput

log = logging.getLogger("firstpass.api")

app = FastAPI(title="First Pass")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000"], allow_methods=["*"], allow_headers=["*"])


# ---- Errors ---------------------------------------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def not_found(what: str, id_: object) -> ApiError:
    return ApiError(404, "not_found", f"{what} {id_} not found.")


def _error(request: Request, status: int, code: str, message: str) -> JSONResponse:
    rid = getattr(request.state, "request_id", None) or uuid.uuid4().hex[:12]
    return JSONResponse({"error": code, "message": message, "requestId": rid}, status_code=status,
                        headers={"X-Request-Id": rid})


@app.exception_handler(ApiError)
def _api_error(request: Request, e: ApiError) -> JSONResponse:
    return _error(request, e.status, e.code, e.message)


@app.exception_handler(StarletteHTTPException)
def _http_error(request: Request, e: StarletteHTTPException) -> JSONResponse:
    code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "http_error")
    return _error(request, e.status_code, code, "Not found." if e.status_code == 404 else str(e.detail))


@app.exception_handler(RequestValidationError)
def _invalid(request: Request, e: RequestValidationError) -> JSONResponse:
    fields = sorted({".".join(str(x) for x in err["loc"]) for err in e.errors()})
    return _error(request, 422, "invalid_request", f"Invalid request: check {', '.join(fields)}.")


@app.exception_handler(Exception)
def _unexpected(request: Request, e: Exception) -> JSONResponse:
    # Type and code location only: exception messages can quote stored text.
    frame = traceback.extract_tb(e.__traceback__)[-1] if e.__traceback__ else None
    log.error("request %s %s %s failed: %s at %s:%s", getattr(request.state, "request_id", "-"), request.method,
              request.url.path, type(e).__name__, frame and Path(frame.filename).name, frame and frame.lineno)
    return _error(request, 500, "internal_error", "Something went wrong. Try again; if it keeps failing, quote the "
                                                  "request id.")


@app.middleware("http")
async def _request_id(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    log.info("%s %s %s %d %.0fms", request.state.request_id, request.method, request.url.path, response.status_code,
             (time.perf_counter() - t0) * 1000)
    return response


# ---- Dependencies -----------------------------------------------------------------------------------------------------
def conn() -> Iterator[psycopg.Connection]:
    with db.tx() as c:
        yield c


def access(x_access_code: str | None = Header(None)) -> None:
    """Optional demo gate on POST routes: X-Access-Code must equal ACCESS_CODE when that is set."""
    if config.ACCESS_CODE and not secrets.compare_digest((x_access_code or "").encode(), config.ACCESS_CODE.encode()):
        raise ApiError(401, "access_code_required", "This action needs a valid access code.")


review_runner = LocalRunner()  # tests swap in SyncRunner


def start_background(fn: Callable[[], object]) -> None:
    """Runs `fn` off the request thread. Tests replace this to run inline."""
    threading.Thread(target=fn, daemon=True).start()


def _claim_or_404(c: psycopg.Connection, claim_id: str) -> Claim:
    claim = claims.get_claim(c, claim_id)
    if claim is None:
        raise not_found("Claim", claim_id)
    return claim


def _batch_of_claim(c: psycopg.Connection, claim_id: str, batch_id: str) -> dict:
    row = batches.get_batch_row(c, batch_id)
    if row is None or row["claim_id"] != claim_id:
        raise not_found("Batch", batch_id)
    return row


def _batch_json(b: Batch) -> dict:
    return {**b.to_json(), "pdfUrl": f"/api/batches/{b.id}/pdf" if b.pdf_url else ""}


def _all(items: list[ApiModel]) -> list[dict]:
    return [x.to_json() for x in items]


# ---- Health -----------------------------------------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict:
    checks = {"database": "unknown"}
    try:
        with db.connect() as c:
            c.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:  # details go to logs, not to the client (SEC-5)
        checks["database"] = "unavailable"
    return {"status": "ok" if checks["database"] == "ok" else "degraded", "checks": checks,
            "models": {"small": config.SMALL_MODEL_ID, "frontier": config.FRONTIER_MODEL_ID}}


# ---- Claims -----------------------------------------------------------------------------------------------------------
@app.get("/api/claims/{claim_id}")
def get_claim(claim_id: str, c=Depends(conn)) -> dict:
    claim = _claim_or_404(c, claim_id)
    return {**claim.to_json(), "batches": [_batch_json(b) for b in claim.batches]}


@app.get("/api/claims/{claim_id}/documents")
def get_documents(claim_id: str, c=Depends(conn)) -> list[dict]:
    _claim_or_404(c, claim_id)
    return _all(documents.list_documents(c, claim_id))


@app.get("/api/claims/{claim_id}/pages/{n}")
def get_page(claim_id: str, n: int, c=Depends(conn)) -> dict:
    page = pages.get_page(c, claim_id, n)
    if page is None:
        _claim_or_404(c, claim_id)
        raise not_found("Page", n)
    return page.to_json()


@app.get("/api/claims/{claim_id}/timeline")
def get_timeline(claim_id: str, provider: str | None = None, doc_type: str | None = Query(None, alias="docType"),
                 event_type: str | None = Query(None, alias="eventType"),
                 include_summarized: bool = Query(False, alias="includeSummarized"), c=Depends(conn)) -> list[dict]:
    _claim_or_404(c, claim_id)
    return _all(events.timeline(c, claim_id, provider, doc_type, event_type, include_summarized))


@app.get("/api/claims/{claim_id}/missing-records")
def get_missing_records(claim_id: str, c=Depends(conn)) -> list[dict]:
    _claim_or_404(c, claim_id)
    return _all(refs.missing_records(c, claim_id))


@app.get("/api/claims/{claim_id}/changes")
def get_changes(claim_id: str, batch: str, c=Depends(conn)) -> dict:
    _claim_or_404(c, claim_id)
    _batch_of_claim(c, claim_id, batch)
    return changes.changes_for_batch(c, claim_id, batch).to_json()


# ---- Runs -------------------------------------------------------------------------------------------------------------
class StartRun(ApiModel):
    batch_id: str | None = None


@app.post("/api/claims/{claim_id}/runs", status_code=202, dependencies=[Depends(access)])
def start_run(claim_id: str, body: StartRun | None = None) -> dict:
    batch_id = body.batch_id if body else None
    if config.RUN_MODE not in ("rules", "agent"):
        raise ApiError(501, "not_implemented", f"RUN_MODE={config.RUN_MODE!r} is not available; use 'rules' or 'agent'.")
    with db.tx() as c:  # committed before the background work looks for the run
        _claim_or_404(c, claim_id)
        if batch_id:
            _batch_of_claim(c, claim_id, batch_id)
            if newer := newer_rules_batch(c, claim_id, batch_id):
                raise ApiError(409, "batch_order", f"Batch {batch_id} is older than batch {newer}, which already has a "
                                                   "review run. Batches run in order; review the whole claim instead.")
        run_id = (create_review_run if config.RUN_MODE == "agent" else create_rules_run)(c, claim_id, batch_id)
        run = runs.get_run(c, run_id)

    if config.RUN_MODE == "agent":  # rule checks, then the agent, in one run
        review_runner.start(claim_id, batch_id, run_id)
        return {**run.to_json(), "runId": run_id}

    def work() -> None:
        try:
            run_rules(claim_id, batch_id, run_id)
        except Exception as e:  # run_rules marked the run failed; no message, it can quote stored text
            log.error("rules run %s failed: %s", run_id, type(e).__name__)

    start_background(work)
    # A Run (what the frontend reads) plus runId (what the spec names).
    return {**run.to_json(), "runId": run_id}


def _run_claim(c: psycopg.Connection, run_id: str) -> str:
    row = c.execute("SELECT claim_id FROM runs WHERE id = %s", (run_id,)).fetchone()
    if row is None:
        raise not_found("Run", run_id)
    return row["claim_id"]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, c=Depends(conn)) -> dict:
    run = runs.get_run(c, run_id)
    if run is None:
        raise not_found("Run", run_id)
    return run.to_json()


@app.get("/api/runs/{run_id}/steps")
def get_steps(run_id: str, after: int = Query(0, ge=0), c=Depends(conn)) -> list[dict]:
    _run_claim(c, run_id)
    return _all(runs.steps_after(c, run_id, after))


@app.get("/api/runs/{run_id}/findings")
def get_findings(run_id: str, kind: str | None = None, status: str | None = None, c=Depends(conn)) -> list[dict]:
    """The claim's current findings (not superseded), from this run and earlier ones."""
    return _all(findings.current_findings(c, _run_claim(c, run_id), kind, status))


@app.post("/api/findings/{finding_id}/review", status_code=204, dependencies=[Depends(access)])
def review(finding_id: str, body: ReviewInput, x_reviewer: str | None = Header(None), c=Depends(conn)) -> Response:
    if findings.get_finding(c, finding_id) is None:
        raise not_found("Finding", finding_id)
    try:
        reviews.review_finding(c, finding_id, body.decision, body.reason, body.note, (x_reviewer or "demo").strip()[:100])
    except reviews.ReviewError as e:
        raise ApiError(400, "invalid_review", str(e)) from None
    return Response(status_code=204)


# ---- Batches ----------------------------------------------------------------------------------------------------------
@app.get("/api/batches/{batch_id}")
def get_batch(batch_id: str, c=Depends(conn)) -> dict:
    b = batches.get_batch(c, batch_id)
    if b is None:
        raise not_found("Batch", batch_id)
    return _batch_json(b)


@app.get("/api/batches/{batch_id}/pdf")
def get_batch_pdf(batch_id: str, c=Depends(conn)) -> FileResponse:
    row = batches.get_batch_row(c, batch_id)
    if row is None:
        raise not_found("Batch", batch_id)
    # pdf_key is set by seed or ingest, never by a client: a path relative to the repo, or absolute.
    path = Path(row["pdf_key"] or "")
    path = path if path.is_absolute() else REPO_ROOT / path
    if not row["pdf_key"] or not path.is_file():
        raise ApiError(404, "not_found", f"The PDF for batch {batch_id} is not available.")
    return FileResponse(path, media_type="application/pdf", filename=f"{batch_id}.pdf",
                        content_disposition_type="inline")


_UPLOAD_LATER = "Uploading files is not available in this demo yet; use the sample claim."


@app.post("/api/claims/{claim_id}/batches/upload-url", dependencies=[Depends(access)])
def create_upload(claim_id: str) -> None:
    raise ApiError(501, "not_implemented", _UPLOAD_LATER)


@app.put("/api/batches/{batch_id}/file")
def upload_file(batch_id: str) -> None:
    raise ApiError(501, "not_implemented", _UPLOAD_LATER)


@app.post("/api/batches/{batch_id}/ingest", dependencies=[Depends(access)])
def start_ingest(batch_id: str) -> None:
    raise ApiError(501, "not_implemented", "Starting ingest from the app is not available in this demo yet; run "
                                           "`python -m firstpass.ingest` instead.")


# ---- Evals ------------------------------------------------------------------------------------------------------------
@app.get("/api/evals/runs")
def list_eval_runs(c=Depends(conn)) -> list[dict]:
    return _all(evals.list_eval_runs(c))


@app.get("/api/evals/runs/{eval_id}")
def get_eval_run(eval_id: str, c=Depends(conn)) -> dict:
    run = evals.get_eval_run(c, eval_id) if eval_id.isdigit() else None
    if run is None:
        raise not_found("Eval run", eval_id)
    return run.to_json()
