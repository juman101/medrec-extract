"""Standalone web UI for the Tooldesk app (no Tooldesk): one demo workspace, SQLite, seeded with the sample cases.

    uv run uvicorn medrec.ui_app:create_app --factory --port 8807

Headers `x-demo-workspace` and `x-demo-role` switch workspace and platform role for testing.
This is separate from the original review app in medrec.web (`medrec serve`).
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from .context import Context
from .plugin import PLUGIN
from .ui import create_router

PREFIX = "/app"


def create_app(database_url: str | None = None, seed: bool = True, settings: dict | None = None, extractor=None) -> FastAPI:
    engine = create_engine(database_url or os.environ.get("MEDREC_UI_DB", "sqlite:///medrec-ui.db"))
    PLUGIN.metadata.create_all(engine)
    app = FastAPI(title="Medical Record Review")
    app.state.meter_log, app.state.audit_log = [], []
    conf = dict(settings or {"data_key": ""})

    def make_ctx(workspace_id: str, user: str, role: str) -> Context:
        return Context(workspace_id=workspace_id, user_id=user, user_email=f"{user}@demo.local", role=role, db=Session(engine),
                       base_url=PREFIX, settings=conf,
                       meter=lambda event, quantity=1.0, cost_usd=0.0: app.state.meter_log.append((workspace_id, event, quantity, cost_usd)),
                       audit=lambda action, detail=None: app.state.audit_log.append((workspace_id, user, action, detail)))

    app.state.dev_context_factory = lambda request: make_ctx(
        request.headers.get("x-demo-workspace", "demo"), request.headers.get("x-demo-user", "demo"),
        request.headers.get("x-demo-role", "owner"))
    app.state.dev_hook_context_factory = lambda ws, request: make_ctx(ws, "system", "system")
    app.include_router(create_router(None, extractor=extractor), prefix=PREFIX)

    @app.get("/")
    def root():
        return RedirectResponse(PREFIX + "/")

    if seed:
        from .ui_models import Case

        ctx = make_ctx("demo", "demo", "owner")
        if not ctx.db.scalar(select(Case.id).where(Case.workspace_id == "demo").limit(1)):
            PLUGIN.seed_demo(ctx)
        ctx.db.close()
    return app
