"""API response shapes. They serialize to camelCase and match frontend/src/lib/types.ts key for key
(tests/test_schemas.py checks this). Dump with `model_dump(mode="json", by_alias=True)`.
"""
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from .models import DocType, FindingKind, Provenance, WorkStatus

FindingStatus = Literal["pending", "accepted", "rejected", "unverified", "resolved"]
RejectReason = Literal["wrong_date", "not_supported", "duplicate", "not_relevant", "other"]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


class FailedPage(ApiModel):
    page: int
    reason: str


class Batch(ApiModel):
    id: str
    label: str
    received: date | None
    first_page: int | None
    last_page: int | None
    status: Literal["pending", "processing", "done", "failed"]
    pages_done: int
    pages_failed: int
    # The stored pdf_key here; the API swaps in /api/batches/{id}/pdf.
    pdf_url: str
    failed_pages: list[FailedPage] | None = None


class Claim(ApiModel):
    id: str
    title: str
    claimant: str
    claim_number: str
    adj_number: str
    injury_date: date | None
    body_parts: list[str]
    batches: list[Batch]
    pages_total: int
    latest_run_id: str | None = None


class DocumentInfo(ApiModel):
    id: str
    batch_id: str
    doc_type: DocType
    date: date | None
    author: str | None
    first_page: int
    last_page: int
    duplicate_of: str | None


class PageInfo(ApiModel):
    n: int
    batch_id: str
    page_in_batch: int | None
    document_id: str | None
    text: str
    scanned: bool


class Citation(ApiModel):
    page: int
    quote: str
    span_start: int | None = None
    span_end: int | None = None
    verified: bool = False
    reason: str | None = None


class TimelineEvent(ApiModel):
    id: str
    date: date | None
    type: str
    provider: str | None
    work_status: WorkStatus | None
    summary: str
    provenance: Provenance
    page: int
    quote: str
    original_event_id: str | None = None


class Finding(ApiModel):
    id: str
    kind: FindingKind
    title: str
    rationale: str
    suggested_action: str
    citations: list[Citation]
    verified: bool
    status: FindingStatus
    batch_id: str | None


class ResolvedBy(ApiModel):
    document_id: str
    page: int
    batch_id: str


class MissingRecord(ApiModel):
    id: str
    ref_type: DocType
    ref_date: date | None
    provider: str | None
    citation: Citation
    resolved_by: ResolvedBy | None


class Changes(ApiModel):
    batch_id: str
    new: list[str]
    resolved: list[str]
    updated: list[str]


class Run(ApiModel):
    id: str
    status: Literal["running", "done", "limited", "failed", "cancelled"]
    started_at: datetime
    ended_at: datetime | None
    tokens: int
    cost_usd: float


class AgentStep(ApiModel):
    seq: int
    tool: str
    input_summary: str
    output_summary: str
    tokens: int
    ms: int


class EvalRun(ApiModel):
    id: str
    at: datetime
    config: dict[str, Any]
    metrics: dict[str, float]
    misses: dict[str, list[Any]]


class ReviewInput(ApiModel):
    decision: Literal["accepted", "rejected"]
    reason: RejectReason | None = None
    note: str | None = None
