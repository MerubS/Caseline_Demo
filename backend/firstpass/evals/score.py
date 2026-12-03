"""Scores stored pipeline output against a case's answer key (EVAL-2 to EVAL-7, EVAL-10). Pure: no database.

Matching rules:
- Events (timeline: direct and reported): same page, service date within 1 day, compatible type (`visit` and `evaluation`
  are interchangeable). One-to-one, closest date first.
- Summaries (a QME's record review): same page and date. "Linked correctly" when the stored summary points at the stored
  event that matched the expected original.
- References: same type and page, date within 2 days. "Resolved correctly" when the stored matched page is the expected
  document's first page, or both are empty (the record should stay missing).
- Duplicates: expected (page, original page) pairs against the stored ones.
- Findings: same kind and at least one cited page among the issue's evidence pages. One-to-one, most shared pages first,
  so a second finding on the same issue counts against precision.

Every metric comes with misses: expected items not found and stored items with no match, each with a reason.
"""
from dataclasses import dataclass, field
from datetime import date

from ..citations import verify

COMPATIBLE = [{"visit", "evaluation"}]
# REQUIREMENTS.md section 6. Key -> (op, target).
TARGETS = {
    "event_recall": (">=", 0.90), "event_precision": (">=", 0.85), "finding_recall": (">=", 0.80),
    "missing_recall": (">=", 0.90), "citation_accuracy": (">=", 0.98), "duplicate_rate": ("<=", 0.03),
    "cost_per_60_pages": ("<=", 1.00),
}


@dataclass
class Stored:
    """What the pipeline stored for a claim, as plain rows (see load.py)."""
    events: list[dict] = field(default_factory=list)      # id, page, date, type, provenance, original_event_id, quote, verified
    refs: list[dict] = field(default_factory=list)        # page, ref_type, ref_date, matched_page, quote
    duplicates: list[tuple[int, int]] = field(default_factory=list)  # (page, original page)
    findings: list[dict] = field(default_factory=list)    # id, kind, title, verified, status, citations [{page, ...}]
    page_texts: dict[int, str] = field(default_factory=dict)
    usage: dict = field(default_factory=dict)             # tokens, cost_usd, seconds, pages, failed_pages, unpriced


def _d(v) -> date | None:
    return v if isinstance(v, date) or v is None else date.fromisoformat(str(v)[:10])


def _days(a, b) -> int | None:
    a, b = _d(a), _d(b)
    return None if a is None or b is None else abs((a - b).days)


def _within(a, b, days: int) -> bool:
    d = _days(a, b)
    return d is not None and d <= days


def compatible(a: str, b: str) -> bool:
    return a == b or any({a, b} <= group for group in COMPATIBLE)


def _ratio(n: int, d: int) -> float:
    return round(n / d, 4) if d else 1.0


def _one_to_one(expected: list, stored: list, score) -> dict[int, int]:
    """Greedy one-to-one pairing. `score(e, s)` is None for no match, else a sort key (lower is better)."""
    pairs = sorted((k, i, j) for i, e in enumerate(expected) for j, s in enumerate(stored)
                   if (k := score(e, s)) is not None)
    used_e: dict[int, int] = {}
    used_s: set[int] = set()
    for _, i, j in pairs:
        if i not in used_e and j not in used_s:
            used_e[i] = j
            used_s.add(j)
    return used_e


def _present(quote: str, text: str | None) -> bool:
    return bool(text) and verify(quote, text).verified


# ---- events -----------------------------------------------------------------------------------------------------------
def _event_score(e: dict, s: dict):
    days = _days(e["date"], s["date"])
    if e["page"] != s["page"] or days is None or days > 1 or not compatible(e["type"], s["type"]):
        return None
    return (days, e["type"] != s["type"])


