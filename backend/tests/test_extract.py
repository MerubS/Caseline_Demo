"""Structured output, classification, grouping, extraction windows, quote repair, linking and matching.
A fake Bedrock client stands in for the model (MOD-4): no network."""
import json
from datetime import date

import pytest
from botocore.exceptions import ClientError
from pydantic import BaseModel

from firstpass import bedrock, prompts
from firstpass.extract.classify import classify_page
from firstpass.extract.events import extract_document, windows
from firstpass.extract.group import group_pages, parse_label
from firstpass.extract.link import link_summaries, match_references
from firstpass.extract.types import (
    DocCandidate,
    DocExtraction,
    DocGroup,
    DocReferenceOut,
    ExtractedEventOut,
    PageClass,
)
from firstpass.extract.verify import verify_extraction
from firstpass.models import DocType


class FakeBedrock:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r(kwargs) if callable(r) else r


def tool_reply(name: str, data: dict, uid: str = "tu1", tokens: tuple[int, int] = (100, 20)) -> dict:
    return {"output": {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": uid, "name": name, "input": data}}]}},
            "stopReason": "tool_use", "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]}}


def text_reply(text: str, tokens: tuple[int, int] = (80, 30)) -> dict:
    return {"output": {"message": {"role": "assistant", "content": [{"text": text}]}}, "stopReason": "end_turn",
            "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]}}


@pytest.fixture
def fake(request):
    created = []

    def install(*responses):
        f = FakeBedrock(*responses)
        bedrock.set_client(f)
        created.append(f)
        return f

    yield install
    bedrock.set_client(None)
    bedrock._no_forced_tool.clear()


class Thing(BaseModel):
    name: str
    count: int


# 1. structured ---------------------------------------------------------------------------------

def test_structured_forces_the_tool(fake):
    f = fake(tool_reply("record_thing", {"name": "x", "count": 2}))
    out, usage = bedrock.structured("m-small", "sys", "hi", Thing, "record_thing")
    assert out == Thing(name="x", count=2)
    assert (usage.model_id, usage.input_tokens, usage.output_tokens) == ("m-small", 100, 20)
    tc = f.calls[0]["toolConfig"]
    assert tc["toolChoice"] == {"tool": {"name": "record_thing"}}
    assert tc["tools"][0]["toolSpec"]["inputSchema"]["json"]["required"] == ["name", "count"]


def test_structured_falls_back_to_json_when_forced_tools_are_refused(fake):
    refuse = ClientError({"Error": {"Code": "ValidationException",
                                    "Message": "This model doesn't support the toolConfig.toolChoice.tool field."}}, "Converse")
    f = fake(refuse, text_reply('Here it is:\n```json\n{"name": "y", "count": 3}\n```'),
             text_reply('{"name": "z", "count": 4}'))
    out, usage = bedrock.structured("m-nofc", "sys", "hi", Thing, "record_thing")
    assert out == Thing(name="y", count=3)
    assert "toolConfig" not in f.calls[1] and "JSON schema" in f.calls[1]["system"][0]["text"]
    # Remembered: the next call goes straight to JSON.
    assert bedrock.structured("m-nofc", "sys", "again", Thing, "record_thing")[0].name == "z"
    assert len(f.calls) == 3 and "toolConfig" not in f.calls[2]


def test_structured_retries_once_with_the_validation_error(fake):
    f = fake(tool_reply("record_thing", {"name": "x"}, uid="a"), tool_reply("record_thing", {"name": "x", "count": 1}, uid="b"))
    out, usage = bedrock.structured("m", "sys", "hi", Thing, "record_thing")
    assert out.count == 1 and usage.input_tokens == 200
    retry = f.calls[1]["messages"]
    assert retry[1]["role"] == "assistant"
    result = retry[2]["content"][0]["toolResult"]
    assert result["toolUseId"] == "a" and result["status"] == "error" and "count" in result["content"][0]["text"]


def test_structured_raises_with_raw_output_after_two_failures(fake):
    fake(tool_reply("record_thing", {"name": 1}), tool_reply("record_thing", {"count": "many"}))
    with pytest.raises(bedrock.ExtractionError) as err:
        bedrock.structured("m", "sys", "hi", Thing, "record_thing")
    assert json.loads(err.value.raw) == {"count": "many"}
    assert err.value.usage.input_tokens == 200


def test_structured_retries_unparseable_json(fake):
    refuse = ClientError({"Error": {"Code": "ValidationException", "Message": "toolChoice is not supported"}}, "Converse")
    f = fake(refuse, text_reply("I cannot comply."), text_reply('{"name": "ok", "count": 5}'))
    assert bedrock.structured("m-json", "sys", "hi", Thing, "record_thing")[0].count == 5
    assert "did not validate" in f.calls[2]["messages"][-1]["content"][0]["text"]


def test_other_client_errors_are_raised(fake):
    fake(ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow down"}}, "Converse"))
    with pytest.raises(ClientError):
        bedrock.structured("m", "sys", "hi", Thing, "record_thing")


# 7. prompts ------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["classify_v1", "extract_v1"])
def test_prompt_files_load_with_their_version_and_are_generic(name):
    p = prompts.load(name)
    assert p.version == name and len(p.text) > 500
    for fact in ("Ortega", "Harbor Crest", "Raman", "Westgate", "Cedar Point", "Whitfield", "Juniper", "GMC-26"):
        assert fact not in p.text  # no file A facts in prompts


def test_classify_page_carries_version_tokens_and_trims_the_page(fake, monkeypatch):
    monkeypatch.setattr(bedrock.config, "MODEL_PRICES", {bedrock.config.CLASSIFY_MODEL_ID: (1.0, 2.0)})
    f = fake(tool_reply("record_page_class", {"doc_type": "pr2", "doc_date": "2026-04-02", "author": "Jane Roe, MD",
                                              "continues_previous": False, "page_label": "Page 1 of 2", "confidence": 0.93}))
    prev = PageClass(doc_type=DocType.rfa, continues_previous=False, confidence=0.9, prompt_version="classify_v1")
    c = classify_page("x" * 10_000, prev)
    assert c.doc_type == DocType.pr2 and c.doc_date == date(2026, 4, 2)
    assert c.prompt_version == "classify_v1" and c.input_tokens == 100 and c.cost_usd == pytest.approx(0.14)
    sent = f.calls[0]["messages"][0]["content"][0]["text"]
    assert "x" * 4000 in sent and "x" * 4001 not in sent and '"doc_type":"rfa"' in sent and "prompt_version" not in sent


# 2. grouping -----------------------------------------------------------------------------------

def pc(t: str, cont: bool, label: str | None = None, d: str | None = None, author: str | None = None) -> PageClass:
    return PageClass(doc_type=t, continues_previous=cont, page_label=label, doc_date=d, author=author, confidence=0.9)


def test_parse_label():
    assert parse_label("Page 2 of 3") == (2, 3)
    assert parse_label("P.002/006") == (2, 6)
    assert parse_label("page 4") == (4, None)
    assert parse_label("Exhibit B") is None and parse_label(None) is None


def test_six_page_report_is_one_document():
    classes = [pc("qme_report", i > 0, f"Page {i + 1} of 6", "2026-07-20" if i == 0 else None, "S. Evaluator, MD")
               for i in range(6)]
    groups = group_pages(classes)
    assert len(groups) == 1 and groups[0].pages == [0, 1, 2, 3, 4, 5]
    assert groups[0].doc_date == date(2026, 7, 20) and groups[0].author == "S. Evaluator, MD"


def test_two_adjacent_one_page_notes_of_the_same_type_are_two_documents():
    # The model says "continues" but each note is labelled page 1 of 1.
    labelled = [pc("pt_note", False, "Page 1 of 1", "2026-03-10"), pc("pt_note", True, "Page 1 of 1", "2026-03-17")]
    assert [g.pages for g in group_pages(labelled)] == [[0], [1]]
    # No labels, but the model says the second starts a new document.
    unlabelled = [pc("pt_note", False), pc("pt_note", False)]
    assert [g.pages for g in group_pages(unlabelled)] == [[0], [1]]


def test_new_document_on_type_change_and_after_a_finished_sequence():
    classes = [pc("pr2", False, "Page 1 of 2"), pc("pr2", True, "Page 2 of 2"),
               pc("pr2", True),  # sequence 1-of-2, 2-of-2 ended
               pc("rfa", True),  # type changed
               pc("rfa", True, "Page 2")]
    assert [g.pages for g in group_pages(classes)] == [[0, 1], [2], [3, 4]]
    assert group_pages([]) == []


# 3. windowing ----------------------------------------------------------------------------------

def test_windows():
    assert [list(w) for w in windows(8)] == [list(range(8))]
    assert [list(w) for w in windows(12)] == [list(range(8)), list(range(7, 12))]
    assert [(w.start, w.stop) for w in windows(22)] == [(0, 8), (7, 15), (14, 22)]


def test_twelve_page_document_makes_two_calls_and_merges_without_duplicates(fake):
    overlap = {"page": 108, "event_type": "evaluation", "service_date": "2026-07-20", "summary": "Exam",
               "quote": "The applicant was examined today and the findings are recorded below in full."}

    def reply(events, refs=()):
        return tool_reply("record_extraction", {"events": events, "references": list(refs)})

    first = reply([{**overlap, "page": 101, "quote": "Panel evaluation of the applicant in orthopaedic surgery today."}, overlap],
                  [{"page": 103, "ref_type": "imaging_report", "ref_date": "2026-03-14", "quote": "MRI of the lumbar spine was reviewed."}])
    second = reply([{**overlap, "summary": "Exam (seen again in the overlap)"},
                    {**overlap, "page": 112, "event_type": "work_status", "work_status": "ps",
                     "quote": "The applicant has reached maximum medical improvement as of today."}])
    f = fake(first, second)
    pages = [(100 + i, f"text of page {100 + i}") for i in range(1, 13)]
    ext = extract_document(pages, DocGroup(pages=list(range(12)), doc_type=DocType.qme_report))
    assert ext.calls == 2 and len(f.calls) == 2
    sent = [c["messages"][0]["content"][0]["text"] for c in f.calls]
    assert "=== PAGE 101 ===" in sent[0] and "=== PAGE 108 ===" in sent[0] and "=== PAGE 109 ===" not in sent[0]
    assert "=== PAGE 108 ===" in sent[1] and "=== PAGE 112 ===" in sent[1] and "=== PAGE 107 ===" not in sent[1]
    assert [e.page for e in ext.events] == [101, 108, 112]
    assert len({e.id for e in ext.events}) == 3 and len(ext.references) == 1
    assert ext.prompt_version == "extract_v1" and ext.input_tokens == 200


# 4. verify -------------------------------------------------------------------------------------

PAGE_16 = "PRIMARY TREATING PHYSICIAN'S PROGRESS REPORT\nPatient reports increased pain with prolonged\nstanding at work."
PAGE_17 = "Work status: temporarily totally disabled (TTD)\nuntil next visit.\nSignature"


def ev(page: int, quote: str, **kw) -> ExtractedEventOut:
    return ExtractedEventOut(page=page, quote=quote, service_date=kw.pop("d", date(2026, 4, 2)), event_type=kw.pop("t", "visit"),
                             summary="s", id=kw.pop("id", f"ev_{page}_{len(quote)}"), **kw)


def test_verify_passes_corrects_and_keeps_unverified():
    ext = DocExtraction(pages=[16, 17], doc_type=DocType.pr2, events=[
        ev(16, "Patient reports increased pain with prolonged standing at work."),
        ev(16, "Work status: temporarily totally disabled (TTD) until next visit.", t="work_status"),  # really on p. 17
        ev(17, "Patient was cleared for full duty without restrictions today."),  # not on any page
    ], references=[DocReferenceOut(page=99, ref_type="imaging_report", quote="Work status: temporarily totally disabled (TTD)",
                                   id="rf_1")])
    out = verify_extraction(ext, {16: PAGE_16, 17: PAGE_17})
    ok, moved, fake_quote = out.events
    assert ok.verified and not ok.page_corrected and PAGE_16[ok.span_start:ok.span_end].startswith("Patient reports")
    assert moved.verified and moved.page == 17 and moved.page_corrected
    assert not fake_quote.verified and fake_quote.verify_reason and fake_quote.page == 17
    assert len(out.events) == 3  # never drops items
    assert out.references[0].verified and out.references[0].page == 17


# 5. link_summaries -----------------------------------------------------------------------------

def test_link_summaries_by_date_and_provider_and_flags_orphans():
    original = ev(3, "q1", d=date(2026, 2, 10), provider="Jane Roe, MD", id="ev_orig")
    other_type = ev(4, "q2", d=date(2026, 2, 10), t="work_status", provider="Other Clinic", id="ev_ws")
    linked = ev(39, "q3", d=date(2026, 2, 11), provider="Dr. Jane Roe", provenance="summarized", t="evaluation", id="ev_s1")
    by_type = ev(39, "q4", d=date(2026, 2, 9), provenance="summarized", id="ev_s2")
    orphan = ev(39, "q5", d=date(2025, 1, 5), provider="Jane Roe, MD", provenance="summarized", id="ev_s3")
    out = {e.id: e for e in link_summaries([original, other_type, linked, by_type, orphan])}
    assert out["ev_s1"].original_event_id == "ev_orig" and not out["ev_s1"].original_missing  # provider match
    assert out["ev_s2"].original_event_id == "ev_orig"  # same type, 1 day off
    assert out["ev_s3"].original_event_id is None and out["ev_s3"].original_missing
    assert out["ev_orig"].original_event_id is None and not out["ev_orig"].original_missing


# 6. match_references ---------------------------------------------------------------------------

DOCS = [
    DocCandidate("doc_pr2", DocType.pr2, date(2026, 3, 18), 13, 14, "Jane Roe, MD", "Westside Occupational Medicine", "b1"),
    DocCandidate("doc_mri", DocType.imaging_report, date(2026, 3, 14), 34, 34, "R. Reader, MD", "Valley Imaging Center", "b2"),
    DocCandidate("doc_rfa", DocType.rfa, date(2026, 2, 24), 7, 7, "Jane Roe, MD", "Westside Occupational Medicine", "b1"),
]


def ref(id: str, page: int, t: str, d: date | None, provider: str | None) -> DocReferenceOut:
    return DocReferenceOut(id=id, page=page, ref_type=t, ref_date=d, ref_provider=provider, quote="q")


def test_match_references():
    refs = [
        ref("mri", 13, "imaging_report", date(2026, 3, 13), "Valley Imaging"),  # later batch, 1 day off
        ref("xray", 3, "imaging_report", date(2026, 2, 10), "Valley Imaging"),  # different date: missing
        ref("rfa", 8, "rfa", date(2026, 2, 24), "Jane Roe, MD"),
        ref("rfa_wrong_provider", 8, "rfa", date(2026, 2, 24), "Someone Else Medical Group"),
        ref("pr2_no_provider", 20, "pr2", date(2026, 3, 18), None),
        ref("self", 13, "pr2", date(2026, 3, 18), None),  # inside the document it refers to
        ref("no_date", 20, "imaging_report", None, None),
    ]
    m = match_references(refs, DOCS)
    assert m["mri"].document_id == "doc_mri" and m["mri"].first_page == 34 and m["mri"].date_diff_days == 1
    assert m["rfa"].document_id == "doc_rfa" and m["rfa"].provider_score >= 80
    assert m["pr2_no_provider"].document_id == "doc_pr2"
    assert set(m) == {"mri", "rfa", "pr2_no_provider"}
