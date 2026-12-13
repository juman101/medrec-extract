from medrec.extract import build_report, cost_usd
from medrec.pdf import quote_on_page, read_pdf, verify
from medrec.schema import Medication, Verification

from conftest import CASES, oracle_result


def test_scanned_pages_detected():
    assert read_pdf(CASES / "case_001.pdf").scanned_pages == []
    assert read_pdf(CASES / "case_003.pdf").scanned_pages == [2, 3]


def test_quote_matching_tolerates_spacing():
    page = "Plan today:\n  * Begin  Oxycodone 10 mg every 4 hours\nas needed for severe pain."
    assert quote_on_page("Begin Oxycodone 10 mg every 4 hours as needed for severe pain.", page)
    assert not quote_on_page("Begin Morphine 30 mg twice daily", page)


def test_verify_statuses():
    pages = read_pdf(CASES / "case_003.pdf")
    base = dict(name="Gabapentin", dose="600 mg", frequency="three times daily")
    right = Medication(**base, page=4, quote="05/25/2026  Gabapentin 600 mg tab")
    wrong = Medication(**base, page=1, quote="05/25/2026  Gabapentin 600 mg tab")
    invented = Medication(**base, page=4, quote="Gabapentin 1200 mg four times daily per neurology")
    scanned = Medication(**base, page=3, quote="Gabapentin increased from 300 mg TID to 600 mg")
    assert verify(right, pages).verification == Verification.VERIFIED
    w = verify(wrong, pages)
    assert w.verification == Verification.WRONG_PAGE and w.found_on_page == 4
    assert verify(invented, pages).verification == Verification.NOT_FOUND
    assert verify(scanned, pages).verification == Verification.NO_TEXT_LAYER


def test_build_report_with_oracle(fake_usage):
    pages = read_pdf(CASES / "case_001.pdf")
    report = build_report("case_001", pages, oracle_result("case_001"), fake_usage)
    assert len(report.medications) == 3
    assert all(m.verification == Verification.VERIFIED for m in report.medications)
    assert {h.rule_id for h in report.rule_hits} == set()


def test_cost():
    class U:
        input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 1_000_000, 100_000, 0, 0

    assert cost_usd("claude-opus-5-5", U) == 6.0
    assert cost_usd("unknown-model", U) == 0.0
