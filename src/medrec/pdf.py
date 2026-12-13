"""PDF reading: per-page text layer, scanned-page detection, quote checking."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from pypdf import PdfReader

from .schema import CheckedMedication, Medication, Verification

# A page with fewer real characters than this is treated as a scan.
MIN_TEXT_CHARS = 40


@dataclass
class PdfPages:
    path: Path
    texts: list[str]  # index 0 is page 1

    @property
    def count(self) -> int:
        return len(self.texts)

    @property
    def scanned_pages(self) -> list[int]:
        return [i + 1 for i, t in enumerate(self.texts) if len(_norm(t)) < MIN_TEXT_CHARS]


def read_pdf(path: str | Path) -> PdfPages:
    path = Path(path)
    reader = PdfReader(str(path))
    texts = [(page.extract_text() or "") for page in reader.pages]
    return PdfPages(path=path, texts=texts)


def _norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9./]+", " ", s)
    return " ".join(s.split())


def quote_on_page(quote: str, page_text: str, threshold: float = 0.85) -> bool:
    """True if the quote appears on the page, tolerating spacing and small OCR-style differences."""
    q, p = _norm(quote), _norm(page_text)
    if not q or not p:
        return False
    if q in p:
        return True
    # Slide a window the size of the quote across the page and take the best match.
    n = len(q)
    if n > len(p):
        return SequenceMatcher(None, q, p).ratio() >= threshold
    step = max(1, n // 4)
    best = 0.0
    for start in range(0, len(p) - n + 1, step):
        window = p[start : start + n + n // 5]
        best = max(best, SequenceMatcher(None, q, window).ratio())
        if best >= threshold:
            return True
    return False


def verify(med: Medication, pages: PdfPages) -> CheckedMedication:
    """Check the model's citation against the PDF's own text. Scanned pages go to a person."""
    data = med.model_dump()
    idx = med.page - 1
    if 0 <= idx < pages.count:
        text = pages.texts[idx]
        if len(_norm(text)) < MIN_TEXT_CHARS:
            return CheckedMedication(**data, verification=Verification.NO_TEXT_LAYER)
        if quote_on_page(med.quote, text):
            return CheckedMedication(**data, verification=Verification.VERIFIED, found_on_page=med.page)
    for i, text in enumerate(pages.texts):
        if i != idx and quote_on_page(med.quote, text):
            return CheckedMedication(**data, verification=Verification.WRONG_PAGE, found_on_page=i + 1)
    return CheckedMedication(**data, verification=Verification.NOT_FOUND)
