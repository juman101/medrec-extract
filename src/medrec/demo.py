"""Demo extraction for the three synthetic sample cases, used only when no Anthropic credentials exist.

The result is built from the hand-made labels in samples/labels (the same idea as the test suite's
`oracle_result`): for each labelled medication we take the first line on a labelled page that names
it as the quote, so the normal citation check still runs. It is NOT model output and the UI says so.
Any other PDF gets no demo result.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib.resources import files

from .pdf import PdfPages
from .schema import ExtractionResult, Medication

SAMPLES = files("medrec").joinpath("demo_samples")


def sample_cases() -> list[tuple[str, bytes]]:
    cases = SAMPLES.joinpath("cases")
    return sorted((p.name.removesuffix(".pdf"), p.read_bytes()) for p in cases.iterdir() if p.name.endswith(".pdf"))


@lru_cache
def _by_hash() -> dict[str, str]:
    return {hashlib.sha256(data).hexdigest(): case_id for case_id, data in sample_cases()}


def sample_id(pdf: bytes) -> str | None:
    return _by_hash().get(hashlib.sha256(pdf).hexdigest())


def _quote(name: str, pages: PdfPages, candidates: list[int]) -> tuple[int, str]:
    for page in candidates:
        if 1 <= page <= pages.count:
            for line in pages.texts[page - 1].splitlines():
                if name.lower() in line.lower():
                    return page, line.strip(" *-\t")
    return candidates[0], name


def demo_result(pdf: bytes, pages: PdfPages) -> ExtractionResult | None:
    case_id = sample_id(pdf)
    if case_id is None:
        return None
    label = json.loads(SAMPLES.joinpath("labels", f"{case_id}.json").read_text())
    meds = []
    for m in label["medications"]:
        page, quote = _quote(m["name"], pages, m["page"])
        meds.append(Medication(name=m["name"], dose=m["dose"], frequency=m["frequency"], start_date=m["start_date"],
                               prescriber=m["prescriber"], status=m["status"], page=page, quote=quote))
    return ExtractionResult(medications=meds, notes="Demo data: built from the sample case's hand-made label, not a model call.")
