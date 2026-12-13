"""medrec as a Tooldesk app: upload a case PDF, review each extracted medication, read the summary, export JSON.

Roles come from the platform: owner/admin/member review (upload, decide, open the PDF, export);
viewer gets the read-only adjuster summary. PDFs and reports are stored Fernet-encrypted per row.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Callable

import jinja2
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy import select

from .context import Context, get_context
from .demo import demo_result
from .extract import DEFAULT_MODEL, build_report, call_model
from .pdf import read_pdf
from .rules import RuleSet
from .schema import CaseReport, CheckedMedication, ExtractionResult, Usage
from .ui_models import Case, Decision

NAV = [("Cases", "/"), ("Upload", "/upload")]
MAX_UPLOAD = 25 * 1024 * 1024
EDIT_FIELDS = ["name", "dose", "frequency", "route", "start_date", "prescriber", "status", "page"]
REVIEWER_ROLES = {"owner", "admin", "member"}
NEEDS_KEY = "Needs ANTHROPIC_API_KEY: extraction runs on Claude, and only the three synthetic sample cases have demo results."

Extractor = Callable[[Path], tuple[ExtractionResult, Usage | None]]


class KeyMissing(RuntimeError):
    pass


def has_credentials() -> bool:
    if os.environ.get("MEDREC_NO_LLM") == "1":
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def _fernet(ctx: Context) -> Fernet | None:
    key = (ctx.settings.get("data_key") or "").strip() or os.environ.get("MEDREC_DATA_KEY", "").strip()
    if not key:
        return None
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        raise KeyMissing("The data key setting is not a valid Fernet key (make one with `medrec keygen`).")


def _seal(ctx: Context, data: bytes, synthetic: bool = False) -> tuple[bytes, bool]:
    """Encrypt with the workspace key. Without one, refuse unless plaintext is allowed (or the data is a synthetic sample)."""
    f = _fernet(ctx)
    if f:
        return f.encrypt(data), True
    if synthetic or os.environ.get("MEDREC_ALLOW_PLAINTEXT") == "1":
        return data, False
    raise KeyMissing("No data key: set the app's data key setting or MEDREC_DATA_KEY (make one with `medrec keygen`). "
                     "For synthetic test files only, MEDREC_ALLOW_PLAINTEXT=1 stores them unencrypted.")


def _open(ctx: Context, case: Case, blob: bytes) -> bytes:
    if not case.encrypted:
        return blob
    f = _fernet(ctx)
    if f is None:
        raise HTTPException(409, "This case is encrypted and no data key is configured.")
    try:
        return f.decrypt(blob)
    except InvalidToken:
        raise HTTPException(409, "This case was encrypted with a different data key.")


def _role_can_review(ctx: Context) -> bool:
    return ctx.role in REVIEWER_ROLES


def _need_reviewer(ctx: Context) -> None:
    if not _role_can_review(ctx):
        raise HTTPException(403, "Viewers can read the case summary but cannot change or open case files.")


def create_case(ctx: Context, name: str, pdf: bytes, extractor: Extractor | None = None, synthetic: bool = False) -> Case:
    """Store the PDF and run extraction synchronously. Raises KeyMissing when the PDF cannot be stored safely."""
    sealed, encrypted = _seal(ctx, pdf, synthetic)
    case = Case(workspace_id=ctx.workspace_id, name=name[:200], pdf=sealed, encrypted=encrypted, created_by=ctx.user_id)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "case.pdf"
        path.write_bytes(pdf)
        os.chmod(path, 0o600)
        try:
            pages = read_pdf(path)
            report: CaseReport | None = None
            if extractor is None and not has_credentials():
                demo = demo_result(pdf, pages)
                if demo is not None:
                    report, case.source = build_report(Path(name).stem, pages, demo, None), "demo"
                else:
                    case.status, case.source, case.error = "needs_llm", "none", NEEDS_KEY
            else:
                run = extractor or (lambda p: call_model(p, model=os.environ.get("MEDREC_MODEL", DEFAULT_MODEL)))
                result, usage = run(path)
                cost = usage.cost_usd if usage else 0.0
                ctx.meter("llm_call", 1, cost)
                report, case.source, case.cost_usd = build_report(Path(name).stem, pages, result, usage), "llm", cost
            if report is not None:
                report.source_file = name
                case.report = _seal(ctx, report.model_dump_json().encode(), synthetic)[0]
                case.status = "ready"
        except KeyMissing:
            raise
        except Exception as e:  # noqa: BLE001 - shown on the case page; the audit log keeps only the type
            case.status, case.error = "error", f"{type(e).__name__}: {e}"[:500]
    ctx.db.add(case)
    ctx.db.commit()
    ctx.audit("medrec.upload", {"case_id": case.id, "bytes": len(pdf), "status": case.status, "source": case.source})
    return case


def _get_case(ctx: Context, case_id: int) -> Case:
    case = ctx.db.scalar(select(Case).where(Case.id == case_id, Case.workspace_id == ctx.workspace_id))
    if not case:
        raise HTTPException(404, "No such case")
    return case


def _report(ctx: Context, case: Case) -> CaseReport | None:
    if not case.report:
        return None
    return CaseReport.model_validate_json(_open(ctx, case, case.report))


def _latest_decisions(ctx: Context, case: Case) -> dict[int, Decision]:
    rows = ctx.db.scalars(select(Decision).where(Decision.case_id == case.id, Decision.workspace_id == ctx.workspace_id)
                          .order_by(Decision.id)).all()
    return {d.med_index: d for d in rows}


def _items(report: CaseReport, decisions: dict[int, Decision]) -> list[dict]:
    out = []
    for i, m in enumerate(report.medications):
        d = decisions.get(i)
        row = m.model_dump(mode="json")
        if d and d.decision == "edit" and d.edited:
            row.update(d.edited)
        out.append({"index": i, "med": row, "original": m.model_dump(mode="json"), "decision": d})
    return out


def _effective(report: CaseReport, items: list[dict]) -> list[CheckedMedication]:
    """Medication list after the reviewer's decisions: edits applied, rejected rows dropped."""
    return [CheckedMedication.model_validate(it["med"]) for it in items
            if not (it["decision"] and it["decision"].decision == "reject")]


