"""The seven deterministic checks (AGT-9). Pure functions over repo rows: no database, no model.

Each check returns `Candidate`s. Dates are compared in code so the agent never does date arithmetic; the
agent later explains and cites what these checks find. Rows come from `events_for_rules`, `refs_for_rules` and
`documents_for_rules`, which already leave out rescanned duplicate pages. Each check reads only the provenance it
needs (direct or reported), so summarized events (a QME's record review) never count twice.
"""
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Literal

from rapidfuzz import fuzz

from .. import config
from ..models import FindingKind

TREATMENT_TYPES = {"visit", "therapy", "imaging", "procedure", "evaluation"}
PHYSICIAN_DOCS = {"doctor_first_report", "pr2", "pr4", "qme_report", "office_visit"}
RETURN_TO_WORK = {"full_duty", "modified_duty"}
STATUS_WINDOW_DAYS = 14
UR_MATCH_MIN = 60
MECHANISM_SAME_MIN = 70
# A payment entry that says benefits stopped.
_STOPPED = re.compile(r"\b(terminat|stopp|ceas|discontinu|suspend)\w*", re.I)

DOC_LABELS = {
    "dwc1": "claim form (DWC-1)", "employer_report": "employer's report (Form 5020)",
    "doctor_first_report": "doctor's first report (Form 5021)", "pr2": "PR-2 progress report",
    "pr4": "PR-4 permanent and stationary report", "rfa": "request for authorization", "ur_decision": "UR decision",
    "imaging_report": "imaging report", "pt_note": "physical therapy note", "office_visit": "office visit note",
    "qme_report": "QME report", "bill": "bill", "eor": "explanation of review", "payment_log": "payment log",
    "custodian_declaration": "custodian declaration", "letter": "letter",
}
STATUS_LABELS = {"full_duty": "full duty", "modified_duty": "modified duty", "ttd": "temporarily totally disabled",
                 "ps": "permanent and stationary"}
# Words that name the same body region. General anatomy vocabulary, not tied to any one file.
REGIONS = {
    "low back": ("lumbar", "low back", "lower back", "lumbosacral"),
    "mid back": ("thoracic", "mid back", "middle back", "upper back"),
    "neck": ("cervical", "neck"),
    "shoulder": ("shoulder", "rotator cuff"),
    "knee": ("knee",),
    "hip": ("hip",),
    "elbow": ("elbow",),
    "wrist": ("wrist", "carpal"),
    "ankle": ("ankle",),
    "foot": ("foot", "plantar"),
}


@dataclass
class Candidate:
    kind: FindingKind
    key: dict
    title: str
    rationale: str
    suggested_action: str
    citations: list[dict]                      # [{page, quote}]
    confidence: Literal["high", "needs_judgment"]


@dataclass
class ClaimData:
    injury_date: date | None
    body_parts: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    refs: list[dict] = field(default_factory=list)
    documents: list[dict] = field(default_factory=list)


