"""Tools for the review agent (AGT-2, AGT-5). Each reads or writes through the repos and the rule code, and returns
compact, cited text (at most about 2,000 tokens) plus a one-line summary for the trace.

Writes (`confirm_finding`, `mark_unverified`, `create_finding`) are checked in code: kind and key are validated, the
fingerprint comes from the rules' `fingerprint`, every quote is verified against the stored page text, and a finding
whose citations do not all verify is stored as `unverified` (CIT-3).
"""
import logging
from collections import Counter

from .. import db
from ..db.repo import audit, chunks, claims, documents, events, findings, pages
from ..models import FindingKind
from ..rules.checks import fingerprint
from ..rules.run import _verify, against_previous, latest_batch

log = logging.getLogger(__name__)

MAX_CHARS = 8000   # about 2,000 tokens
PAGE_CHARS = 6000
CHECK = "Check: "
REVIEWED = {"accepted", "rejected", "resolved"}


class ToolError(Exception):
    """A problem the model can fix. Sent back to it as the tool result; the loop goes on."""


def _cap(text: str, limit: int = MAX_CHARS) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n[cut at {limit} characters; ask for something narrower]"


def _short(text: str, n: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"


_CITES = {"type": "array", "items": {"type": "object", "properties": {
    "page": {"type": "integer", "description": "Claim page number"},
    "quote": {"type": "string", "description": "Exact text copied from that page, 8 to 40 words"}},
    "required": ["page", "quote"]}}


def _spec(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"toolSpec": {"name": name, "description": description, "inputSchema": {"json": {
        "type": "object", "properties": properties or {}, "required": required or []}}}}


SPECS = [
    _spec("get_claim_summary", "Claim header, batches, documents by type, date range, authors and finding counts."),
    _spec("list_findings", "This claim's current findings: id, kind, confidence, status, title and cited pages.",
          {"status": {"type": "string", "enum": ["pending", "unverified", "accepted", "rejected", "resolved"]}}),
    _spec("get_timeline", "Events by date of service, one line each with page and provenance.",
          {"provider": {"type": "string"}, "doc_type": {"type": "string"}, "event_type": {"type": "string"},
           "include_summarized": {"type": "boolean", "description": "Also show summaries of other records (e.g. a QME's review)"}}),
    _spec("get_documents", "Every document: id, type, date, author and page range; rescanned duplicates are marked."),
    _spec("read_page", "The stored text of one page (up to 6,000 characters) with its document.",
          {"n": {"type": "integer"}}, ["n"]),
    _spec("search_file", "Search the file's text by meaning and keywords. Returns pages with short snippets.",
          {"query": {"type": "string"}, "doc_types": {"type": "array", "items": {"type": "string"}}}, ["query"]),
    _spec("compare_statements", "Every account of the injury (who said what, where), plus top search hits for a topic.",
          {"topic": {"type": "string"}}, ["topic"]),
    _spec("get_work_status_history", "Every work status in the file with its date, page, document and provenance."),
    _spec("get_payments", "Benefit payments and billing entries with dates, pages and quotes."),
    _spec("confirm_finding", "Confirm or sharpen an existing finding: new title, rationale and action; citations "
                             "are added to the ones it has. Removes the 'Check:' prefix.",
          {"id": {"type": "string"}, "title": {"type": "string"}, "rationale": {"type": "string"},
           "suggested_action": {"type": "string"}, "citations": _CITES},
          ["id", "title", "rationale", "suggested_action"]),
    _spec("mark_unverified", "A 'Check:' finding the records do not support: send it to the reviewer's needs-check "
                             "queue with a short reason.",
          {"id": {"type": "string"}, "reason": {"type": "string"}}, ["id", "reason"]),
    _spec("create_finding", "Raise a new finding. `key` identifies it across runs (a few short fields).",
          {"kind": {"type": "string", "enum": [k.value for k in FindingKind]}, "key": {"type": "object"},
           "title": {"type": "string"}, "rationale": {"type": "string"}, "suggested_action": {"type": "string"},
           "citations": _CITES},
          ["kind", "key", "title", "rationale", "suggested_action", "citations"]),
    _spec("resolve_finding", "Close one of your own (agent) findings that new records answer, citing the evidence. "
                             "Rule findings are resolved by the rule checks, not with this tool.",
          {"id": {"type": "string"}, "reason": {"type": "string"}, "citations": _CITES}, ["id", "reason", "citations"]),
    _spec("finish", "End the review with a two-sentence summary.", {"summary": {"type": "string"}}, ["summary"]),
]
NAMES = {s["toolSpec"]["name"] for s in SPECS}


class Toolbox:
    """The tools for one review run, scoped to the claim and, for a batch run, to pages up to that batch."""

    def __init__(self, claim_id: str, run_id: str, batch_id: str | None = None):
        self.claim_id, self.run_id, self.batch_id = claim_id, run_id, batch_id
        self.embed_tokens = 0
        self.texts: dict[int, str] = {}
        with db.tx() as c:
            row = c.execute("SELECT last_page FROM batches WHERE id = %s", (batch_id,)).fetchone() if batch_id else None
            self.through = row["last_page"] if row else None
            last = c.execute("SELECT max(n) AS n FROM pages WHERE claim_id = %s", (claim_id,)).fetchone()["n"] or 0
        self.last_page = min(last, self.through) if self.through else last

    def call(self, name: str, args: dict) -> tuple[str, str]:
        """(text for the model, summary for the trace). Raises ToolError for anything the model should fix."""
        if name not in NAMES:
            raise ToolError(f"unknown tool {name!r}; use one of {sorted(NAMES)}")
        try:
            return getattr(self, f"t_{name}")(**(args or {}))
        except TypeError as e:
            raise ToolError(f"bad arguments for {name}: {e}") from None

    def _in_scope(self, page: int | None) -> bool:
        return page is not None and 1 <= page <= self.last_page

    # ---- reads -----------------------------------------------------------------------------------------------------
    def t_get_claim_summary(self) -> tuple[str, str]:
        with db.tx() as c:
            claim = claims.get_claim(c, self.claim_id)
            docs = [d for d in documents.list_documents(c, self.claim_id) if self._in_scope(d.first_page)]
            open_ = findings.current_findings(c, self.claim_id)
        originals = [d for d in docs if not d.duplicate_of]
        dates = sorted(d.date for d in originals if d.date)
        lines = [f"Claim: {claim.title}. Claimant {claim.claimant}. Date of injury {claim.injury_date}. "
                 f"Body parts: {', '.join(claim.body_parts) or 'not recorded'}.",
                 "Batches: " + "; ".join(f"{b.label} (pp. {b.first_page}-{b.last_page}, received {b.received})"
                                         for b in claim.batches if self._in_scope(b.first_page)),
                 f"Pages 1-{self.last_page}. {len(originals)} documents plus {len(docs) - len(originals)} rescanned "
                 f"duplicates; dated {dates[0] if dates else '?'} to {dates[-1] if dates else '?'}.",
                 "By type: " + ", ".join(f"{t} {n}" for t, n in Counter(d.doc_type for d in originals).most_common()),
                 "Authors: " + ", ".join(sorted({d.author for d in originals if d.author})),
                 "Findings: " + (", ".join(f"{s} {n}" for s, n in Counter(f.status for f in open_).items()) or "none")]
        return _cap("\n".join(lines)), f"{len(originals)} documents, {len(open_)} findings"

    def t_list_findings(self, status: str | None = None) -> tuple[str, str]:
        with db.tx() as c:
            rows = findings.current_findings(c, self.claim_id, status=status)
        lines = [f"{f.id} [{f.kind}] [{'needs judgment' if f.title.startswith(CHECK) else 'computed'}] [{f.status}] "
                 f"{f.title} (pp. {', '.join(str(p) for p in sorted({x.page for x in f.citations}))})" for f in rows]
        return _cap("\n".join(lines) or "no findings"), f"{len(rows)} findings"

    def t_get_timeline(self, provider: str | None = None, doc_type: str | None = None, event_type: str | None = None,
                       include_summarized: bool = False) -> tuple[str, str]:
        with db.tx() as c:
            rows = [e for e in events.timeline(c, self.claim_id, provider, doc_type, event_type, include_summarized)
                    if self._in_scope(e.page)]
        lines = [f"{e.date or 'undated'} p. {e.page} {e.type} [{e.provenance}]{' ' + e.provider if e.provider else ''}"
                 f"{' ' + e.work_status if e.work_status else ''}: {e.summary}" for e in rows]
        return _cap("\n".join(lines) or "no events"), f"{len(rows)} events"

    def t_get_documents(self) -> tuple[str, str]:
        with db.tx() as c:
            docs = [d for d in documents.list_documents(c, self.claim_id) if self._in_scope(d.first_page)]
        lines = [f"{d.id} {d.doc_type} {d.date or 'undated'} {d.author or ''} pp. {d.first_page}-{d.last_page}"
                 f"{f' (rescan of {d.duplicate_of})' if d.duplicate_of else ''}" for d in docs]
        return _cap("\n".join(lines)), f"{len(docs)} documents"

    def t_read_page(self, n: int) -> tuple[str, str]:
        if not isinstance(n, int) or not self._in_scope(n):
            raise ToolError(f"page {n} is not in this file; pages run 1 to {self.last_page}")
        with db.tx() as c:
            p = pages.get_page(c, self.claim_id, n)
            doc = c.execute("SELECT doc_type, doc_date, author FROM documents WHERE id = %s",
                            (p.document_id,)).fetchone() if p and p.document_id else None
        if p is None:
            raise ToolError(f"page {n} is not stored")
        self.texts[n] = p.text
        head = f"Page {n}" + (f" ({doc['doc_type']}, {doc['doc_date'] or 'undated'}, {doc['author'] or 'unknown author'})"
                              if doc else "") + (" [scanned; text from OCR]" if p.scanned else "")
        body = p.text[:PAGE_CHARS] + ("\n[page text cut at 6,000 characters]" if len(p.text) > PAGE_CHARS else "")
        return f"{head}\n{body}", f"p. {n}: {len(p.text)} characters" + (f", {doc['doc_type']}" if doc else "")

    def _search(self, query: str, doc_types: list[str] | None, k: int) -> list[dict]:
        from ..llm.embed import embed_with_usage
        try:
            vecs, tokens = embed_with_usage([query])
            vec = vecs[0]
            self.embed_tokens += tokens
        except Exception as e:  # keyword search still works without the embedding
            log.warning("query embedding failed (%s); keyword search only", type(e).__name__)
            vec = None
        with db.tx() as c:
            hits = chunks.search(c, self.claim_id, vec, query, k=k * 2, doc_types=doc_types)
        return [h for h in hits if self._in_scope(h["page"])][:k]

    def t_search_file(self, query: str, doc_types: list[str] | None = None) -> tuple[str, str]:
        if not query.strip():
            raise ToolError("query is empty")
        hits = self._search(query, doc_types, 8)
        lines = [f"p. {h['page']} ({h['doc_type'] or 'unknown'}): {_short(h['text'], 400)}" for h in hits]
        return _cap("\n".join(lines) or "no matches"), f"{len(hits)} hits: pp. " + ", ".join(str(h["page"]) for h in hits)

    def _events(self, types: set[str]) -> list[dict]:
        from ..db.repo.events import events_for_rules
        with db.tx() as c:
            return [e for e in events_for_rules(c, self.claim_id, self.through) if e["event_type"] in types]

    def t_compare_statements(self, topic: str) -> tuple[str, str]:
        accounts = self._events({"injury"})
        lines = ["Accounts of the injury:"] + [
            f"p. {e['page']} {e['doc_type'] or 'unknown'} {e['service_date'] or 'undated'} [{e['provenance']}]: "
            f"\"{_short(e['quote'], 300)}\"" for e in accounts]
        hits = self._search(topic, None, 5) if topic.strip() else []
        lines += [f"Search for {topic!r}:"] + [f"p. {h['page']} ({h['doc_type'] or 'unknown'}): {_short(h['text'], 300)}"
                                               for h in hits]
        return _cap("\n".join(lines)), f"{len(accounts)} accounts, {len(hits)} search hits"

    def t_get_work_status_history(self) -> tuple[str, str]:
        rows = self._events({"work_status"})
        lines = [f"{e['service_date'] or 'undated'} p. {e['page']} {e['doc_type'] or 'unknown'} [{e['provenance']}] "
                 f"{e['work_status'] or '?'}: \"{_short(e['quote'], 200)}\"" for e in rows]
        return _cap("\n".join(lines) or "no work statuses"), f"{len(rows)} work statuses"

    def t_get_payments(self) -> tuple[str, str]:
        rows = self._events({"payment", "billing"})
        lines = [f"{e['service_date'] or 'undated'} p. {e['page']} {e['event_type']} {e['doc_type'] or 'unknown'}: "
                 f"\"{_short(e['quote'], 250)}\"" for e in rows]
        return _cap("\n".join(lines) or "no payment or billing entries"), f"{len(rows)} entries"

    # ---- writes ----------------------------------------------------------------------------------------------------
    def _cites(self, c, cites: list | None, required: bool) -> list[dict]:
        if not cites:
            if required:
                raise ToolError("a finding needs at least one citation: {page, quote}")
            return []
        if not isinstance(cites, list) or not all(isinstance(x, dict) and isinstance(x.get("page"), int)
                                                  and isinstance(x.get("quote"), str) and x["quote"].strip() for x in cites):
            raise ToolError("citations must be a list of {page: integer, quote: non-empty string}")
        out = _verify(c, self.claim_id, [{"page": x["page"], "quote": x["quote"]} for x in cites], self.texts)
        for x in out:
            if not self._in_scope(x["page"]):
                x.update(verified=False, span_start=None, span_end=None, reason=f"page {x['page']} is not in this file")
        return out

    @staticmethod
    def _text(**fields: str) -> None:
        for name, value in fields.items():
            if not isinstance(value, str) or not value.strip():
                raise ToolError(f"{name} must be a non-empty string")

    @staticmethod
    def _report(cites: list[dict]) -> str:
        bad = [x for x in cites if not x["verified"]]
        if not bad:
            return "all citations verified"
        return (f"{len(bad)} citation(s) did not verify, so the finding is unverified: "
                + "; ".join(f"p. {x['page']}: {x.get('reason', '')}" for x in bad)
                + ". Copy the quote exactly from read_page and call confirm_finding on it to fix it.")

    def _open(self, c, finding_id: str) -> dict:
        f = findings.get_finding(c, finding_id)
        if not f or f["claim_id"] != self.claim_id:
            raise ToolError(f"no finding {finding_id!r} in this claim; call list_findings for ids")
        if f["status"] in REVIEWED:
            raise ToolError(f"finding {finding_id} is already {f['status']} by a reviewer; leave it")
        return f

    def t_confirm_finding(self, id: str, title: str, rationale: str, suggested_action: str,
                          citations: list | None = None) -> tuple[str, str]:
        self._text(title=title, rationale=rationale, suggested_action=suggested_action)
        with db.tx() as c:
            f = self._open(c, id)
            have = {(x["page"], x["quote"]) for x in f["citations"]}
            added = [x for x in self._cites(c, citations, required=False) if (x["page"], x["quote"]) not in have]
            merged = f["citations"] + added  # never drops a citation
            verified = all(x["verified"] for x in merged)
            findings.update_finding(c, id, title=title.removeprefix(CHECK).strip(), rationale=rationale.strip(),
                                    suggested_action=suggested_action.strip(), citations=merged, verified=verified,
                                    status="pending" if verified else "unverified")
            audit.log(c, self.claim_id, "agent", "finding.confirmed", "finding", id,
                      {"run_id": self.run_id, "verified": verified, "added_citations": len(added)})
        return (f"confirmed {id}; {len(added)} citation(s) added; {self._report(merged)}",
                f"{id} confirmed" + ("" if verified else " but unverified"))

    def t_mark_unverified(self, id: str, reason: str) -> tuple[str, str]:
        self._text(reason=reason)
        with db.tx() as c:
            f = self._open(c, id)
            if not f["title"].startswith(CHECK):
                raise ToolError(f"{id} is computed from dates and references, not a 'Check:' finding; it stays. "
                                "Use confirm_finding to improve its rationale instead.")
            findings.update_finding(c, id, title=f["title"], rationale=f"Not confirmed by the review: {reason.strip()} "
                                    f"{f['rationale']}", suggested_action=f["suggested_action"] or "",
                                    citations=f["citations"], verified=f["verified"], status="unverified")
            audit.log(c, self.claim_id, "agent", "finding.unverified", "finding", id, {"run_id": self.run_id})
        return f"{id} sent to needs check", f"{id} unverified: {_short(reason, 120)}"

    def t_create_finding(self, kind: str, key: dict, title: str, rationale: str, suggested_action: str,
                         citations: list) -> tuple[str, str]:
        if kind not in {k.value for k in FindingKind}:
            raise ToolError(f"unknown kind {kind!r}; use one of {[k.value for k in FindingKind]}")
        if not isinstance(key, dict) or not key or len(key) > 6 or not all(
                isinstance(k, str) and (v is None or isinstance(v, (str, int, float, bool))) for k, v in key.items()):
            raise ToolError("key must be an object of 1 to 6 short fields with string, number or null values")
        self._text(title=title, rationale=rationale, suggested_action=suggested_action)
        fp = fingerprint(kind, key)
        with db.tx() as c:
            cites = self._cites(c, citations, required=True)
            decision, prev = against_previous(c, self.claim_id, fp, {x["page"] for x in cites})
            if decision == "reviewed":
                raise ToolError(f"finding {prev['id']} with this kind and key was already {prev['status']} by a reviewer "
                                "on the same evidence; it is not raised again.")
            if decision == "keep":
                raise ToolError(f"finding {prev['id']} with this kind and key already exists ({prev['status']}): "
                                f"{prev['title']!r}. Use confirm_finding on it instead.")
            verified = all(x["verified"] for x in cites)
            fid = findings.insert_finding(c, run_id=self.run_id, claim_id=self.claim_id, batch_id=self.batch_id,
                                          kind=kind, fingerprint=fp, title=title.removeprefix(CHECK).strip(),
                                          rationale=rationale.strip(), suggested_action=suggested_action.strip(),
                                          citations=cites, verified=verified, source="agent")
            if decision == "supersede":  # new evidence: shown to the reviewer as updated (INC-3)
                findings.supersede(c, prev["id"], fid)
            audit.log(c, self.claim_id, "agent", "finding.updated" if decision == "supersede" else "finding.created",
                      "finding", fid, {"run_id": self.run_id, "kind": kind, "fingerprint": fp, "verified": verified,
                                       **({"supersedes": prev["id"]} if decision == "supersede" else {})})
        what = f"updated {prev['id']} with new evidence as {fid}" if decision == "supersede" else f"created {fid}"
        return f"{what}; {self._report(cites)}", f"{kind} {fid}" + ("" if verified else " (unverified)")

    def t_resolve_finding(self, id: str, reason: str, citations: list) -> tuple[str, str]:
        self._text(reason=reason)
        with db.tx() as c:
            f = self._open(c, id)
            if f.get("source", "rules") != "agent":
                raise ToolError(f"{id} is a rule finding; the rule checks resolve it when its evidence changes")
            cites = self._cites(c, citations, required=True)
            if not all(x["verified"] for x in cites):
                raise ToolError("a finding is resolved only on verified evidence. " + self._report(cites))
            findings.update_finding(c, id, title=f["title"], rationale=f"Resolved: {reason.strip()} {f['rationale']}",
                                    suggested_action=f["suggested_action"] or "", citations=f["citations"],
                                    verified=f["verified"], status=f["status"])
            findings.set_status(c, id, "resolved", resolved_batch_id=self.batch_id or latest_batch(c, self.claim_id))
            audit.log(c, self.claim_id, "agent", "finding.resolved", "finding", id,
                      {"run_id": self.run_id, "evidence_pages": sorted({x["page"] for x in cites})})
        return f"{id} resolved", f"{id} resolved: {_short(reason, 120)}"

    def batch_digest(self) -> str:
        """What this batch added and the open findings from earlier runs, for a repeat review's first message."""
        with db.tx() as c:
            b = c.execute("SELECT label, first_page, last_page FROM batches WHERE id = %s", (self.batch_id,)).fetchone()
            docs = c.execute(
                """SELECT doc_type, doc_date, author, first_page, last_page FROM documents
                   WHERE batch_id = %s AND duplicate_of_document_id IS NULL ORDER BY first_page""",
                (self.batch_id,)).fetchall()
            evs = c.execute(
                """SELECT e.event_type, count(*) AS n FROM events e JOIN pages p ON p.id = e.page_id
                   WHERE p.batch_id = %s AND p.duplicate_of IS NULL GROUP BY 1 ORDER BY 2 DESC""",
                (self.batch_id,)).fetchall()
            matched = c.execute(
                """SELECT p.n, r.ref_type, r.ref_date, m.first_page FROM doc_refs r JOIN pages p ON p.id = r.page_id
                   JOIN documents m ON m.id = r.matched_document_id
                   WHERE r.claim_id = %s AND m.batch_id = %s AND p.batch_id <> %s ORDER BY p.n""",
                (self.claim_id, self.batch_id, self.batch_id)).fetchall()
            earlier = c.execute(
                """SELECT f.id, f.kind, f.status, f.title FROM findings f WHERE f.claim_id = %s AND f.run_id <> %s
                     AND f.status IN ('pending', 'unverified', 'accepted')
                     AND NOT EXISTS (SELECT 1 FROM findings n WHERE n.supersedes_id = f.id)
                   ORDER BY f.created_at""", (self.claim_id, self.run_id)).fetchall()
        lines = [f"This review is for the batch \"{b['label']}\" (pp. {b['first_page']}-{b['last_page']}). It added:",
                 "Documents:"] + [f"  {d['doc_type']} {d['doc_date'] or 'undated'} {d['author'] or ''} "
                                  f"pp. {d['first_page']}-{d['last_page']}" for d in docs]
        lines.append("Events: " + (", ".join(f"{e['event_type']} {e['n']}" for e in evs) or "none"))
        lines += ["Earlier references now matched by this batch:"] + [
            f"  p. {r['n']} {r['ref_type']} {r['ref_date'] or 'undated'} -> now in the file at p. {r['first_page']}"
            for r in matched] + (["  none"] if not matched else [])
        lines += ["Open findings from earlier runs:"] + [f"  {f['id']} [{f['kind']}] [{f['status']}] {f['title']}"
                                                         for f in earlier] + (["  none"] if not earlier else [])
        return _cap("\n".join(lines))

    def t_finish(self, summary: str) -> tuple[str, str]:
        return "review finished", _short(summary or "finished")
