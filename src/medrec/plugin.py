"""medrec as a Tooldesk app (see the Tooldesk plugin contract)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import jinja2
from fastapi import APIRouter
from sqlalchemy import MetaData


@dataclass
class Setting:
    name: str
    label: str
    secret: bool = False
    help: str = ""
    required: bool = False


@dataclass
class Plugin:
    key: str
    name: str
    tagline: str
    description: str
    icon: str
    create_router: Callable[[jinja2.BaseLoader | None], APIRouter]
    metadata: MetaData
    nav: list[tuple[str, str]]
    settings: list[Setting] = field(default_factory=list)
    create_public_router: Callable[[], APIRouter] | None = None
    periodic: list[Callable] = field(default_factory=list)
    seed_demo: Callable | None = None


def _seed(ctx) -> None:
    """Load the three synthetic sample cases with their demo (label-based) extraction results."""
    from .demo import sample_cases
    from .ui import create_case

    for case_id, data in sample_cases():
        create_case(ctx, f"{case_id}.pdf", data, synthetic=True)


def _router(loader):
    from .ui import create_router

    return create_router(loader)


def _metadata():
    from .ui_models import Base

    return Base.metadata


PLUGIN = Plugin(
    key="medrec",
    name="Medical Record Review",
    tagline="Medication lists from medical-record PDFs, with page citations and rule checks",
    description="Upload a case PDF; Claude lists every medication with the page and line it came from, each citation "
                "is checked against the PDF text, written rules flag opioid MME, duplicate classes and risky "
                "combinations, and a clinical reviewer accepts, edits or rejects each row.",
    icon="🩺",
    create_router=_router,
    metadata=_metadata(),
    nav=[("Cases", "/"), ("Upload", "/upload")],
    settings=[
        Setting("data_key", "Data encryption key", secret=True,
                help="Fernet key used to encrypt stored PDFs and reports (make one with `medrec keygen`). "
                     "If empty, MEDREC_DATA_KEY from the server environment is used; with neither, uploads are refused."),
    ],
    seed_demo=_seed,
)
