"""Data shapes shared by extraction, rules, review and scoring."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


class Medication(BaseModel):
    """One medication as the model reads it from the record."""

    name: str = Field(description="Drug name as written, generic or brand, without dose.")
    dose: str | None = Field(
        default=None, description="Strength per administration as written, e.g. '10 mg', '5 mg/325 mg'."
    )
    frequency: str | None = Field(
        default=None, description="How often it is taken as written, e.g. 'every 6 hours as needed', 'twice daily'."
    )
    route: str | None = Field(default=None, description="Route if stated, e.g. 'oral', 'topical'.")
    start_date: str | None = Field(
        default=None, description="Start or prescription date in YYYY-MM-DD if stated, else null."
    )
    prescriber: str | None = Field(default=None, description="Prescribing clinician's name as written, else null.")
    page: int = Field(description="1-based PDF page number where this medication entry appears.")
    quote: str = Field(
        description="The exact text from that page that supports this entry, copied verbatim (one line or sentence)."
    )
    status: str | None = Field(
        default=None,
        description="'active', 'discontinued', 'requested' (in the treatment request) or null if unclear.",
    )


class ExtractionResult(BaseModel):
    """What the model returns for one case file."""

    medications: list[Medication]
    notes: str | None = Field(
        default=None, description="Anything a reviewer should know: illegible pages, conflicting entries."
    )


class Verification(str, Enum):
    VERIFIED = "verified"  # quote found on the cited page's text layer
    WRONG_PAGE = "wrong_page"  # quote found, but on a different page
    NOT_FOUND = "not_found"  # page has text, quote is not on it
    NO_TEXT_LAYER = "no_text_layer"  # scanned page: a person must check it


class CheckedMedication(Medication):
    verification: Verification
    found_on_page: int | None = None


class RuleHit(BaseModel):
    rule_id: str
    severity: str  # "info" | "review" | "flag"
    medication: str | None
    message: str
    page: int | None = None


class Usage(BaseModel):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cost_usd: float = 0.0


class CaseReport(BaseModel):
    """Everything produced for one case file. This is what the review screens show."""

    case_id: str
    source_file: str
    pages: int
    scanned_pages: list[int]
    medications: list[CheckedMedication]
    rule_hits: list[RuleHit] = []
    notes: str | None = None
    usage: Usage | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
