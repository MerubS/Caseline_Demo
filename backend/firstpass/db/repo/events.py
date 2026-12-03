from psycopg import Connection

from ...schemas import TimelineEvent
from . import new_id, page_id

# Keys of an event row passed to insert_events. `page` is the claim-level page number.
EVENT_KEYS = ("id", "page", "document_id", "service_date", "provider", "event_type", "body_part", "dx", "treatment",
              "work_status", "restrictions", "summary", "provenance", "original_event_id", "quote", "span_start",
              "span_end", "verified", "verify_reason", "summarized_date")
REQUIRED = ("page", "event_type", "summary", "quote")


def insert_events(conn: Connection, claim_id: str, rows: list[dict]) -> list[str]:
    """Bulk insert. Originals go in before the summaries that point at them. Returns ids in input order."""
    prepared = []
    for r in rows:
        if missing := [k for k in REQUIRED if r.get(k) in (None, "")]:
            raise ValueError(f"event is missing {missing}")
        if unknown := set(r) - set(EVENT_KEYS):
            raise ValueError(f"unknown event keys {sorted(unknown)}")
        prepared.append({**{k: None for k in EVENT_KEYS}, "provenance": "direct", "verified": False, **r,
                         "id": r.get("id") or new_id("evt")})
    ordered = sorted(prepared, key=lambda r: r["original_event_id"] is not None)
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO events (id, claim_id, page_id, document_id, service_date, provider, event_type, body_part, dx,
                                   treatment, work_status, restrictions, summary, provenance, original_event_id, quote,
                                   span_start, span_end, verified, verify_reason, summarized_date)
               VALUES (%(id)s, %(claim_id)s, %(page_id)s, %(document_id)s, %(service_date)s, %(provider)s, %(event_type)s,
                       %(body_part)s, %(dx)s, %(treatment)s, %(work_status)s, %(restrictions)s, %(summary)s, %(provenance)s,
                       %(original_event_id)s, %(quote)s, %(span_start)s, %(span_end)s, %(verified)s,
                       %(verify_reason)s, %(summarized_date)s)""",
            [{**r, "claim_id": claim_id, "page_id": page_id(claim_id, r["page"])} for r in ordered])
    return [r["id"] for r in prepared]


_SELECT = """SELECT e.id, e.service_date, e.event_type, e.provider, e.work_status, e.summary, e.provenance,
                    p.n AS page, e.quote, e.original_event_id
             FROM events e JOIN pages p ON p.id = e.page_id
             LEFT JOIN documents d ON d.id = coalesce(e.document_id, p.document_id)"""


def _to_event(r: dict) -> TimelineEvent:
    return TimelineEvent(id=r["id"], date=r["service_date"], type=r["event_type"], provider=r["provider"],
                         work_status=r["work_status"], summary=r["summary"], provenance=r["provenance"], page=r["page"],
                         quote=r["quote"], original_event_id=r["original_event_id"])


def timeline(conn: Connection, claim_id: str, provider: str | None = None, doc_type: str | None = None,
             event_type: str | None = None, include_summarized: bool = False) -> list[TimelineEvent]:
    """Direct and patient-reported events by date of service, skipping duplicate pages (EXT-5, ING-6).

    With include_summarized, each summarizing event (e.g. from a QME's record review) follows its original.
    """
    rows = conn.execute(
        _SELECT + """ WHERE e.claim_id = %(c)s AND e.provenance IN ('direct', 'reported') AND p.duplicate_of IS NULL
                      AND (%(prov)s::text IS NULL OR e.provider = %(prov)s)
                      AND (%(dt)s::text IS NULL OR d.doc_type = %(dt)s)
                      AND (%(et)s::text IS NULL OR e.event_type = %(et)s)
                      ORDER BY e.service_date NULLS LAST, p.n, e.id""",
        {"c": claim_id, "prov": provider, "dt": doc_type, "et": event_type}).fetchall()
    events = [_to_event(r) for r in rows]
    if not include_summarized:
        return events
    summaries: dict[str, list[TimelineEvent]] = {}
    for r in conn.execute(_SELECT + """ WHERE e.claim_id = %s AND e.provenance = 'summarized' AND p.duplicate_of IS NULL
                                        AND e.original_event_id IS NOT NULL ORDER BY p.n, e.id""", (claim_id,)).fetchall():
        summaries.setdefault(r["original_event_id"], []).append(_to_event(r))
    return [x for e in events for x in [e, *summaries.get(e.id, [])]]


def events_by_ids(conn: Connection, ids: list[str]) -> list[TimelineEvent]:
    rows = conn.execute(_SELECT + " WHERE e.id = ANY(%s) ORDER BY e.service_date NULLS LAST, p.n, e.id", (ids,)).fetchall()
    return [_to_event(r) for r in rows]


def events_for_rules(conn: Connection, claim_id: str, through_page: int | None = None) -> list[dict]:
    """Event rows for the rule checks: no duplicate pages, optionally only pages up to `through_page` (as of a batch).
    Includes quotes; never log them."""
    return conn.execute(
        """SELECT e.id, p.n AS page, coalesce(e.document_id, p.document_id) AS document_id, d.doc_type, e.service_date,
                  e.event_type, e.provenance, e.provider, e.body_part, e.treatment, e.work_status, e.summary, e.quote
           FROM events e JOIN pages p ON p.id = e.page_id
           LEFT JOIN documents d ON d.id = coalesce(e.document_id, p.document_id)
           WHERE e.claim_id = %(c)s AND p.duplicate_of IS NULL AND (%(t)s::int IS NULL OR p.n <= %(t)s)
           ORDER BY e.service_date NULLS LAST, p.n, e.id""", {"c": claim_id, "t": through_page}).fetchall()
