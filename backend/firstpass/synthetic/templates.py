"""Page frame and one template per document type for the synthetic PDF renderer (DATA-2, DATA-4).

Templates only draw what the case facts say: quotes on their declared page, the document's `fields`,
event fields (diagnosis, treatment, restrictions, work status) on the event's page, and names, dates and
facilities from the facts. Everything else is form labels, headers and boilerplate that states no
clinical fact. Every string drawn is logged on the Page, so the renderer can check that each quote landed
on its page and nowhere else.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from reportlab.lib.colors import Color, black
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from ..models import DocType, EventType, Provenance, WorkStatus
from .casefacts import CaseFacts, Document, Event, Reference

PAGE_W, PAGE_H = letter
LEFT, RIGHT = 54.0, PAGE_W - 54.0
WIDTH = RIGHT - LEFT
BOTTOM = 70.0  # content must stay above this; the footer sits below it
FONT, BOLD, HAND = "Helvetica", "Helvetica-Bold", "Caveat"
GREY = Color(0.35, 0.35, 0.35)
FOOTER = "SYNTHETIC — NOT REAL PATIENT DATA"

_FONT_DIR = Path(__file__).with_name("fonts")
if HAND not in pdfmetrics.getRegisteredFontNames():
    pdfmetrics.registerFont(TTFont(HAND, str(_FONT_DIR / "Caveat-Regular.ttf")))


class LayoutError(Exception):
    """A page ran out of room or a quote was not placed. The renderer stops instead of moving text."""


def mdy(d: date | str) -> str:
    return d.strftime("%m/%d/%Y") if isinstance(d, date) else str(d)


@dataclass
class Ctx:
    """Names and places from the case facts, shared by every template."""
    cf: CaseFacts

    @property
    def case(self) -> dict:
        return self.cf.case

    @property
    def claimant(self) -> dict:
        return self.case["claimant"]

    @property
    def employer(self) -> dict:
        return self.case["employer"]

    def provider(self, pid: str | None):
        return next((p for p in self.cf.providers if p.id == pid), None)

    def city_of_address(self, address: str) -> str:
        parts = [p.strip() for p in address.split(",")]
        return f"{parts[-2]}, {parts[-1].split()[0]}" if len(parts) >= 3 else address

    def author_place(self, author: str) -> tuple[str, str]:
        """(facility, city) for the page header."""
        if p := self.provider(author):
            return p.facility, p.city
        if author in ("claimant", "employer"):
            return self.employer["name"], self.city_of_address(self.employer["address"])
        admin = self.case["claims_administrator"]
        city = next((p.city for p in self.cf.providers if p.facility == admin), "")
        return admin, city

    def signer(self, author: str) -> tuple[str, str]:
        """(name, role) of whoever signs a document by this author."""
        if p := self.provider(author):
            return p.name, p.specialty
        if author == "claimant":
            return self.claimant["name"], "Employee"
        if author == "employer":
            return self.employer.get("supervisor", ""), "Supervisor"
        return "", "Claims examiner"


@dataclass
class Page:
    """One page: shared frame (header, title, footer) plus a top-down cursor for content blocks."""
    c: Canvas
    ctx: Ctx
    doc: Document
    number: int
    title: str
    fax_header: str | None = None
    log: list[str] = field(default_factory=list)
    y: float = 0.0

    def __post_init__(self) -> None:
        self._frame()

    # ---------- low-level drawing ----------
    def text(self, x: float, y: float, s: str, font: str = FONT, size: float = 10, color=black, right: bool = False) -> None:
        self.c.setFillColor(color)
        self.c.setFont(font, size)
        (self.c.drawRightString if right else self.c.drawString)(x, y, s)
        self.c.setFillColor(black)
        self.log.append(s)

    def need(self, h: float) -> None:
        if self.y - h < BOTTOM:
            raise LayoutError(f"{self.doc.id} page {self.number}: content does not fit ({self.y - h:.0f} < {BOTTOM})")

    def _frame(self) -> None:
        c, ctx = self.c, self.ctx
        top = PAGE_H - 40
        if self.fax_header:
            self.text(LEFT - 18, PAGE_H - 22, self.fax_header, font="Courier", size=8.5)
            top -= 8
        facility, city = ctx.author_place(self.doc.author)
        self.text(LEFT, top, facility, BOLD, 12)
        self.text(LEFT, top - 13, city, FONT, 9, GREY)
        cl = ctx.claimant
        self.text(RIGHT, top, f"Patient: {cl['name']}", FONT, 8.5, right=True)
        self.text(RIGHT, top - 11, f"DOB: {mdy(cl['dob'])}", FONT, 8.5, right=True)
        self.text(RIGHT, top - 22, f"Claim no.: {ctx.case['claim_number']}", FONT, 8.5, right=True)
        c.setLineWidth(0.8)
        c.line(LEFT, top - 30, RIGHT, top - 30)
        self.y = top - 50
        for line in simpleSplit(self.title, BOLD, 13, WIDTH):
            self.text(LEFT, self.y, line, BOLD, 13)
            self.y -= 16
        self.y -= 6
        # Footer
        c.setLineWidth(0.4)
        c.line(LEFT, 52, RIGHT, 52)
        self.text(LEFT, 40, FOOTER, FONT, 8, GREY)
        self.text(RIGHT, 40, f"Page {self.number} of {self.doc.pages}", FONT, 8, GREY, right=True)

    # ---------- blocks ----------
    def heading(self, s: str, size: float = 11) -> None:
        self.need(size + 10)
        self.y -= 4
        self.text(LEFT, self.y, s, BOLD, size)
        self.y -= size + 6

    def para(self, s: str, size: float = 10, indent: float = 0, font: str = FONT, gap: float = 6) -> None:
        lines = simpleSplit(s, font, size, WIDTH - indent)
        lead = size * 1.35
        self.need(lead * len(lines))
        for line in lines:
            self.text(LEFT + indent, self.y, line, font, size)
            self.y -= lead
        self.y -= gap

    def labeled(self, label: str, value: str, size: float = 10) -> None:
        """'Label: value' with the label in bold and the value wrapped under the label's indent."""
        lw = pdfmetrics.stringWidth(label + " ", BOLD, size)
        lines = simpleSplit(value, FONT, size, WIDTH - lw)
        lead = size * 1.35
        self.need(lead * max(1, len(lines)))
        self.text(LEFT, self.y, label, BOLD, size)
        for i, line in enumerate(lines or [""]):
            self.text(LEFT + lw, self.y, line, FONT, size)
            if i < len(lines) - 1:
                self.y -= lead
        self.y -= lead + 3

    def fields(self, pairs: list[tuple[str, str]], cols: int = 2) -> None:
        """Boxed form fields: small grey label over the value."""
        h, w = 26.0, WIDTH / cols
        rows = [pairs[i:i + cols] for i in range(0, len(pairs), cols)]
        self.need(h * len(rows) + 6)
        self.c.setLineWidth(0.5)
        for row in rows:
            for k, (label, value) in enumerate(row):
                x = LEFT + k * w
                self.c.rect(x, self.y - h + 8, w, h)
                self.text(x + 4, self.y, label, FONT, 7, GREY)
                for line in simpleSplit(str(value), FONT, 9.5, w - 8)[:1]:
                    self.text(x + 4, self.y - 12, line, FONT, 9.5)
            self.y -= h
        self.y -= 10

    def box(self, label: str, body: list[str], min_lines: int = 2, size: float = 10) -> None:
        lines = [ln for s in body for ln in (simpleSplit(s, FONT, size, WIDTH - 12) or [""])]
        lead = size * 1.35
        h = 18 + lead * max(min_lines, len(lines)) + 4
        self.need(h)
        self.c.setLineWidth(0.5)
        self.c.rect(LEFT, self.y - h + 10, WIDTH, h)
        self.text(LEFT + 5, self.y, label, BOLD, 8)
        yy = self.y - 15
        for line in lines:
            self.text(LEFT + 6, yy, line, FONT, size)
            yy -= lead
        self.y -= h + 8

    def checks(self, label: str, items: list[tuple[str, bool]]) -> None:
        self.need(20)
        self.text(LEFT, self.y, label, BOLD, 9)
        x = LEFT + pdfmetrics.stringWidth(label, BOLD, 9) + 12
        self.c.setLineWidth(0.6)
        for text, on in items:
            self.c.rect(x, self.y - 2, 9, 9)
            if on:
                self.c.line(x + 1.5, self.y - 0.5, x + 7.5, self.y + 5.5)
                self.c.line(x + 1.5, self.y + 5.5, x + 7.5, self.y - 0.5)
            self.text(x + 13, self.y, text, FONT, 9)
            x += 13 + pdfmetrics.stringWidth(text, FONT, 9) + 18
        self.y -= 20

    def table(self, headers: list[str], rows: list[list[str]], widths: list[float], size: float = 9.5) -> None:
        widths = [w * WIDTH / sum(widths) for w in widths]
        lead = size * 1.3

        def row_height(cells: list[str]) -> float:
            return max(len(simpleSplit(t, FONT, size, w - 8) or [""]) for t, w in zip(cells, widths, strict=True)) * lead + 6

        self.need(18 + sum(row_height(r) for r in rows))
        self.c.setLineWidth(0.5)
        x = LEFT
        self.c.rect(LEFT, self.y - 6, WIDTH, 18)
        for hdr, w in zip(headers, widths, strict=True):
            self.text(x + 4, self.y, hdr, BOLD, 8.5)
            x += w
        self.y -= 18
        for r in rows:
            h = row_height(r)
            self.c.rect(LEFT, self.y - h + 12, WIDTH, h)
            x = LEFT
            for t, w in zip(r, widths, strict=True):
                yy = self.y
                for line in simpleSplit(t, FONT, size, w - 8) or [""]:
                    self.text(x + 4, yy, line, FONT, size)
                    yy -= lead
                x += w
            self.y -= h
        self.y -= 10

    def signature(self, name: str, role: str, when: date | str, hand: bool = False) -> None:
        self.need(52)
        self.y -= 14
        self.c.setLineWidth(0.6)
        self.c.line(LEFT, self.y, LEFT + 220, self.y)
        self.c.line(LEFT + 280, self.y, LEFT + 400, self.y)
        if name:
            self.text(LEFT + 4, self.y + 4, name, HAND if hand else FONT, 18 if hand else 10)
        self.text(LEFT + 284, self.y + 4, mdy(when), HAND if hand else FONT, 16 if hand else 10)
        self.text(LEFT, self.y - 11, f"Signature{f' ({role})' if role else ''}", FONT, 7.5, GREY)
        self.text(LEFT + 280, self.y - 11, "Date", FONT, 7.5, GREY)
        self.y -= 30

    def hand_lines(self, label: str, entries: list[str], lines: int = 6, size: float = 17) -> None:
        """Printed label and ruled lines with handwritten entries (handwritten pages)."""
        lead = 24.0
        wrapped = [ln for s in entries for ln in simpleSplit(s, HAND, size, WIDTH - 16)]
        n = max(lines, len(wrapped))
        self.need(16 + lead * n)
        self.text(LEFT, self.y, label, BOLD, 9)
        self.y -= 6
        self.c.setLineWidth(0.4)
        for i in range(n):
            base = self.y - lead * (i + 1)
            self.c.line(LEFT, base, RIGHT, base)
            if i < len(wrapped):
                self.text(LEFT + 8, base + 4, wrapped[i], HAND, size)
        self.y -= lead * n + 14

    def hand_field(self, label: str, value: str, x: float, w: float, size: float = 17) -> None:
        self.text(x, self.y, label, BOLD, 9)
        lw = pdfmetrics.stringWidth(label, BOLD, 9) + 6
        self.c.setLineWidth(0.4)
        self.c.line(x + lw, self.y - 2, x + w - 10, self.y - 2)
        self.text(x + lw + 4, self.y + 1, value, HAND, size)

    def stamp(self, s: str) -> None:
        """Rubber-stamp box in the bottom margin, slightly rotated, so it never covers page text."""
        c = self.c
        c.saveState()
        c.translate(PAGE_W / 2 + 70, 60)
        c.rotate(3)
        w = pdfmetrics.stringWidth(s, BOLD, 10) + 16
        c.setLineWidth(1.6)
        c.rect(-w / 2, -8, w, 24)
        c.setFont(BOLD, 10)
        c.drawCentredString(0, 0, s)
        c.restoreState()
        self.log.append(s)


