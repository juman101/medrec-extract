from medrec.rules import RuleSet
from medrec.schema import CaseReport, CheckedMedication, Verification


def med(name, dose, freq, status="active", page=1, v=Verification.VERIFIED):
    return CheckedMedication(name=name, dose=dose, frequency=freq, status=status, page=page, quote=name,
                             prescriber="Dr X", verification=v)


def run(meds):
    report = CaseReport(case_id="t", source_file="t.pdf", pages=1, scanned_pages=[], medications=meds)
    return RuleSet.default().evaluate(report)


def ids(hits):
    return sorted(h.rule_id for h in hits)


def test_case_002_pattern():
    hits = run([
        med("Oxycodone", "10 mg", "every 4 hours as needed"),
        med("Naproxen", "500 mg", "twice daily"),
        med("Ibuprofen", "600 mg", "four times daily"),
        med("Alprazolam", "0.5 mg", "at bedtime"),
        med("Gabapentin", "300 mg", "three times daily"),
    ])
    assert ids(hits) == ["COMBO-OPI-BZD", "DUP-NSAID", "MME-90"]
    mme = next(h for h in hits if h.rule_id == "MME-90")
    assert "90 MME/day" in mme.message


def test_mme_band_and_brand_names():
    hits = run([med("Norco", "10 mg/325 mg", "every 6 hours as needed")])  # 40 MME: no hit
    assert ids(hits) == []
    hits = run([med("Norco", "10 mg/325 mg", "every 4 hours")])  # 60 MME: review band
    assert ids(hits) == ["MME-50"]


def test_discontinued_drugs_ignored():
    hits = run([med("Ibuprofen", "800 mg", "TID"), med("Naproxen", "500 mg", "BID", status="discontinued")])
    assert ids(hits) == []


def test_max_daily_dose_and_missing_fields():
    hits = run([med("Ibuprofen", "800 mg", "every 4 hours"), med("Meloxicam", None, None)])
    assert ids(hits) == ["DOSE-IBU", "DUP-NSAID", "FIELD-1"]


def test_unverified_citation():
    hits = run([med("Meloxicam", "15 mg", "daily", v=Verification.NOT_FOUND)])
    assert ids(hits) == ["CITE-1"]
