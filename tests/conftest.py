import json
from pathlib import Path

import pytest

from medrec.schema import ExtractionResult, Medication, Usage

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "samples" / "cases"
LABELS = ROOT / "samples" / "labels"

# Verbatim lines from samples/cases/case_001.pdf, so the citation check can match them.
CASE_001_QUOTES = {
    "Ibuprofen": (2, "Start Ibuprofen 800 mg three times daily with food."),
    "Cyclobenzaprine": (2, "Start Cyclobenzaprine 10 mg at bedtime for muscle spasm."),
    "Tramadol": (2, "Tramadol 50 mg every 6 hours as needed - stopped today, caused nausea"),
}


def label(case_id: str) -> dict:
    return json.loads((LABELS / f"{case_id}.json").read_text())


def oracle_result(case_id: str) -> ExtractionResult:
    """What a perfect model would return for a case, built from its label."""
    meds = []
    for m in label(case_id)["medications"]:
        quotes = CASE_001_QUOTES if case_id == "case_001" else {}
        page, quote = quotes.get(m["name"], (m["page"][0], m["name"]))
        meds.append(Medication(name=m["name"], dose=m["dose"], frequency=m["frequency"], start_date=m["start_date"],
                               prescriber=m["prescriber"], status=m["status"], page=page, quote=quote))
    return ExtractionResult(medications=meds)


@pytest.fixture
def fake_usage():
    return Usage(model="claude-opus-5-5", input_tokens=12000, output_tokens=900, cost_usd=0.066)
