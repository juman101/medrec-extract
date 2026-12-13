import copy

from medrec.evaluate import field_equal, score_case, summarize

from conftest import label


def test_field_equivalence():
    assert field_equal("dose", "10 mg", "10mg")
    assert field_equal("frequency", "three times daily", "TID")
    assert not field_equal("frequency", "every 6 hours as needed", "every 6 hours")
    assert field_equal("prescriber", "Priya Raman, MD", "Dr. P. Raman")
    assert field_equal("page", [2, 3], 3)
    assert not field_equal("start_date", "2026-03-02", None)


def test_perfect_and_imperfect_predictions():
    gold = label("case_003")
    perfect = {"case_id": "case_003", "medications": [{**m, "page": m["page"][0]} for m in gold["medications"]],
               "usage": {"cost_usd": 0.05}}
    s = summarize([score_case(gold, perfect)])
    assert s["medications"]["f1"] == 1.0 and s["all_fields_accuracy"] == 1.0

    bad = copy.deepcopy(perfect)
    bad["medications"].pop()  # miss gabapentin 600
    bad["medications"][0]["dose"] = "5 mg/325 mg"  # wrong hydrocodone dose
    bad["medications"].append({"name": "Aspirin", "dose": "81 mg", "frequency": "daily", "page": 1})
    s = summarize([score_case(gold, bad)])
    assert s["medications"]["tp"] == 4 and s["medications"]["fn"] == 1 and s["medications"]["fp"] == 1
    assert s["field_accuracy"]["dose"] == 0.75
    kinds = sorted(e["type"] for e in s["errors"]["case_003"])
    assert kinds == ["extra", "missed", "wrong_field"]


def test_two_entries_same_drug_matched_by_dose():
    gold = label("case_003")
    preds = {"case_id": "case_003", "medications": [
        {"name": "gabapentin", "dose": "600 mg", "frequency": "TID", "page": 4,
         "start_date": "2026-05-25", "prescriber": "W. Chen DO"},
        {"name": "Gabapentin", "dose": "300 mg", "frequency": "three times daily", "page": 2,
         "start_date": "2026-05-04", "prescriber": "Wei Chen, DO"},
    ]}
    s = score_case(gold, preds)
    assert s.tp == 2 and not [e for e in s.errors if e["type"] == "wrong_field"]