# ---------------------------------------------------------------------------------------------
# Quote helpers


@dataclass
class PageQuotes:
    events: list[Event]
    refs: list[Reference]
    phrases: list[str]


def on_page(doc: Document, n: int) -> PageQuotes:
    return PageQuotes([e for e in doc.events if e.page == n], [r for r in doc.references if r.page == n],
                      [p.text for p in doc.phrases if p.page == n])


CLINICAL = {EventType.visit, EventType.therapy, EventType.evaluation, EventType.imaging, EventType.procedure}


def clinical(q: PageQuotes) -> list[Event]:
    return [e for e in q.events if e.type in CLINICAL and e.provenance != Provenance.summarized]


def of_type(q: PageQuotes, t: EventType) -> list[Event]:
    return [e for e in q.events if e.type == t]


def common_fields(ctx: Ctx, doc: Document) -> list[tuple[str, str]]:
    cl = ctx.claimant
    return [("Employee", cl["name"]), ("Date of birth", mdy(cl["dob"])), ("Claim number", ctx.case["claim_number"]),
            ("Date of injury", mdy(ctx.case["date_of_injury"])), ("Employer", ctx.employer["name"]),
            ("Claims administrator", ctx.case["claims_administrator"])]


def label_of(key: str) -> str:
    return key.replace("_", " ").capitalize()


