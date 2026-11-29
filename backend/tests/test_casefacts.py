from datetime import date
from pathlib import Path

import pytest

from firstpass.models import FindingKind
from firstpass.synthetic.casefacts import answer_key, largest_treatment_gap, load, validate

FILE_A = Path(__file__).resolve().parents[2] / "data" / "cases" / "file_a" / "case_facts.yaml"


@pytest.fixture(scope="module")
def cf():
    return load(FILE_A)


@pytest.fixture(scope="module")
def key(cf):
    return answer_key(cf)


def test_file_a_is_valid(cf):
    assert validate(cf) == []


def test_covers_every_planted_issue_kind_required_by_data_3(cf):
    kinds = {i.kind for i in cf.issues}
    assert kinds == set(FindingKind)
    assert sum(i.kind == FindingKind.missing_record for i in cf.issues) >= 2


def test_messiness_requirements(cf):
    renders = [d.render for d in cf.documents for _ in range(d.pages)]
    scanned_share = sum(r != "typed" for r in renders) / len(renders)
    assert scanned_share >= 0.15
    assert sum(d.render == "handwritten" for d in cf.documents) >= 2
    assert any(d.duplicate_of for d in cf.documents)
    assert any(e.provenance.value == "summarized" for d in cf.documents for e in d.events)


def test_pages_are_contiguous_across_batches(cf, key):
    assert key["pages_total"] == 42
    b1, b2 = key["batches"]
    assert (b1["first_page"], b1["last_page"], b2["first_page"]) == (1, 23, 24)


def test_gap_is_computed_not_just_declared(cf):
    gap = largest_treatment_gap(cf, upto_batch="b1", since=date(2026, 2, 9))
    assert (gap.start, gap.end, gap.days) == (date(2026, 4, 7), date(2026, 6, 19), 73)


def test_timeline_excludes_summaries_and_duplicates(key):
    ids = {r["event_id"] for r in key["timeline"]}
    assert not ids & {s["event_id"] for s in key["summarized_events"]}
    dup_pages = {d["page"] for d in key["duplicate_pages"]}
    assert not {r["page"] for r in key["timeline"]} & dup_pages
    dates = [r["date"] for r in key["timeline"]]
    assert dates == sorted(dates)


def test_summaries_point_at_originals(key):
    by_id = {r["event_id"]: r for r in key["timeline"]}
    for s in key["summarized_events"]:
        assert by_id[s["original_event_id"]]["page"] == s["original_page"]


def test_repeat_review_expectations(key):
    assert key["by_batch"]["b1"]["new"] == ["i01", "i02", "i03", "i04", "i05", "i06", "i07"]
    assert key["by_batch"]["b2"]["new"] == ["i08", "i09"]
    assert key["by_batch"]["b2"]["resolved"] == ["i06"]  # the missing MRI arrives in batch 2
    assert "i06" not in key["by_batch"]["b2"]["open_after"]


def test_validator_catches_a_misplaced_quote(cf):
    broken = cf.model_copy(deep=True)
    broken.issues[0].evidence[0].quote = "A sentence that appears nowhere in the file."
    assert any("evidence quote not placed" in e for e in validate(broken))


def test_validator_catches_a_wrong_gap(cf):
    broken = cf.model_copy(deep=True)
    gap_issue = next(i for i in broken.issues if i.gap)
    gap_issue.gap.days = 60
    assert any("declared gap" in e for e in validate(broken))