def match_events(expected: list[dict], stored: list[dict], dup_pages: dict[int, int], texts: dict[int, str]):
    """Returns ({expected event_id: stored event}, misses)."""
    pairs = _one_to_one(expected, stored, _event_score)
    misses = []
    for i, e in enumerate(expected):
        if i in pairs:
            continue
        same_page = [s for s in stored if s["page"] == e["page"]]
        elsewhere = [s for s in stored if s["page"] != e["page"] and compatible(e["type"], s["type"])
                     and _within(e["date"], s["date"], 1)]
        near = min(same_page, key=lambda s: _days(e["date"], s["date"]) if s["date"] else 9999, default=None)
        if elsewhere:
            reason = f"found on p. {elsewhere[0]['page']} instead"
        elif not same_page:
            reason = "nothing extracted from this page"
        elif near and _within(e["date"], near["date"], 1) and not compatible(e["type"], near["type"]):
            reason = f"extracted as {near['type']}"
        elif near:
            reason = f"nearest on this page: {near['type']} {near['date'] or 'undated'}"
        else:
            reason = "no match"
        misses.append({"expected": f"{e['date']} {e['type']}: {e.get('summary', '')}".strip(), "produced": reason,
                       "page": e["page"], "date": str(e["date"]), "quote": e["quote"], "reason": reason, "kind": "missed",
                       "present_in_text": _present(e["quote"], texts.get(e["page"]))})
    matched = set(pairs.values())
    for j, s in enumerate(stored):
        if j in matched:
            continue
        reason = (f"p. {s['page']} is a rescan of p. {dup_pages[s['page']]} that was not marked as a duplicate"
                  if s["page"] in dup_pages else "not in the answer key")
        misses.append({"expected": None, "produced": f"{s['date']} {s['type']}", "page": s["page"], "date": str(s["date"]),
                       "quote": s["quote"], "reason": reason, "kind": "extra"})
    return {expected[i]["event_id"]: stored[j] for i, j in pairs.items()}, misses


def match_summaries(expected: list[dict], stored: list[dict], event_map: dict[str, dict]):
    """Returns (matched count, correctly linked count, misses)."""
    def score(e, s):
        if e["page"] != s["page"] or _days(e["date"], s["date"]) != 0:
            return None
        return (not compatible(e["type"], s["type"]),)

    pairs = _one_to_one(expected, stored, score)
    linked, misses = 0, []
    for i, e in enumerate(expected):
        want = event_map.get(e["original_event_id"])
        if i not in pairs:
            misses.append({"expected": f"{e['date']} summary of p. {e['original_page']}", "produced": "no summary found",
                           "page": e["page"], "date": str(e["date"]), "quote": e["quote"], "reason": "no summary found",
                           "kind": "missed"})
            continue
        s = stored[pairs[i]]
        if want is not None and s["original_event_id"] == want["id"]:
            linked += 1
            continue
        if want is None:
            reason = f"the original (p. {e['original_page']}) was not extracted, so it cannot be linked"
        elif not s["original_event_id"]:
            reason = "not linked to any original"
        else:
            reason = f"linked to {s.get('original_page') and 'p. ' + str(s['original_page']) or 'another event'} " \
                     f"instead of p. {e['original_page']}"
        misses.append({"expected": f"{e['date']} summary of p. {e['original_page']}", "produced": reason, "page": e["page"],
                       "date": str(e["date"]), "quote": e["quote"], "reason": reason, "kind": "wrong_link"})
    return len(pairs), linked, misses


# ---- references -------------------------------------------------------------------------------------------------------
def match_refs(expected: list[dict], stored: list[dict], doc_first_page: dict[str, int]):
    """Returns (matched, resolved correctly, misses)."""
    def score(e, s):
        days = _days(e["ref_date"], s["ref_date"])
        if e["ref_type"] != s["ref_type"] or e["page"] != s["page"] or days is None or days > 2:
            return None
        return (days,)

    pairs = _one_to_one(expected, stored, score)
    resolved, misses = 0, []
    for i, e in enumerate(expected):
        label = f"{e['ref_type']} {e['ref_date']}"
        if i not in pairs:
            same = [s for s in stored if s["page"] == e["page"]]
            reason = ("no reference extracted from this page" if not same
                      else "page has references, but not this type and date: "
                      + ", ".join(f"{s['ref_type']} {s['ref_date']}" for s in same[:3]))
            misses.append({"expected": label, "produced": reason, "page": e["page"], "date": str(e["ref_date"]),
                           "quote": e["quote"], "reason": reason, "kind": "missed"})
            continue
        want = doc_first_page.get(e["resolves_to"]) if e["resolves_to"] else None
        got = stored[pairs[i]]["matched_page"]
        if got == want:
            resolved += 1
        else:
            reason = (f"matched p. {got}, but it should stay missing" if want is None
                      else f"still unmatched; expected p. {want}" if got is None else f"matched p. {got}; expected p. {want}")
            misses.append({"expected": f"{label} resolved to {f'p. {want}' if want else 'nothing'}", "produced": reason,
                           "page": e["page"], "date": str(e["ref_date"]), "quote": e["quote"], "reason": reason,
                           "kind": "wrong_resolution"})
    matched = set(pairs.values())
    for j, s in enumerate(stored):
        if j not in matched:
            misses.append({"expected": None, "produced": f"{s['ref_type']} {s['ref_date']}", "page": s["page"],
                           "date": str(s["ref_date"]), "quote": s["quote"], "reason": "not in the answer key", "kind": "extra"})
    return len(pairs), resolved, misses


