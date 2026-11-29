"""The rendered PDFs follow the case facts exactly, so the answer key's pages and quotes hold (DATA-5, DATA-6)."""
import hashlib
import json
from pathlib import Path

import pytest

from firstpass.citations import normalize, verify
from firstpass.pdf import looks_scanned, read_pages
from firstpass.synthetic.casefacts import load
from firstpass.synthetic.render import render_case
from firstpass.synthetic.templates import FOOTER

CASE = Path(__file__).resolve().parents[2] / "data" / "cases" / "file_a"
FACTS = CASE / "case_facts.yaml"


@pytest.fixture(scope="session")
def rendered(tmp_path_factory):
    out = tmp_path_factory.mktemp("rendered")
    manifest = render_case(FACTS, out, seed=7)
    texts = {b: read_pages((out / f"{b}.pdf").read_bytes()) for b in manifest["files"]}
    return out, manifest, texts


@pytest.fixture(scope="session")
def declared():
    """Claim page -> quotes the case facts place on it (duplicates carry none of their own)."""
    cf = load(FACTS)
    pages = cf.page_map()
    out: dict[int, list[str]] = {}
    for d in cf.documents:
        for quote, page in d.quotes().items():
            out.setdefault(pages[d.id][0] + page - 1, []).append(quote)
    return out


def page_text(texts, row) -> str:
    return texts[row["batch"]][row["page_in_batch"] - 1]


def test_page_counts_and_document_ranges_match_the_answer_key(rendered):
    _, manifest, texts = rendered
    assert len(texts["b1"]) == 23 and len(texts["b2"]) == 19
    assert [r["page"] for r in manifest["pages"]] == list(range(1, 43))
    key = json.loads((CASE / "answer_key.json").read_text(encoding="utf-8"))
    for d in key["documents"]:
        rows = [r for r in manifest["pages"] if r["document"] == d["doc"]]
        assert (rows[0]["page"], rows[-1]["page"]) == (d["first_page"], d["last_page"]), d["doc"]
        assert {r["batch"] for r in rows} == {d["batch"]}


def test_every_quote_on_a_typed_page_verifies(rendered, declared):
    _, manifest, texts = rendered
    failures = []
    for row in manifest["pages"]:
        if not row["text_layer"]:
            continue
        text = page_text(texts, row)
        for quote in declared.get(row["page"], []):
            v = verify(quote, text)
            if not v.verified:
                failures.append(f"p. {row['page']}: {quote!r} ({v.reason})")
    assert not failures, "\n".join(failures)


def test_image_pages_have_no_text_layer(rendered):
    _, manifest, texts = rendered
    image_rows = [r for r in manifest["pages"] if not r["text_layer"]]
    # File A: 12 scanned, faxed or handwritten pages, including the 4 rescanned duplicates.
    assert len(image_rows) == 12
    for row in image_rows:
        assert looks_scanned(page_text(texts, row)), f"p. {row['page']} ({row['render']}) has a text layer"
    looks = {r["render"] for r in image_rows}
    assert looks == {"scanned", "fax", "handwritten"}


def test_no_quote_appears_on_another_typed_page(rendered, declared):
    _, manifest, texts = rendered
    every = {q for qs in declared.values() for q in qs}
    stray = []
    for row in manifest["pages"]:
        if not row["text_layer"]:
            continue
        text = normalize(page_text(texts, row))[0]
        for q in every - set(declared.get(row["page"], [])):
            if normalize(q)[0] in text:
                stray.append(f"p. {row['page']}: {q!r}")
    assert not stray, "\n".join(stray)


def test_footer_on_every_typed_page(rendered):
    _, manifest, texts = rendered
    cf = load(FACTS)
    pages_of = {d.id: d.pages for d in cf.documents}
    for row in manifest["pages"]:
        if row["text_layer"]:
            text = " ".join(page_text(texts, row).split())
            assert FOOTER in text, f"p. {row['page']}: footer missing"
            assert f"Page {row['document_page']} of {pages_of[row['document']]}" in text, f"p. {row['page']}"


def test_rendering_is_deterministic(rendered, tmp_path):
    out, manifest, _ = rendered
    again = render_case(FACTS, tmp_path, seed=7)
    for b in manifest["files"]:
        first = hashlib.sha256((out / f"{b}.pdf").read_bytes()).hexdigest()
        second = hashlib.sha256((tmp_path / f"{b}.pdf").read_bytes()).hexdigest()
        assert first == second == again["files"][b]["sha256"], b
    assert (out / "manifest.json").read_bytes() == (tmp_path / "manifest.json").read_bytes()