def _norm_value(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    if isinstance(v, str):
        s = " ".join(v.lower().split())
        try:
            return datetime.strptime(s, "%m/%d/%Y").date().isoformat()
        except ValueError:
            return s
    return v


def fingerprint(kind: str, key: dict) -> str:
    """Stable across runs (INC-4): SHA-1 of the kind and the key with ISO dates, lowercased text and sorted keys."""
    norm = {k.lower(): _norm_value(v) for k, v in key.items()}
    return hashlib.sha1(f"{kind}|{json.dumps(norm, sort_keys=True)}".encode()).hexdigest()


def mdy(d: date | None) -> str:
    return d.strftime("%m/%d/%Y") if d else "an unknown date"


def _label(doc_type: str | None) -> str:
    return DOC_LABELS.get(doc_type or "", (doc_type or "record").replace("_", " "))


def _cite(row: dict) -> dict:
    return {"page": row["page"], "quote": row["quote"]}


def _pages(rows: list[dict]) -> str:
    return ", ".join(f"p. {n}" for n in sorted({r["page"] for r in rows}))


def region(body_part: str | None) -> str | None:
    if not body_part or not body_part.strip():
        return None
    text = " ".join(body_part.lower().split())
    for name, words in REGIONS.items():
        if any(w in text for w in words):
            return name
    return text


_CREDENTIALS = re.compile(r"\b(dr|md|do|dpt|pt|dc|np|pa|rn|phd|inc|llc|lp|corp)\b\.?")


def same_provider(a: str | None, b: str | None) -> bool:
    """Loose name match that ignores credentials, so 'Dr. Lee' matches 'Ann Lee, MD'."""
    if not a or not b:
        return False
    x, y = (" ".join(_CREDENTIALS.sub(" ", re.sub(r"[^\w\s]", " ", s.lower())).split()) for s in (a, b))
    return bool(x and y) and fuzz.token_set_ratio(x, y) >= 80


def _physician_status(e: dict) -> bool:
    return (e["event_type"] == "work_status" and e["provenance"] == "direct" and e["doc_type"] in PHYSICIAN_DOCS
            and e["service_date"] is not None and e["work_status"] not in (None, "unknown"))


# 1 ---------------------------------------------------------------------------------------------------------------
def treatment_gaps(data: ClaimData) -> list[Candidate]:
    gap = config.TREATMENT_GAP_DAYS
    first_by_date: dict[date, dict] = {}
    for e in data.events:
        d = e["service_date"]
        if (e["provenance"] == "direct" and e["event_type"] in TREATMENT_TYPES and d is not None
                and (data.injury_date is None or d >= data.injury_date)):
            if d not in first_by_date or e["page"] < first_by_date[d]["page"]:
                first_by_date[d] = e
    days = sorted(first_by_date)
    out = []
    for start, end in pairwise(days):
        n = (end - start).days
        if n <= gap:
            continue
        a, b = first_by_date[start], first_by_date[end]
        out.append(Candidate(
            FindingKind.treatment_gap, {"start": start, "end": end},
            f"Treatment gap of {n} days ({mdy(start)} to {mdy(end)})",
            f"No treatment is recorded between the {a['event_type']} on {mdy(start)} (p. {a['page']}) and the "
            f"{b['event_type']} on {mdy(end)} (p. {b['page']}), a gap of {n} days. A gap longer than {gap} days can "
            f"support an argument that later treatment is not related to the injury.",
            "Ask the applicant's attorney and the treating physician whether any treatment took place between these "
            "dates, and subpoena any records that exist.",
            [_cite(a), _cite(b)], "high"))
    return out


# 2 ---------------------------------------------------------------------------------------------------------------
def _compatible(ref: dict, doc_type: str | None, doc_date: date | None, names: tuple) -> bool:
    """The reference could describe this document: same type, same date if it gives one, same author if it names one."""
    return (ref["ref_type"] == doc_type and ref["ref_date"] in (None, doc_date)
            and (not ref["ref_provider"] or any(same_provider(ref["ref_provider"], n) for n in names)))


def missing_records(data: ClaimData) -> list[Candidate]:
    groups: dict[str, list[dict]] = {}
    for r in data.refs:
        if r["matched"]:
            continue
        # The document naming itself, e.g. a form's own title block. With neither a date nor a provider, a type match
        # alone could be any earlier record of that type, so it is not treated as self.
        if (r["ref_date"] or r["ref_provider"]) and _compatible(
                r, r["doc_type"], r["doc_date"], (r["doc_author"], r["doc_facility"])):
            continue
        if r["ref_type"] in ("custodian_declaration", "bill") and any(
                _compatible(r, d["doc_type"], d["doc_date"], (d["author"], d["author_facility"])) for d in data.documents):
            continue
        key = {"ref_type": r["ref_type"], "ref_date": r["ref_date"], "provider": r["ref_provider"]}
        groups.setdefault(fingerprint(FindingKind.missing_record, key), []).append(r)
    out = []
    for rows in groups.values():
        r = rows[0]
        what = _label(r["ref_type"]) + (f" dated {mdy(r['ref_date'])}" if r["ref_date"] else "") + (
            f" from {r['ref_provider']}" if r["ref_provider"] else "")
        out.append(Candidate(
            FindingKind.missing_record, {"ref_type": r["ref_type"], "ref_date": r["ref_date"], "provider": r["ref_provider"]},
            f"Missing record: {what}",
            f"The file refers to the {what} ({_pages(rows)}), but that record is not in the file.",
            f"Request the record from {r['ref_provider'] or 'its author'}; subpoena it if it is not produced.",
            # Without a date or provider we cannot tell which record is meant, or whether it is already in the file.
            [_cite(x) for x in rows], "high" if r["ref_date"] or r["ref_provider"] else "needs_judgment"))
    return out


# 3---------------------------------------------------------------------------------------------------------------
def requests_without_ur(data: ClaimData) -> list[Candidate]:
    window = config.UR_WINDOW_DAYS
    urs = [e for e in data.events if e["event_type"] == "ur_decision" and e["provenance"] == "direct" and e["service_date"]]
    by_date: dict[date, list[dict]] = {}
    for e in data.events:
        if not (e["event_type"] == "treatment_request" and e["provenance"] == "direct" and e["doc_type"] == "rfa"
                and e["service_date"]):
            continue
        what = (e["treatment"] or e["summary"]).lower()
        decided = any(
            timedelta(0) <= u["service_date"] - e["service_date"] <= timedelta(days=window)
            and fuzz.token_set_ratio(what, (u["treatment"] or u["summary"]).lower()) >= UR_MATCH_MIN for u in urs)
        if not decided:
            by_date.setdefault(e["service_date"], []).append(e)
    out = []
    for d, rows in sorted(by_date.items()):
        treatments = "; ".join(dict.fromkeys(r["treatment"] or r["summary"] for r in rows))
        out.append(Candidate(
            FindingKind.missing_record, {"ref_type": "ur_decision", "for_request_date": d},
            f"No utilization review decision for the {mdy(d)} request",
            f"The request for authorization dated {mdy(d)} ({_pages(rows)}) asks for: {treatments}. The file has no "
            f"utilization review decision on that treatment within {window} days of the request.",
            "Confirm with the claims administrator whether UR decided this request and when. If a decision exists, "
            "add it to the file; if not, assess the exposure from an untimely or missing UR decision.",
            [_cite(r) for r in rows], "high"))
    return out


# 4 ---------------------------------------------------------------------------------------------------------------
def work_status_conflicts(data: ClaimData) -> list[Candidate]:
    physician = [e for e in data.events if _physician_status(e)]
    reported = [e for e in data.events if e["event_type"] == "work_status" and e["provenance"] == "reported"
                and e["service_date"] and e["work_status"] not in (None, "unknown")]
    out = []
    for p in physician:
        for r in reported:
            if abs((r["service_date"] - p["service_date"]).days) > STATUS_WINDOW_DAYS or p["work_status"] == r["work_status"]:
                continue
            ps, rs = STATUS_LABELS.get(p["work_status"], p["work_status"]), STATUS_LABELS.get(r["work_status"], r["work_status"])
            out.append(Candidate(
                FindingKind.work_status_conflict, {"physician_date": p["service_date"], "other_date": r["service_date"]},
                f"Work status conflict: {ps} on {mdy(p['service_date'])}, reported {rs} on {mdy(r['service_date'])}",
                f"The physician's report of {mdy(p['service_date'])} (p. {p['page']}) records the applicant as {ps}. "
                f"A {_label(r['doc_type'])} of {mdy(r['service_date'])} (p. {r['page']}) records the applicant's "
                f"own report of {rs}. The second is the applicant's own account, not a medical determination.",
                "Ask the treating physician to confirm work status for this period, and check employer and wage records "
                "for days actually worked.",
                [_cite(p), _cite(r)], "needs_judgment"))
    return out


# 5 ---------------------------------------------------------------------------------------------------------------
def payment_conflicts(data: ClaimData) -> list[Candidate]:
    physician = sorted((e for e in data.events if _physician_status(e)), key=lambda e: (e["service_date"], e["page"]))
    out = []
    for pay in data.events:
        if not (pay["event_type"] == "payment" and pay["provenance"] == "direct" and pay["service_date"]
                and _STOPPED.search(f"{pay['summary']} {pay['quote']}")):
            continue
        after = [e for e in physician if e["service_date"] > pay["service_date"]]
        ttd = next((e for e in after if e["work_status"] == "ttd"), None)
        if ttd is None or any(e["work_status"] in RETURN_TO_WORK and e["service_date"] < ttd["service_date"] for e in after):
            continue
        out.append(Candidate(
            FindingKind.payment_conflict, {"payment_event_date": pay["service_date"]},
            f"Benefits stopped {mdy(pay['service_date'])} while the physician keeps the applicant temporarily totally disabled",
            f"The payment record (p. {pay['page']}) shows benefits stopped on {mdy(pay['service_date'])}. The physician's "
            f"report of {mdy(ttd['service_date'])} (p. {ttd['page']}) still records the applicant as temporarily totally "
            f"disabled, and no physician report in between releases the applicant to work.",
            "Confirm the basis for stopping temporary disability. If no physician report supports it, review whether "
            "benefits are owed and the penalty exposure.",
            [_cite(pay), _cite(ttd)], "high"))
    return out


# 6 ---------------------------------------------------------------------------------------------------------------
def prior_injury_candidates(data: ClaimData) -> list[Candidate]:
    if data.injury_date is None:
        return []
    claimed = {region(b) for b in data.body_parts} - {None}
    if not claimed:
        claimed = {region(e["body_part"]) for e in data.events
                   if e["event_type"] == "injury" and e["service_date"] == data.injury_date} - {None}
    by_region: dict[str, list[dict]] = {}
    for e in data.events:
        reg = region(e["body_part"])
        if e["provenance"] == "direct" and e["service_date"] and e["service_date"] < data.injury_date and reg in claimed:
            by_region.setdefault(reg, []).append(e)
    out = []
    for reg, rows in sorted(by_region.items()):
        rows.sort(key=lambda e: (e["service_date"], e["page"]))
        first, last = rows[0], rows[-1]
        span = mdy(first["service_date"]) + ("" if last is first else f" to {mdy(last['service_date'])}")
        out.append(Candidate(
            FindingKind.prior_injury, {"body_part": reg, "earliest_prior_date": first["service_date"]},
            f"Earlier {reg} treatment before the date of injury ({span})",
            f"Records dated before the {mdy(data.injury_date)} date of injury show {reg} complaints or treatment "
            f"({len(rows)} entries, {span}; {_pages(rows)}). Earlier problems with the same body part may bear on "
            f"causation and apportionment.",
            "Send these records to the QME and ask for an opinion on apportionment to the earlier condition.",
            [_cite(first)] + ([] if last is first else [_cite(last)]), "needs_judgment"))
    return out


# 7 ---------------------------------------------------------------------------------------------------------------
def mechanism_candidates(data: ClaimData) -> list[Candidate]:
    first_per_doc: dict[str, dict] = {}
    for e in sorted(data.events, key=lambda e: e["page"]):
        # Only accounts of this injury: an earlier injury's history is check 6's business.
        if (e["event_type"] == "injury" and e["provenance"] == "reported"
                and (data.injury_date is None or e["service_date"] in (None, data.injury_date))):
            first_per_doc.setdefault(e["document_id"] or f"page {e['page']}", e)
    accounts = list(first_per_doc.values())
    differ = any(fuzz.ratio(a["quote"].lower(), b["quote"].lower()) < MECHANISM_SAME_MIN
                 for i, a in enumerate(accounts) for b in accounts[i + 1:])
    if len(accounts) < 2 or not differ:
        return []
    docs = "; ".join(f"{_label(e['doc_type'])} (p. {e['page']})" for e in accounts)
    return [Candidate(
        FindingKind.inconsistency, {"topic": "mechanism_of_injury"},
        "Accounts of how the injury happened differ",
        f"{len(accounts)} documents describe how the injury happened, in wording that does not agree: {docs}. "
        f"Differing accounts can bear on whether the injury happened at work as claimed.",
        "Compare the accounts side by side and consider questioning the applicant on the mechanism of injury at deposition.",
        [_cite(e) for e in accounts], "needs_judgment")]


CHECKS = (treatment_gaps, missing_records, requests_without_ur, work_status_conflicts, payment_conflicts,
          prior_injury_candidates, mechanism_candidates)


def all_candidates(data: ClaimData) -> list[Candidate]:
    return [c for check in CHECKS for c in check(data)]