def sign_last(p: Page, ctx: Ctx, doc: Document, hand: bool = False) -> None:
    if p.number == doc.pages:
        name, role = ctx.signer(doc.author)
        p.signature(name, role, doc.date, hand=hand)


# ---------------------------------------------------------------------------------------------
# Templates: one function per document type, called once per page.

Template = Callable[[Page, Ctx, Document], None]


def dwc1(p: Page, ctx: Ctx, doc: Document) -> None:
    cl, f = ctx.claimant, doc.fields
    p.para("Employee: complete this form and give it to your employer. Keep a copy for your records.", 8.5)
    p.fields([("1. Name", cl["name"]), ("2. Date of birth", mdy(cl["dob"])), ("3. Occupation", cl["occupation"]),
              ("4. Date of hire", mdy(cl["hire_date"])), ("5. Employer", ctx.employer["name"]),
              ("6. Employer address", ctx.employer["address"])])
    p.fields([(f"{7 + i}. {label_of(k)}", str(v)) for i, (k, v) in enumerate(f.items())])
    q = on_page(doc, p.number)
    p.box("11. Describe the injury and what happened", [e.quote for e in q.events] + q.phrases, min_lines=4)
    sign_last(p, ctx, doc)


def employer_report(p: Page, ctx: Ctx, doc: Document) -> None:
    cl = ctx.claimant
    p.fields([("Employer", ctx.employer["name"]), ("Address", ctx.employer["address"]), ("Employee", cl["name"]),
              ("Occupation", cl["occupation"]), ("Date of hire", mdy(cl["hire_date"])),
              ("Date of injury", mdy(ctx.case["date_of_injury"])), ("Insurer", ctx.case["insurer"]),
              ("Claims administrator", ctx.case["claims_administrator"])])
    if doc.fields:
        p.fields([(label_of(k), str(v)) for k, v in doc.fields.items()])
    q = on_page(doc, p.number)
    p.box("How did the injury or illness occur?", [e.quote for e in q.events] + q.phrases, min_lines=4)
    sign_last(p, ctx, doc)


