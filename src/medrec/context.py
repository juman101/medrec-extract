"""Tooldesk plugin context (see the Tooldesk plugin contract). Tooldesk overrides both dependencies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from fastapi import Request
from sqlalchemy.orm import Session


@dataclass
class Context:
    workspace_id: str
    user_id: str
    user_email: str
    role: str
    db: Session
    base_url: str
    settings: Mapping[str, str] = field(default_factory=dict)
    meter: Callable[..., None] = lambda event, quantity=1.0, cost_usd=0.0: None
    audit: Callable[..., None] = lambda action, detail=None: None
    extra: dict[str, Any] = field(default_factory=dict)


def get_context(request: Request) -> Context:
    return request.app.state.dev_context_factory(request)


def get_hook_context(workspace_id: str, request: Request) -> Context:
    return request.app.state.dev_hook_context_factory(workspace_id, request)
