"""Shared vocabulary: document types, events, references and findings.

These Pydantic models are the structured-output schemas for extraction (EXT-3, EXT-6) and the
shapes the API returns. The synthetic case facts use the same enums, so the answer key and the
pipeline speak the same language.
"""
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class DocType(StrEnum):
    dwc1 = "dwc1"                          # Employee's claim form
    employer_report = "employer_report"    # Form 5020
    doctor_first_report = "doctor_first_report"  # Form 5021
    pr2 = "pr2"                            # Primary treating physician's progress report
    pr4 = "pr4"                            # Permanent and stationary report
    rfa = "rfa"                            # Request for authorization
    ur_decision = "ur_decision"            # Utilization review decision
    imaging_report = "imaging_report"
    pt_note = "pt_note"
    office_visit = "office_visit"          # Non-workers'-comp clinic note (e.g. family doctor)
    qme_report = "qme_report"
    bill = "bill"
    eor = "eor"                            # Explanation of review
    payment_log = "payment_log"            # Benefit payment history
    custodian_declaration = "custodian_declaration"  # Records cover sheet from a subpoena
    letter = "letter"
    other = "other"


class WorkStatus(StrEnum):
    full_duty = "full_duty"
    modified_duty = "modified_duty"
    ttd = "ttd"                # Temporarily totally disabled
    ps = "ps"                  # Permanent and stationary / maximum medical improvement
    unknown = "unknown"


class Provenance(StrEnum):
    direct = "direct"          # The author observed or did it
    summarized = "summarized"  # The author is summarizing another record (e.g. a QME's record review)
    reported = "reported"      # The patient told the author; not a medical determination


class EventType(StrEnum):
    injury = "injury"
    visit = "visit"
    imaging = "imaging"
    therapy = "therapy"
    procedure = "procedure"
    work_status = "work_status"
    treatment_request = "treatment_request"
    ur_decision = "ur_decision"
    evaluation = "evaluation"
    payment = "payment"
    billing = "billing"


class FindingKind(StrEnum):
    inconsistency = "inconsistency"
    work_status_conflict = "work_status_conflict"
    treatment_gap = "treatment_gap"
    prior_injury = "prior_injury"
    missing_record = "missing_record"
    payment_conflict = "payment_conflict"
    qme_record_gap = "qme_record_gap"


class Citation(BaseModel):
    page: int = Field(ge=1)
    quote: str = Field(min_length=1)
    span_start: int | None = None
    span_end: int | None = None
    verified: bool = False


class ExtractedEvent(BaseModel):
    service_date: date | None
    event_type: EventType
    provider: str | None = None
    body_part: str | None = None
    diagnosis: str | None = None
    treatment: str | None = None
    work_status: WorkStatus | None = None
    restrictions: str | None = None
    summary: str
    provenance: Provenance = Provenance.direct
    quote: str = Field(description="Exact text from the page that supports this event")


class DocReference(BaseModel):
    ref_type: DocType
    ref_date: date | None = None
    ref_provider: str | None = None
    quote: str


class Finding(BaseModel):
    kind: FindingKind
    title: str
    rationale: str
    suggested_action: str
    citations: list[Citation] = Field(min_length=1)
