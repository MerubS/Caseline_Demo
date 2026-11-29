from firstpass.citations import normalize, verify

PAGE = """PRIMARY TREATING PHYSICIAN'S PROGRESS REPORT (PR-2)
Subjective: Worsening left leg
numbness since last visit.
MRI of the lumbar spine dated 03/14/2026 from Cedar Point Imaging reviewed: L4-5 disc
protrusion contacting the left L5 nerve root.
Work status: modified duty, no lifting over 10 lbs, no bending or stooping."""


def test_exact_match_returns_original_offsets():
    v = verify("Work status: modified duty, no lifting over 10 lbs", PAGE)
    assert v.verified and v.score == 100
    assert PAGE[v.start:v.end] == "Work status: modified duty, no lifting over 10 lbs"


def test_line_breaks_case_and_punctuation_do_not_matter():
    v = verify("worsening LEFT leg numbness since last visit", PAGE)
    assert v.verified
    assert PAGE[v.start:v.end].replace("\n", " ") == "Worsening left leg numbness since last visit"


def test_ocr_noise_passes_fuzzy_threshold():
    noisy = "MRl of the lumbar spinc dated 03/14/2026 from Cedar Polnt Imaging reviewed"
    v = verify(noisy, PAGE)
    assert v.verified and 90 <= v.score < 100
    assert "Cedar Point Imaging" in PAGE[v.start:v.end]


def test_fabricated_quote_is_rejected():
    v = verify("Patient denies any prior injury to the low back and has no restrictions.", PAGE)
    assert not v.verified and v.start is None
    assert "below" in v.reason


def test_short_quote_must_match_exactly():
    assert verify("10 lbs", PAGE).verified
    v = verify("15 lbs", PAGE)  # one character off; fuzzy would accept it
    assert not v.verified and "short quote" in v.reason


def test_empty_inputs():
    assert not verify("", PAGE).verified
    assert not verify("anything at all here", "   ").verified


def test_normalize_index_maps_back_to_source():
    text = "Dx:  Lumbar\nstrain (S39.012A)."
    norm, index = normalize(text)
    assert norm == "dx lumbar strain s39 012a"
    assert text[index[norm.index("lumbar")]] == "L"


def test_threshold_is_configurable():
    noisy = "MRl of the lumbar spinc dated 03/14/2026 from Cedar Polnt Imaging reviewed"
    assert not verify(noisy, PAGE, threshold=99.5).verified