def doctor_first_report(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    if p.number == 1:
        p.fields(common_fields(ctx, doc) + [("Occupation", ctx.claimant["occupation"]), ("Date of examination", mdy(doc.date))])
    if inj := of_type(q, EventType.injury):
        p.box("History: patient's description of the injury", [e.quote for e in inj])
    if q.refs:
        p.box("Diagnostic studies", [r.quote for r in q.refs])
    for e in clinical(q):
        p.box("Diagnosis", [e.quote])
        if e.treatment:
            p.box("Treatment rendered", [e.treatment], min_lines=1)
    if ws := of_type(q, EventType.work_status):
        p.box("Work status", [e.quote for e in ws])
    for ph in q.phrases:
        p.para(ph)
    if p.number == doc.pages:
        p.para("I declare under penalty of perjury that this report is true and correct to the best of my knowledge.", 8.5)
    sign_last(p, ctx, doc)


WS_BOXES = [(WorkStatus.full_duty, "Full duty"), (WorkStatus.modified_duty, "Modified duty"),
            (WorkStatus.ttd, "Temporarily totally disabled"), (WorkStatus.ps, "Permanent and stationary")]


def pr2(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    if p.number == 1:
        p.fields(common_fields(ctx, doc) + [("Date of examination", mdy(doc.date)), ("Body part", ", ".join(ctx.case["body_parts"]))])
        changed = any(e.treatment for e in doc.events)
        p.checks("Reason for report:", [("Periodic report", True), ("Change in treatment plan", changed), ("Release from care", False)])
    clin = clinical(q)
    subjective = [e.quote for e in clin] + (q.phrases if p.number == 1 else [])
    if subjective:
        p.heading("Subjective")
        for s in subjective:
            p.para(s)
    if clin:
        p.heading("Objective")
        p.para(f"Examination of the {ctx.case['body_parts'][0]} performed at this visit.")
    if q.refs:
        p.heading("Diagnostic studies reviewed")
        for r in q.refs:
            p.para(r.quote)
    if dx := [e.diagnosis for e in clin if e.diagnosis]:
        p.heading("Diagnosis")
        for d in dx:
            p.para(d)
    if p.number == doc.pages:
        plan = [e.treatment for e in doc.events if e.type in CLINICAL and e.treatment] + (q.phrases if p.number > 1 else [])
        if plan:
            p.heading("Treatment plan")
            for s in plan:
                p.para(s)
    if ws := of_type(q, EventType.work_status):
        p.heading("Work status")
        p.checks("", [(label, any(e.work_status == s for e in ws)) for s, label in WS_BOXES])
        for e in ws:
            p.para(e.quote)
            if e.restrictions:
                p.labeled("Restrictions:", e.restrictions)
    if p.number == doc.pages:
        p.para("I declare under penalty of perjury that this report is true and correct to the best of my knowledge.", 8.5)
    sign_last(p, ctx, doc)


def rfa(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    prov = ctx.provider(doc.author)
    p.para("Request for authorization of medical treatment. Attach the report that supports this request.", 8.5)
    p.fields(common_fields(ctx, doc))
    if prov:
        p.fields([("Requesting physician", prov.name), ("Specialty", prov.specialty), ("Facility", prov.facility), ("City", prov.city)])
    rows = []
    for e in of_type(q, EventType.treatment_request):
        cpt = re.search(r"CPT (\w+)", e.quote)
        rows.append([e.quote, cpt.group(1) if cpt else "", ""])
        # Other items of the request that the quote does not already name, e.g. "physical therapy 12 visits".
        for piece in (e.treatment or "").split(";"):
            piece = piece.strip()
            if piece and piece.lower() not in e.quote.lower():
                visits = re.search(r"(\d+ visits)", piece)
                rows.append([piece[:1].upper() + piece[1:], "", visits.group(1) if visits else ""])
    p.heading("Requested treatment")
    p.table(["Treatment / service requested", "CPT code", "Frequency / quantity"], rows, [6, 1.4, 2])
    sign_last(p, ctx, doc)


def ur_decision(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    if p.number == 1:
        p.para(mdy(doc.date))
        to = next((ctx.provider(r.ref_provider) for r in doc.references if r.ref_provider), None)
        if to:
            p.para(f"{to.name}, {to.facility}, {to.city}")
        p.fields([("Employee", ctx.claimant["name"]), ("Claim number", ctx.case["claim_number"]),
                  ("Date of injury", mdy(ctx.case["date_of_injury"])), ("Employer", ctx.employer["name"])])
    for r in q.refs:
        p.para(f"Utilization review has been completed for the {r.quote}.")
    if dec := of_type(q, EventType.ur_decision):
        p.box("Decision", [e.quote for e in dec])
    if p.number == doc.pages:
        p.para("If you disagree with this decision, you may request independent medical review within the time "
               "stated in the enclosed application. This letter is not a decision on any other request.", 8.5)
    sign_last(p, ctx, doc)


def pt_note(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    if doc.render == "handwritten":
        p.para("Daily treatment note. Therapist completes at each visit.", 8.5)
        p.hand_field("Date:", mdy(doc.date), LEFT, WIDTH / 2)
        p.hand_field("Patient:", ctx.claimant["name"], LEFT + WIDTH / 2, WIDTH / 2)
        p.y -= 34
        p.hand_lines("Subjective / objective / treatment notes", [e.quote for e in q.events] + q.phrases, lines=8)
        p.hand_lines("Plan", [], lines=2)
        sign_last(p, ctx, doc, hand=True)
        return
    if p.number == 1:
        p.fields(common_fields(ctx, doc) + [("Date of evaluation", mdy(doc.date)), ("Body part", ", ".join(ctx.case["body_parts"]))])
    if clin := clinical(q):
        p.heading("Assessment")
        for e in clin:
            p.para(e.quote)
    for ph in q.phrases:
        p.para(ph)
    if p.number == doc.pages:
        p.heading("Therapist attestation")
        p.para("I performed this evaluation and the information above is accurate to the best of my knowledge.", 9)
    sign_last(p, ctx, doc)


def imaging_report(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    if p.number == 1:
        p.fields([("Patient", ctx.claimant["name"]), ("Date of birth", mdy(ctx.claimant["dob"])),
                  ("Examination", doc.title), ("Date of examination", mdy(doc.date))])
        p.heading("Technique")
        p.para("Multiplanar, multisequence MR images were obtained without intravenous contrast.")
    for e in of_type(q, EventType.imaging):
        if e.diagnosis:
            p.heading("Findings")
            p.para(e.diagnosis + ".")
        p.heading("Impression")
        p.para(e.quote)
    sign_last(p, ctx, doc)


def office_visit(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    if p.number == 1:
        p.fields([("Patient", ctx.claimant["name"]), ("Date of birth", mdy(ctx.claimant["dob"])),
                  ("Date of visit", mdy(doc.date)), ("Visit type", doc.title)])
    clin = clinical(q)
    if clin or q.phrases:
        p.labeled("S:", " ".join([e.quote for e in clin] + q.phrases))
        p.labeled("O:", "Examination performed at this visit.")
        if dx := [e.diagnosis for e in clin if e.diagnosis]:
            p.labeled("A:", "; ".join(dx))
        if tx := [e.treatment for e in clin if e.treatment]:
            p.labeled("P:", "; ".join(tx))
    sign_last(p, ctx, doc)


def bill(p: Page, ctx: Ctx, doc: Document) -> None:
    f = doc.fields
    prov = ctx.provider(doc.author)
    p.fields([("1a. Insured's ID number", ctx.case["claim_number"]), ("2. Patient's name", ctx.claimant["name"]),
              ("3. Patient's birth date", mdy(ctx.claimant["dob"])), ("4. Insured's name", ctx.employer["name"]),
              ("10a. Condition related to employment?", "Yes"), ("14. Date of current injury", mdy(ctx.case["date_of_injury"]))])
    p.heading("24. Services")
    rows = [[str(ln.get("date_of_service", "")), str(ln.get("cpt", "")), str(ln.get("charge", ""))] for ln in f.get("lines", [])]
    p.table(["A. Date of service", "D. CPT / HCPCS", "F. Charges ($)"], rows, [2, 2, 2])
    p.fields([("28. Total charge ($)", str(f.get("total", ""))), ("31. Date", mdy(doc.date)),
              ("33. Billing provider", prov.facility if prov else ""), ("City", prov.city if prov else "")])
    sign_last(p, ctx, doc)


def eor(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    p.fields([("Employee", ctx.claimant["name"]), ("Claim number", ctx.case["claim_number"]),
              ("Insurer", ctx.case["insurer"]), ("Date of review", mdy(doc.date))])
    for r in q.refs:
        p.para(r.quote + ".")
    if doc.fields:
        p.table([label_of(k) + " ($)" for k in doc.fields], [[str(v) for v in doc.fields.values()]], [1] * len(doc.fields))
    for ph in q.phrases:
        p.para(ph)
    sign_last(p, ctx, doc)


def payment_log(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    p.fields([("Employee", ctx.claimant["name"]), ("Claim number", ctx.case["claim_number"]),
              ("Employer", ctx.employer["name"]), ("Insurer", ctx.case["insurer"])]
             + [(label_of(k).replace("Td", "TD"), str(v)) for k, v in doc.fields.items()]
             + [("Printed", mdy(doc.date))])
    if pays := of_type(q, EventType.payment):
        p.heading("Temporary disability payment history")
        p.table(["Entry"], [[e.quote] for e in pays], [1])
    for ph in q.phrases:
        p.para(ph)


def custodian_declaration(p: Page, ctx: Ctx, doc: Document) -> None:
    q = on_page(doc, p.number)
    facility, city = ctx.author_place(doc.author)
    p.fields([("Patient", ctx.claimant["name"]), ("Date of birth", mdy(ctx.claimant["dob"])),
              ("Claim number", ctx.case["claim_number"]), ("ADJ number", ctx.case["adj_number"])])
    p.para(f"I am the duly authorized custodian of records of {facility}, {city}, and have authority to certify the records produced.")
    p.para("The records produced are true copies of the records requested. They were prepared by personnel of this "
           "office in the ordinary course of business at or near the time of the acts, conditions or events recorded.")
    for ph in q.phrases:
        p.para(ph)
    p.para("I declare under penalty of perjury under the laws of the State of California that the foregoing is true and correct.")
    p.para(f"Executed on {mdy(doc.date)} at {city}.")
    p.signature("", "Custodian of records", doc.date)


# QME sections, in order. Each quote goes to one section by what it is.
QME_SECTIONS = {1: "Identification", 2: "History of injury", 3: "Review of records", 4: "Examination",
                5: "Diagnosis", 6: "Disability status", 7: "Apportionment", 8: "Future medical care"}


def _qme_section(text: str, ev: Event | None) -> int:
    low = text.lower()
    if ev and ev.provenance == Provenance.summarized or low.startswith("records reviewed"):
        return 3
    if ev and ev.type == EventType.work_status or low.startswith("whole person impairment"):
        return 6
    if low.startswith("diagnosis"):
        return 5
    if low.startswith("apportionment"):
        return 7
    if low.startswith("future medical"):
        return 8
    if ev and ev.type == EventType.evaluation and "date of examination" in low:
        return 1
    return 2


def _qme_items(doc: Document) -> dict[int, list[tuple[int, str, Event | None]]]:
    items: dict[int, list[tuple[int, str, Event | None]]] = {}
    for e in doc.events:
        items.setdefault(e.page, []).append((_qme_section(e.quote, e), e.quote, e))
    for ph in doc.phrases:
        items.setdefault(ph.page, []).append((_qme_section(ph.text, None), ph.text, None))
    for lst in items.values():
        lst.sort(key=lambda t: t[0])  # stable: keeps the listed order inside a section
    return items


def qme_report(p: Page, ctx: Ctx, doc: Document) -> None:
    items = _qme_items(doc)
    prev = max((s for n, lst in items.items() if n < p.number for s, _, _ in lst), default=0)
    last_review_page = max((n for n, lst in items.items() for s, _, _ in lst if s == 3), default=0)
    if p.number == 1:
        p.fields(common_fields(ctx, doc) + [("ADJ number", ctx.case["adj_number"]), ("Insurer", ctx.case["insurer"])])
    current, first = prev, True
    for sec, text, ev in items.get(p.number, []):
        if sec != current:
            p.heading(f"{sec}. {QME_SECTIONS[sec]}")
        elif first:
            p.heading(f"{sec}. {QME_SECTIONS[sec]} (continued)")
        current, first = sec, False
        if sec == 3 and ev is not None:
            p.para("• " + text, indent=10, gap=3)
        else:
            p.para(text)
        if ev is not None and ev.restrictions:
            p.labeled("Permanent work restrictions:", ev.restrictions)
    if p.number == last_review_page:
        p.heading(f"4. {QME_SECTIONS[4]}")
        p.para(f"I examined the applicant on {mdy(doc.date)}. The examination of the {ctx.case['body_parts'][0]} was performed.")
    if p.number == doc.pages:
        p.para("I declare under penalty of perjury that the information in this report is true and correct to the best "
               "of my knowledge.", 8.5)
    sign_last(p, ctx, doc)


def generic(p: Page, ctx: Ctx, doc: Document) -> None:
    """Fallback for types without their own template (pr4, letter, other)."""
    q = on_page(doc, p.number)
    if p.number == 1:
        p.fields(common_fields(ctx, doc) + [("Date", mdy(doc.date))])
    for s in [e.quote for e in q.events] + [r.quote for r in q.refs] + q.phrases:
        p.para(s)
    sign_last(p, ctx, doc)


TEMPLATES: dict[DocType, Template] = {
    DocType.dwc1: dwc1,
    DocType.employer_report: employer_report,
    DocType.doctor_first_report: doctor_first_report,
    DocType.pr2: pr2,
    DocType.rfa: rfa,
    DocType.ur_decision: ur_decision,
    DocType.pt_note: pt_note,
    DocType.imaging_report: imaging_report,
    DocType.office_visit: office_visit,
    DocType.qme_report: qme_report,
    DocType.bill: bill,
    DocType.eor: eor,
    DocType.payment_log: payment_log,
    DocType.custodian_declaration: custodian_declaration,
}