# ---- duplicates -------------------------------------------------------------------------------------------------------
def match_duplicates(expected: list[tuple[int, int]], stored: list[tuple[int, int]]):
    exp, got = set(expected), set(stored)
    misses = [{"expected": f"p. {p} duplicates p. {o}", "produced": "not marked as a duplicate" if p not in dict(got)
               else f"marked as a duplicate of p. {dict(got)[p]}", "page": p, "reason": "missed", "kind": "missed"}
              for p, o in sorted(exp - got)]
    misses += [{"expected": None, "produced": f"p. {p} marked as a duplicate of p. {o}", "page": p,
                "reason": "not a duplicate in the answer key", "kind": "extra"} for p, o in sorted(got - exp)]
    return len(exp & got), misses


# ---- findings ---------------------------------------------------------------------------------------------------------
def _pages(f: dict) -> set[int]:
    return {c["page"] for c in f["citations"]}


def match_findings(issues: list[dict], findings: list[dict]):
    """Returns ({issue index: finding index}, misses)."""
    def score(issue, f):
        order = [e["page"] for e in issue["evidence"]]
        shared = _pages(f) & set(order)
        # Most shared pages first; on a tie, the finding citing the issue's first (main) evidence page.
        return None if issue["kind"] != f["kind"] or not shared else (-len(shared), min(order.index(p) for p in shared))

    pairs = _one_to_one(issues, findings, score)
    misses = []
    for i, issue in enumerate(issues):
        if i not in pairs:
            same_kind = [f for f in findings if f["kind"] == issue["kind"]]
            reason = (f"no {issue['kind']} finding" if not same_kind
                      else f"{len(same_kind)} {issue['kind']} finding(s), none citing pp. "
                      + ", ".join(str(e["page"]) for e in issue["evidence"]))
            misses.append({"expected": f"{issue['issue_id']} {issue['title']}", "produced": reason,
                           "page": issue["evidence"][0]["page"], "reason": reason, "kind": "missed"})
    matched = set(pairs.values())
    for j, f in enumerate(findings):
        if j not in matched:
            taken = any(issue["kind"] == f["kind"] and _pages(f) & {e["page"] for e in issue["evidence"]} for issue in issues)
            reason = "a second finding on an issue already matched" if taken else "no planted issue of this kind cites these pages"
            misses.append({"expected": None, "produced": f["title"], "page": min(_pages(f), default=None),
                           "reason": reason, "kind": "extra"})
    return pairs, misses


