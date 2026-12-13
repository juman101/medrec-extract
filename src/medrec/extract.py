"""Medication extraction with Claude.

The whole PDF goes to the model as a document block, so typed and scanned pages are read the
same way (no separate OCR step). Output is constrained to the ExtractionResult schema. Every
entry must name its page and quote the line it came from; `pdf.verify` then checks that quote
against the PDF's own text layer, and anything it cannot confirm is marked for a person.
"""

from __future__ import annotations

import base64
from pathlib import Path

import anthropic

from .pdf import PdfPages, read_pdf, verify
from .schema import CaseReport, ExtractionResult, Usage

DEFAULT_MODEL = "claude-opus-5-5"
MAX_PDF_BYTES = 30 * 1024 * 1024  # API limit is 32 MB per request

# USD per million tokens: (input, output, cache read, cache write).
# List prices as of Dec 2026; check https://claude.com/pricing before quoting costs.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-opus-4-8": (5.00, 25.00, 0.50, 6.25),
}

SYSTEM_PROMPT = """You extract medications from workers' compensation medical records for a claims review team.
A nurse or physician reviewer checks everything you return, and makes every decision.

List every distinct medication mentioned in the records: current medications, medications
in the treatment request, and discontinued ones (mark status). If the same medication
appears in several places with the same dose and frequency, list it once, citing the page
where it is most fully described. If dose or frequency differ between entries, list each one
separately, because the difference matters to the reviewer.

For each entry:
- page: the 1-based page number of the PDF where the entry appears. Count PDF pages, not
  page numbers printed on the document.
- quote: copy the supporting text from that page exactly as written, one line or sentence.
  Do not paraphrase or fix typos. The quote is checked against the page automatically.
- Leave a field null when the record does not state it. Never infer a dose, date or
  prescriber that is not written down.
- start_date: convert to YYYY-MM-DD only when the full date is written.

Pages may be scanned, rotated or hard to read. If something is illegible, leave it out of
the fields and say so in notes rather than guessing."""


def cost_usd(model: str, usage) -> float:
    price = PRICES.get(model)
    if price is None:
        return 0.0
    p_in, p_out, p_cr, p_cw = price
    return round(
        (
            (usage.input_tokens or 0) * p_in
            + (usage.output_tokens or 0) * p_out
            + (getattr(usage, "cache_read_input_tokens", 0) or 0) * p_cr
            + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * p_cw
        )
        / 1_000_000,
        6,
    )


class ExtractionError(RuntimeError):
    pass


def call_model(
    pdf_path: Path,
    client: anthropic.Anthropic | None = None,
    model: str = DEFAULT_MODEL,
    effort: str = "high",
) -> tuple[ExtractionResult, Usage]:
    data = pdf_path.read_bytes()
    if len(data) > MAX_PDF_BYTES:
        raise ExtractionError(f"{pdf_path.name} is {len(data) // 1_000_000} MB; split it below 30 MB.")
    client = client or anthropic.Anthropic()

    response = client.beta.messages.parse(
        model=model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        output_config={"effort": effort},
        output_format=ExtractionResult,
        # If a safety classifier declines, the API re-runs the request on a fallback model.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": base64.standard_b64encode(data).decode(),
                        },
                        "title": pdf_path.name,
                    },
                    {"type": "text", "text": "Extract every medication from this case file."},
                ],
            }
        ],
    )

    if response.stop_reason == "refusal":
        raise ExtractionError(f"Model declined the request (request id {response._request_id}).")
    if response.stop_reason == "max_tokens":
        raise ExtractionError("Output was cut off at max_tokens; split the file and retry.")
    if response.parsed_output is None:
        raise ExtractionError("Model returned no parseable output.")

    served_by = response.model or model
    usage = Usage(
        model=served_by,
        input_tokens=response.usage.input_tokens or 0,
        output_tokens=response.usage.output_tokens or 0,
        cache_read_input_tokens=getattr(response.usage, "cache_read_input_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(response.usage, "cache_creation_input_tokens", 0) or 0,
        cost_usd=cost_usd(served_by, response.usage),
    )
    return response.parsed_output, usage


def build_report(case_id: str, pages: PdfPages, result: ExtractionResult, usage: Usage | None) -> CaseReport:
    from .rules import RuleSet  # local import keeps extract usable without rules

    checked = [verify(m, pages) for m in result.medications]
    report = CaseReport(
        case_id=case_id,
        source_file=pages.path.name,
        pages=pages.count,
        scanned_pages=pages.scanned_pages,
        medications=checked,
        notes=result.notes,
        usage=usage,
    )
    report.rule_hits = RuleSet.default().evaluate(report)
    return report


def extract_case(
    pdf_path: str | Path,
    client: anthropic.Anthropic | None = None,
    model: str = DEFAULT_MODEL,
    effort: str = "high",
) -> CaseReport:
    pdf_path = Path(pdf_path)
    pages = read_pdf(pdf_path)
    result, usage = call_model(pdf_path, client=client, model=model, effort=effort)
    return build_report(pdf_path.stem, pages, result, usage)
