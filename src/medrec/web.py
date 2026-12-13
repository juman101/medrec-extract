"""Review web app: one screen for the nurse/physician reviewer, one for the adjuster.

    medrec serve            # http://127.0.0.1:8000

Every request is authenticated (HTTP Basic over TLS in any real deployment) and every view,
upload, correction and sign-off is written to the audit log.
"""


import os
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from .audit import AuditLog
from .auth import Users
from .extract import DEFAULT_MODEL, build_report, call_model
from .pdf import read_pdf
from .rules import RuleSet
from .schema import CaseReport, CheckedMedication, Verification
from .store import Store

FIELDS = ["name", "dose", "frequency", "route", "start_date", "prescriber", "status", "page"]
MAX_UPLOAD = 30 * 1024 * 1024

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
security = HTTPBasic(realm="medrec")


class User:
    def __init__(self, name: str, role: str):
        self.name, self.role = name, role


def create_app(store: Store | None = None, users: Users | None = None, audit: AuditLog | None = None, extractor=None) -> FastAPI:
    store = store or Store.from_env()
    users = users or Users()
    audit = audit or AuditLog(os.environ.get("MEDREC_AUDIT_LOG", "data/audit.jsonl"))
    extractor = extractor or (lambda path: call_model(path, model=os.environ.get("MEDREC_MODEL", DEFAULT_MODEL)))
    rules = RuleSet.default()
    app = FastAPI(title="medrec", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'self'"
        return resp

    def current_user(creds: Annotated[HTTPBasicCredentials, Depends(security)]) -> User:
        role = users.authenticate(creds.username, creds.password)
        if not role:
            audit.record(creds.username, "-", "login_failed")
            raise HTTPException(401, "Wrong username or password", headers={"WWW-Authenticate": 'Basic realm="medrec"'})
        return User(creds.username, role)

    def need(*roles: str):
        def dep(user: Annotated[User, Depends(current_user)]) -> User:
            if user.role not in roles:
                audit.record(user.name, user.role, "forbidden", detail={"needed": list(roles)})
                raise HTTPException(403, "Your role cannot open this page.")
            return user

        return dep

    def status(case_id: str) -> dict:
        return store.load_json(case_id, "status") or {"state": "unknown"}

    def report_or_404(case_id: str) -> CaseReport:
        try:
            report = store.load_report(case_id)
        except ValueError:
            raise HTTPException(404)
        if not report:
            raise HTTPException(404, "No extraction for this case yet.")
        return report

    def reviewed_meds(review: dict | None, report: CaseReport) -> list[CheckedMedication]:
        """The medication list after the reviewer's decisions (rejected rows dropped)."""
        if not review:
            return report.medications
        out = []
        for item in review["items"]:
            if item["decision"] == "rejected":
                continue
            data = {k: item.get(k) for k in FIELDS}
            data["quote"] = item.get("quote") or ""
            data["verification"] = Verification.VERIFIED if item["decision"] != "added" else Verification.NO_TEXT_LAYER
            out.append(CheckedMedication.model_validate(data))
        return out

    def run_extraction(case_id: str, actor: str) -> None:
        try:
            pdf = store.load_pdf(case_id)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / f"{case_id}.pdf"
                path.write_bytes(pdf)
                os.chmod(path, 0o600)
                pages = read_pdf(path)
                result, usage = extractor(path)
                report = build_report(case_id, pages, result, usage)
            report.source_file = (store.load_json(case_id, "status") or {}).get("filename", report.source_file)
            store.save_report(report)
            store.save_json(case_id, "status", {**status(case_id), "state": "ready"})
            audit.record(actor, "system", "extraction_done", case_id,
                         {"medications": len(report.medications), "cost_usd": report.usage.cost_usd if report.usage else None})
        except Exception as e:  # noqa: BLE001 - status shows the message; the audit log keeps only the type
            store.save_json(case_id, "status", {**status(case_id), "state": "error", "error": str(e)[:300]})
            audit.record(actor, "system", "extraction_failed", case_id, {"error": type(e).__name__})

    # --- routes --------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, user: Annotated[User, Depends(current_user)]):
        cases = []
        for cid in store.list_cases():
            st, review = status(cid), store.load_json(cid, "review")
            cases.append({"id": cid, "filename": st.get("filename", cid), "state": st.get("state"),
                          "signed_off": bool(review and review.get("signed_off"))})
        audit.record(user.name, user.role, "list_cases")
        return templates.TemplateResponse(request, "index.html", {"user": user, "cases": cases, "encrypted": store.encrypted})

    @app.post("/cases")
    async def upload(background: BackgroundTasks, user: Annotated[User, Depends(need("admin", "reviewer"))],
                     file: UploadFile = File(...)):
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "File is over 30 MB.")
        if not data.startswith(b"%PDF"):
            raise HTTPException(400, "Only PDF files are accepted.")
        case_id = store.new_case_id()
        store.save_pdf(case_id, data)
        store.save_json(case_id, "status", {"state": "processing", "filename": Path(file.filename or "upload.pdf").name})
        audit.record(user.name, user.role, "upload", case_id, {"bytes": len(data)})
        background.add_task(run_extraction, case_id, user.name)
        return RedirectResponse("/", status_code=303)

    @app.get("/cases/{case_id}/pdf")
    def pdf(case_id: str, user: Annotated[User, Depends(need("reviewer", "admin"))]):
        try:
            data = store.load_pdf(case_id)
        except ValueError:
            raise HTTPException(404)
        if data is None:
            raise HTTPException(404)
        audit.record(user.name, user.role, "view_pdf", case_id)
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": "inline"})

    @app.get("/cases/{case_id}/review", response_class=HTMLResponse)
    def review_page(case_id: str, request: Request, user: Annotated[User, Depends(need("reviewer", "admin"))]):
        report = report_or_404(case_id)
        review = store.load_json(case_id, "review")
        items = review["items"] if review else [
            {**m.model_dump(mode="json"), "decision": "pending"} for m in report.medications
        ]
        hits = rules.evaluate(report.model_copy(update={"medications": reviewed_meds(review, report)})) if review else report.rule_hits
        audit.record(user.name, user.role, "view_review", case_id)
        return templates.TemplateResponse(request, "review.html", {
            "user": user, "report": report, "items": items, "review": review, "hits": hits,
            "fields": FIELDS, "filename": status(case_id).get("filename", report.source_file),
        })

    @app.post("/cases/{case_id}/review")
    async def save_review(case_id: str, request: Request, user: Annotated[User, Depends(need("reviewer", "admin"))]):
        report = report_or_404(case_id)
        form = await request.form()
        n = int(form.get("count", 0))
        items, changed = [], 0
        original = {i: m.model_dump(mode="json") for i, m in enumerate(report.medications)}
        for i in range(n + 1):  # the last index is the blank "add a medication" row
            row = {f: (form.get(f"{f}_{i}") or "").strip() or None for f in FIELDS}
            decision = form.get(f"decision_{i}", "pending")
            if i == n:
                if not row["name"]:
                    continue
                decision = "added"
            try:
                row["page"] = int(row["page"]) if row["page"] else 1
            except ValueError:
                row["page"] = 1
            orig = original.get(i)
            if orig and decision == "accepted" and any((orig.get(f) or None) != row[f] for f in FIELDS):
                decision = "corrected"
            if decision in ("corrected", "added", "rejected"):
                changed += 1
            row.update(decision=decision, quote=(orig or {}).get("quote"), verification=(orig or {}).get("verification"))
            items.append(row)
        sign = form.get("action") == "sign_off"
        if sign and any(it["decision"] == "pending" for it in items):
            raise HTTPException(400, "Accept, correct or reject every row before signing off.")
        review = {"reviewer": user.name, "items": items, "comment": (form.get("comment") or "").strip(),
                  "signed_off": sign, "signed_at": None}
        if sign:
            from datetime import datetime, timezone

            review["signed_at"] = datetime.now(timezone.utc).isoformat()
        store.save_json(case_id, "review", review)
        audit.record(user.name, user.role, "sign_off" if sign else "save_review", case_id,
                     {"rows": len(items), "changed": changed})
        return RedirectResponse(f"/cases/{case_id}/review", status_code=303)

    @app.get("/cases/{case_id}/adjuster", response_class=HTMLResponse)
    def adjuster_page(case_id: str, request: Request, user: Annotated[User, Depends(need("adjuster", "reviewer", "admin"))]):
        report = report_or_404(case_id)
        review = store.load_json(case_id, "review")
        meds = reviewed_meds(review, report)
        reviewed = report.model_copy(update={"medications": meds})
        hits = rules.evaluate(reviewed)
        mme, counted, _ = rules.total_mme(meds)
        audit.record(user.name, user.role, "view_adjuster", case_id)
        return templates.TemplateResponse(request, "adjuster.html", {
            "user": user, "report": report, "meds": meds, "hits": hits, "review": review,
            "mme": mme if counted else None, "filename": status(case_id).get("filename", report.source_file),
            "flags": sum(h.severity == "flag" for h in hits), "reviews": sum(h.severity == "review" for h in hits),
        })

    @app.get("/cases/{case_id}/export.json")
    def export(case_id: str, user: Annotated[User, Depends(need("reviewer", "admin"))]):
        report = report_or_404(case_id)
        review = store.load_json(case_id, "review")
        audit.record(user.name, user.role, "export", case_id)
        return JSONResponse({"case_id": case_id, "signed_off": bool(review and review["signed_off"]),
                             "reviewer": review["reviewer"] if review else None,
                             "medications": [m.model_dump(mode="json") for m in reviewed_meds(review, report)]})

    @app.get("/audit", response_class=HTMLResponse)
    def audit_page(request: Request, user: Annotated[User, Depends(need("admin"))]):
        ok, bad = audit.verify_chain()
        return templates.TemplateResponse(request, "audit.html", {"user": user, "entries": audit.entries()[-500:][::-1], "ok": ok, "bad": bad})

    return app