def _summary(report: CaseReport, items: list[dict]) -> dict:
    rules = RuleSet.default()
    meds = _effective(report, items)
    hits = rules.evaluate(report.model_copy(update={"medications": meds}))
    mme, counted, _ = rules.total_mme(meds)
    return {"meds": meds, "hits": hits, "mme": mme if counted else None,
            "flags": sum(h.severity == "flag" for h in hits), "reviews": sum(h.severity == "review" for h in hits),
            "decided": sum(1 for it in items if it["decision"]), "total": len(items)}


def create_router(loader: jinja2.BaseLoader | None = None, extractor: Extractor | None = None) -> APIRouter:
    loaders = [loader, jinja2.PackageLoader("medrec")] if loader else [jinja2.PackageLoader("medrec")]
    env = jinja2.Environment(loader=jinja2.ChoiceLoader(loaders), autoescape=True)
    r = APIRouter()

    def page(request: Request, ctx: Context, name: str, status_code: int = 200, **kw) -> HTMLResponse:
        nav = [(label, ctx.base_url + path) for label, path in NAV]
        csrf = ctx.extra.get("csrf_input") or getattr(request.state, "csrf_input", None)
        if csrf:
            kw["csrf_input"] = csrf  # Tooldesk hands its CSRF helper over this way
        return HTMLResponse(env.get_template(name).render(request=request, ctx=ctx, nav=nav, app_name="Medical Record Review",
                                                          can_review=_role_can_review(ctx), **kw), status_code=status_code)

    @r.get("/static/ui.css")
    def css():
        from importlib.resources import files

        return PlainTextResponse(files("medrec").joinpath("static/ui.css").read_text(), media_type="text/css")

    @r.get("/", response_class=HTMLResponse)
    def index(request: Request, ctx: Context = Depends(get_context)):
        cases = ctx.db.scalars(select(Case).where(Case.workspace_id == ctx.workspace_id).order_by(Case.id.desc()).limit(200)).all()
        return page(request, ctx, "medrec/index.html", cases=cases)

    @r.get("/upload", response_class=HTMLResponse)
    def upload_form(request: Request, ctx: Context = Depends(get_context)):
        _need_reviewer(ctx)
        return page(request, ctx, "medrec/upload.html", error=None, llm=has_credentials())

    @r.post("/cases")
    async def upload(request: Request, ctx: Context = Depends(get_context), file: UploadFile = File(...), name: str = Form("")):
        _need_reviewer(ctx)
        data = await file.read(MAX_UPLOAD + 1)
        error = None
        if len(data) > MAX_UPLOAD:
            error, code = "The file is over 25 MB. Split it and upload the parts.", 413
        elif not data.startswith(b"%PDF-"):
            error, code = "That is not a PDF file.", 400
        if error:
            return page(request, ctx, "medrec/upload.html", status_code=code, error=error, llm=has_credentials())
        fname = Path(file.filename or "upload.pdf").name
        try:
            case = create_case(ctx, name.strip() or fname, data, extractor)
        except KeyMissing as e:
            return page(request, ctx, "medrec/upload.html", status_code=400, error=str(e), llm=has_credentials())
        return RedirectResponse(f"{ctx.base_url}/cases/{case.id}", status_code=303)

    @r.get("/cases/{case_id}", response_class=HTMLResponse)
    def case_page(case_id: int, request: Request, ctx: Context = Depends(get_context)):
        case = _get_case(ctx, case_id)
        if not _role_can_review(ctx):
            return RedirectResponse(f"{ctx.base_url}/cases/{case.id}/summary", status_code=303)
        report = _report(ctx, case)
        items = _items(report, _latest_decisions(ctx, case)) if report else []
        summary = _summary(report, items) if report else None
        return page(request, ctx, "medrec/case.html", case=case, report=report, items=items, s=summary, fields=EDIT_FIELDS)

    @r.post("/cases/{case_id}/decisions")
    async def decide(case_id: int, request: Request, ctx: Context = Depends(get_context)):
        _need_reviewer(ctx)
        case = _get_case(ctx, case_id)
        report = _report(ctx, case)
        if report is None:
            raise HTTPException(409, "This case has no extraction to review.")
        form = await request.form()
        try:
            index = int(form.get("index", ""))
        except ValueError:
            raise HTTPException(400, "Missing medication index")
        decision = form.get("decision")
        if decision not in ("accept", "edit", "reject") or not 0 <= index < len(report.medications):
            raise HTTPException(400, "Bad decision")
        edited = None
        if decision == "edit":
            orig = report.medications[index].model_dump(mode="json")
            edited = {}
            for f in EDIT_FIELDS:
                if f not in form:
                    continue
                v = (form.get(f) or "").strip() or None
                if f == "page":
                    try:
                        v = int(v) if v else orig["page"]
                    except ValueError:
                        raise HTTPException(400, "Page must be a number")
                if f == "name" and not v:
                    raise HTTPException(400, "Name cannot be empty")
                if v != orig.get(f):
                    edited[f] = v
        ctx.db.add(Decision(workspace_id=ctx.workspace_id, case_id=case.id, med_index=index, decision=decision,
                            edited=edited, user_id=ctx.user_id))
        ctx.db.commit()
        ctx.audit("medrec.decision", {"case_id": case.id, "index": index, "decision": decision,
                                      "fields": sorted(edited) if edited else []})
        return RedirectResponse(f"{ctx.base_url}/cases/{case.id}#med-{index}", status_code=303)

    @r.get("/cases/{case_id}/pdf")
    def pdf(case_id: int, ctx: Context = Depends(get_context)):
        _need_reviewer(ctx)
        case = _get_case(ctx, case_id)
        data = _open(ctx, case, case.pdf)
        return Response(data, media_type="application/pdf", headers={
            "Content-Disposition": "inline", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @r.get("/cases/{case_id}/summary", response_class=HTMLResponse)
    def summary(case_id: int, request: Request, ctx: Context = Depends(get_context)):
        case = _get_case(ctx, case_id)
        report = _report(ctx, case)
        items = _items(report, _latest_decisions(ctx, case)) if report else []
        return page(request, ctx, "medrec/summary.html", case=case, report=report, s=_summary(report, items) if report else None)

    def export_data(ctx: Context, case: Case) -> dict:
        report = _report(ctx, case)
        items = _items(report, _latest_decisions(ctx, case)) if report else []
        s = _summary(report, items) if report else None
        return {
            "case_id": case.id, "name": case.name, "status": case.status, "source": case.source,
            "demo_data": case.source == "demo", "created_at": case.created_at.isoformat(),
            "pages": report.pages if report else None,
            "medications": [{**it["med"], "decision": it["decision"].decision if it["decision"] else "pending",
                             "decided_by": it["decision"].user_id if it["decision"] else None,
                             "decided_at": it["decision"].decided_at.isoformat() if it["decision"] else None}
                            for it in items],
            "rule_hits": [h.model_dump(mode="json") for h in s["hits"]] if s else [],
            "mme_per_day": s["mme"] if s else None,
        }

    @r.get("/cases/{case_id}/export.json")
    def export(case_id: int, ctx: Context = Depends(get_context)):
        _need_reviewer(ctx)
        case = _get_case(ctx, case_id)
        data = export_data(ctx, case)
        ctx.audit("medrec.export", {"case_id": case.id})
        return JSONResponse(data, headers={"content-disposition": f'attachment; filename="medrec-case-{case.id}.json"',
                                           "Cache-Control": "no-store"})

    @r.get("/api/cases")
    def api_cases(ctx: Context = Depends(get_context)):
        cases = ctx.db.scalars(select(Case).where(Case.workspace_id == ctx.workspace_id).order_by(Case.id.desc())).all()
        return [{"id": c.id, "name": c.name, "status": c.status, "source": c.source, "created_at": c.created_at.isoformat()}
                for c in cases]

    @r.get("/api/cases/{case_id}")
    def api_case(case_id: int, ctx: Context = Depends(get_context)):
        _need_reviewer(ctx)
        case = _get_case(ctx, case_id)
        ctx.audit("medrec.export", {"case_id": case.id, "via": "api"})
        return export_data(ctx, case)

    return r
