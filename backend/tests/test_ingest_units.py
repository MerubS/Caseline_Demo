"""Pure parts of ingest: near-duplicate rule and chunking (no database)."""
from firstpass.ingest.chunking import chunk_text
from firstpass.ingest.dedupe import near_duplicate_score, prepare

FORM = """PRIMARY TREATING PHYSICIAN'S PROGRESS REPORT (PR-2)
Patient: A. Person   DOB: 04/17/1988   Claim no.: T-1   Date of injury: 02/09/2026
Date of examination: {exam}
Reason for report: Periodic report
Subjective: {subjective}
Objective: Examination of the lumbar spine performed at this visit.
Work status: {status}
I declare under penalty of perjury that this report is true and correct to the best of my knowledge.
Signature (Occupational medicine)   Date {exam}
SYNTHETIC - NOT REAL PATIENT DATA   Page 2 of 2"""

A = FORM.format(exam="04/02/2026", subjective="Pain worse with prolonged standing.", status="temporarily totally disabled (TTD).")
B = FORM.format(exam="06/19/2026", subjective="Pain worse with prolonged standing.", status="temporarily totally disabled (TTD).")
RESCAN_A = (A.replace("standing", "standinq").replace("Objective", "0bjective").replace("lumbar", "Iumbar")
            + "\nPRODUCED BY CUSTODIAN 07/08/2026")


def score(x: str, y: str):
    return near_duplicate_score(*prepare(x), *prepare(y))


def test_rescan_with_ocr_errors_and_a_stamp_is_a_near_duplicate():
    assert score(RESCAN_A, A) is not None


def test_same_form_from_a_different_visit_is_not_a_duplicate():
    assert score(A, B) is None  # nearly identical text, different dates
    assert score(RESCAN_A, B) is None


def test_mentioning_an_earlier_visit_date_does_not_make_a_duplicate():
    later = B.replace("Pain worse", "Last seen on 04/02/2026. Pain worse")
    assert score(later, A) is None


def test_very_different_lengths_are_not_duplicates():
    assert score(A, A + "\n" + "Additional history paragraph. " * 20) is None


def test_chunks_overlap_and_cut_at_words():
    text = " ".join(f"word{i}" for i in range(400))
    parts = chunk_text(text, 200, 50)
    assert len(parts) > 5 and all(len(p) <= 200 for p in parts)
    assert all(not p.startswith(" ") and not p.endswith(" ") for p in parts)
    first_words, second_words = parts[0].split(), parts[1].split()
    assert set(first_words[-3:]) & set(second_words)  # overlap
    assert all(w.startswith("word") for p in parts for w in p.split())  # no word cut in half
    assert chunk_text("short page", 500, 150) == ["short page"]
    assert chunk_text("  ", 500, 150) == []
