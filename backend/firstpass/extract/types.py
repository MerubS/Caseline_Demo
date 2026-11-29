"""Shapes for classification and extraction.

`*FromModel` classes are what the model fills in (their JSON schema is sent as the tool input schema).
The `*Out` classes add what code computes afterwards: ids, quote verification, links. Keeping them apart
means the model is never asked to fill in verification fields.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import date
from typing import TypeVar

from pydantic import BaseModel, Field

from ..models import DocReference, DocType, ExtractedEvent

# ---------- classification ----------


class ClassFromModel(BaseModel):
    doc_type: DocType
    doc_date: date | None = Field(None, description="Report or visit date, not a fax or received date")
    author: str | None = Field(None, description="Person or organization that wrote or signed it, as written")
    author_facility: str | None = None
    continues_previous: bool = Field(description="Same document as the previous page")
    page_label: str | None = Field(None, description='Page numbering as printed, e.g. "Page 2 of 3"')
    confidence: float = Field(ge=0, le=1)


class PageClass(ClassFromModel):
    prompt_version: str = ""
    model_id: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class DocGroup:
    """Consecutive pages that make up one document. `pages` are indexes into the list that was grouped."""
    pages: list[int]
    doc_type: DocType
    doc_date: date | None = None
    author: str | None = None
    author_facility: str | None = None


# ---------- extraction ----------


class EventFromModel(ExtractedEvent):
    page: int = Field(description="Claim page number from the === PAGE n === marker where the quote appears")
    summarized_date: date | None = Field(None, description="For summarized events: date of the record being summarized")


class RefFromModel(DocReference):
    page: int = Field(description="Claim page number from the === PAGE n === marker where the quote appears")


class ExtractionFromModel(BaseModel):
    events: list[EventFromModel] = Field(default_factory=list)
    references: list[RefFromModel] = Field(default_factory=list)


def item_id(prefix: str, page: int, quote: str) -> str:
    """Stable id from page and quote, so the same item gets the same id across windows and re-runs."""
    return f"{prefix}_{hashlib.sha1(f'{page}|{quote}'.encode()).hexdigest()[:10]}"


class Checked(BaseModel):
    """Quote verification result added by code (CIT-2)."""
    verified: bool = False
    verify_reason: str | None = None
    span_start: int | None = None
    span_end: int | None = None
    page_corrected: bool = False


class ExtractedEventOut(EventFromModel, Checked):
    id: str = ""
    original_event_id: str | None = None
    original_missing: bool = False  # a summary whose original record is not in the file


class DocReferenceOut(RefFromModel, Checked):
    id: str = ""


class DocExtraction(BaseModel):
    pages: list[int]
    doc_type: DocType
    events: list[ExtractedEventOut] = Field(default_factory=list)
    references: list[DocReferenceOut] = Field(default_factory=list)
    prompt_version: str = ""
    model_id: str = ""
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class DocCandidate:
    """A document in the claim, as reference matching needs it."""
    id: str
    doc_type: DocType
    doc_date: date | None
    first_page: int
    last_page: int
    author: str | None = None
    author_facility: str | None = None
    batch_id: str | None = None
    extra_names: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RefMatch:
    ref_id: str
    document_id: str
    first_page: int
    date_diff_days: int
    provider_score: float | None


ItemOut = TypeVar("ItemOut", ExtractedEventOut, DocReferenceOut)