# ---- everything -------------------------------------------------------------------------------------------------------
def score(key: dict, stored: Stored, issues: list[dict] | None = None, ocr_report: dict | None = None) -> dict:
    """The metrics, counts and misses. `issues` defaults to every planted issue in the key (pass a subset to score a
    run that saw only some batches)."""
    dup_pages = {d["page"]: d["duplicate_of_page"] for d in key.get("duplicate_pages", [])}
    timeline = [s for s in stored.events if s["provenance"] in ("direct", "reported")]
    summaries = [s for s in stored.events if s["provenance"] == "summarized"]

    event_map, event_misses = match_events(key["timeline"], timeline, dup_pages, stored.page_texts)
    found = len(event_map)
    s_matched, s_linked, summary_misses = match_summaries(key.get("summarized_events", []), summaries, event_map)
    doc_first = {d["doc"]: d["first_page"] for d in key.get("documents", [])}
    r_matched, r_resolved, ref_misses = match_refs(key.get("references", []), stored.refs, doc_first)
    exp_dups = [(d["page"], d["duplicate_of_page"]) for d in key.get("duplicate_pages", [])]
    d_found, dup_misses = match_duplicates(exp_dups, stored.duplicates)

    issues = key.get("findings", []) if issues is None else issues
    f_pairs, finding_misses = match_findings(issues, stored.findings)

    # Duplicate rate (EVAL-6): timeline events that repeat another: on an unmarked rescan, or a second extraction of an
    # event already matched on the same page.
    matched_ids = {s["id"] for s in event_map.values()}
    repeats = [s for s in timeline if s["id"] not in matched_ids and (
        s["page"] in dup_pages or any(m["page"] == s["page"] and compatible(m["type"], s["type"])
                                      and _within(m["date"], s["date"], 1) for m in event_map.values()))]

    # Citation accuracy (EVAL-5): citations of displayed (verified) findings that match an issue, on its evidence pages.
    cited = on_evidence = 0
    for i, j in f_pairs.items():
        f = stored.findings[j]
        if not f["verified"] or f.get("status") == "unverified":
            continue
        evidence = {e["page"] for e in issues[i]["evidence"]}
        cited += len(f["citations"])
        on_evidence += sum(c["page"] in evidence for c in f["citations"])

    by_kind = {}
    for i, issue in enumerate(issues):
        k = by_kind.setdefault(issue["kind"], [0, 0])
        k[0] += i in f_pairs
        k[1] += 1

    u = stored.usage
    pages = u.get("pages") or key.get("pages_total") or 0
    metrics = {
        "event_recall": _ratio(found, len(key["timeline"])),
        "event_precision": _ratio(found, len(timeline)),
        "summary_link_accuracy": _ratio(s_linked, len(key.get("summarized_events", []))),
        "reference_recall": _ratio(r_matched, len(key.get("references", []))),
        "reference_precision": _ratio(r_matched, len(stored.refs)),
        "reference_resolution_accuracy": _ratio(r_resolved, r_matched),
        "duplicate_recall": _ratio(d_found, len(exp_dups)),
        "duplicate_precision": _ratio(d_found, len(stored.duplicates)),
        "duplicate_rate": _ratio(len(repeats), len(timeline)) if timeline else 0.0,
        "unverified_rate": _ratio(sum(not s["verified"] for s in stored.events), len(stored.events)) if stored.events else 0.0,
        "finding_recall": _ratio(len(f_pairs), len(issues)),
        "finding_precision": _ratio(len(f_pairs), len(stored.findings)),
        "missing_recall": _ratio(*by_kind.get("missing_record", [0, 0])) if "missing_record" in by_kind else 1.0,
        "citation_accuracy": _ratio(on_evidence, cited),
        **{f"finding_recall_{k}": _ratio(hit, n) for k, (hit, n) in sorted(by_kind.items())},
        "tokens": float(u.get("tokens", 0)),
        # Left out when a model has no configured price: $0 would look like it meets the cost target.
        **({} if u.get("unpriced") else {
            "cost_per_file": round(float(u.get("cost_usd", 0.0)), 4),
            "cost_per_60_pages": round(float(u.get("cost_usd", 0.0)) * 60 / pages, 4) if pages else 0.0}),
        "seconds": round(float(u.get("seconds", 0.0)), 1),
        "minutes_per_file": round(float(u.get("seconds", 0.0)) / 60, 2),
        "failed_pages": float(u.get("failed_pages", 0)),
    }
    if ocr_report:
        metrics["ocr_quote_recall"] = float(ocr_report.get("totals", {}).get("quote_recall", 0.0))
    counts = {"expected_events": len(key["timeline"]), "stored_timeline_events": len(timeline), "matched_events": found,
              "expected_summaries": len(key.get("summarized_events", [])), "stored_summaries": len(summaries),
              "matched_summaries": s_matched, "expected_references": len(key.get("references", [])),
              "stored_references": len(stored.refs), "expected_issues": len(issues), "stored_findings": len(stored.findings),
              "matched_issues": len(f_pairs), "repeated_events": len(repeats)}
    misses = {"events": event_misses, "summaries": summary_misses, "references": ref_misses, "duplicates": dup_misses,
              "findings": finding_misses}
    return {"metrics": metrics, "counts": counts, "misses": misses, "unpriced": u.get("unpriced", [])}


def meets(metric: str, value: float) -> bool | None:
    if metric not in TARGETS:
        return None
    op, target = TARGETS[metric]
    return value >= target if op == ">=" else value <= target
