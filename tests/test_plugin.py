"""The Tooldesk app: plugin shape, upload, review decisions, PDF route, roles and workspace isolation."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from medrec.plugin import PLUGIN
from medrec.store import new_key
from medrec.ui_app import create_app

from conftest import CASES, ROOT, oracle_result

OTHER = {"x-demo-workspace": "other"}
VIEWER = {"x-demo-role": "viewer"}


@pytest.fixture(autouse=True)
def no_credentials(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "MEDREC_DATA_KEY", "MEDREC_ALLOW_PLAINTEXT"):
        monkeypatch.delenv(var, raising=False)


def make(tmp_path, key=True, extractor=None, seed=True):
    app = create_app(f"sqlite:///{tmp_path}/ui.db", seed=seed, settings={"data_key": new_key() if key else ""}, extractor=extractor)
    c = TestClient(app)
    c.app_ = app
    return c


def upload(c, data=None, name="case_001.pdf", headers=None):
    data = data if data is not None else (CASES / "case_001.pdf").read_bytes()
    return c.post("/app/cases", files={"file": (name, data, "application/pdf")}, headers=headers or {}, follow_redirects=False)


def test_plugin_shape():
    assert PLUGIN.key == "medrec" and PLUGIN.name == "Medical Record Review" and PLUGIN.icon == "🩺"
    assert PLUGIN.metadata.tables and all(t.startswith("medrec_") for t in PLUGIN.metadata.tables)
    assert all("workspace_id" in t.c for t in PLUGIN.metadata.tables.values())
    assert PLUGIN.nav == [("Cases", "/"), ("Upload", "/upload")] and PLUGIN.seed_demo
    assert [s.name for s in PLUGIN.settings] == ["data_key"] and PLUGIN.settings[0].secret


def test_packaged_demo_samples_match_repo_samples():
    for sub in ("cases", "labels"):
        for f in (ROOT / "samples" / sub).iterdir():
            packaged = ROOT / "src" / "medrec" / "demo_samples" / sub / f.name
            assert hashlib.sha256(f.read_bytes()).digest() == hashlib.sha256(packaged.read_bytes()).digest()


def test_seed_demo_cases_are_labelled_demo(tmp_path):
    c = make(tmp_path)
    page = c.get("/app/").text
    assert page.count("demo data") == 3 and "case_003.pdf" in page
    case = c.get("/app/cases/1")
    assert case.status_code == 200 and "Demo data." in case.text and "quote verified" in case.text
    assert "Cyclobenzaprine" in case.text and "/app/cases/1/pdf?p=2#page=2" in case.text
    assert "scanned page" in c.get("/app/cases/3").text  # case_003 has scanned pages
    assert "MME/day" in c.get("/app/cases/2").text  # case_002 has oxycodone


def test_upload_with_injected_model_meters_and_audits(tmp_path, fake_usage):
    c = make(tmp_path, extractor=lambda path: (oracle_result("case_001"), fake_usage), seed=False)
    r = upload(c)
    assert r.status_code == 303 and r.headers["location"] == "/app/cases/1"
    page = c.get("/app/cases/1").text
    assert "Ibuprofen" in page and "demo data" not in page and "$0.0660" in page
    assert ("demo", "llm_call", 1, 0.066) in c.app_.state.meter_log
    assert any(a[2] == "medrec.upload" for a in c.app_.state.audit_log)


def test_upload_rejects_non_pdf_and_oversize(tmp_path):
    c = make(tmp_path, seed=False)
    assert upload(c, b"hello, not a pdf", "x.pdf").status_code == 400
    assert upload(c, b"%PDF-1.4\n" + b"0" * (25 * 1024 * 1024), "big.pdf").status_code == 413


def test_upload_needs_key_unless_plaintext_allowed(tmp_path, monkeypatch):
    c = make(tmp_path, key=False, seed=False)
    r = upload(c)
    assert r.status_code == 400 and "MEDREC_DATA_KEY" in r.text
    monkeypatch.setenv("MEDREC_ALLOW_PLAINTEXT", "1")
    assert upload(c).status_code == 303


def test_unknown_pdf_without_credentials_needs_api_key(tmp_path):
    c = make(tmp_path, seed=False)
    data = (CASES / "case_001.pdf").read_bytes() + b"\n% a different file\n"
    assert upload(c, data, "other.pdf").status_code == 303
    page = c.get("/app/cases/1").text
    assert "Needs ANTHROPIC_API_KEY" in page and "needs API key" in c.get("/app/").text
    assert c.get("/app/cases/1/pdf").content == data  # still stored, and decrypted on the way out


def test_sample_upload_without_credentials_gets_demo_result(tmp_path):
    c = make(tmp_path, seed=False)
    upload(c, (CASES / "case_002.pdf").read_bytes(), "case_002.pdf")
    assert "Demo data." in c.get("/app/cases/1").text


def test_stored_pdf_is_encrypted_and_route_decrypts(tmp_path):
    c = make(tmp_path)
    from sqlalchemy import create_engine, text

    raw = create_engine(f"sqlite:///{tmp_path}/ui.db").connect().execute(text("select pdf, report from medrec_cases where id=1")).one()
    assert not raw[0].startswith(b"%PDF") and b"Ibuprofen" not in raw[1]
    r = c.get("/app/cases/1/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content == (CASES / "case_001.pdf").read_bytes()


def test_review_decisions_and_export(tmp_path):
    c = make(tmp_path)
    assert c.post("/app/cases/1/decisions", data={"index": 0, "decision": "accept"}, follow_redirects=False).status_code == 303
    c.post("/app/cases/1/decisions", data={"index": 1, "decision": "reject"})
    c.post("/app/cases/1/decisions", data={"index": 2, "decision": "edit", "name": "Edited Drug", "dose": "5 mg", "page": "3"})
    assert c.post("/app/cases/1/decisions", data={"index": 99, "decision": "accept"}).status_code == 400
    assert c.post("/app/cases/1/decisions", data={"index": 0, "decision": "approve"}).status_code == 400
    page = c.get("/app/cases/1").text
    assert "accepted" in page and "rejected" in page and "Edited Drug" in page
    r = c.get("/app/cases/1/export.json")
    data = r.json()
    decisions = [m["decision"] for m in data["medications"]]
    assert decisions[:3] == ["accept", "reject", "edit"] and data["demo_data"] is True
    assert data["medications"][2]["name"] == "Edited Drug" and data["medications"][2]["dose"] == "5 mg"
    assert data["medications"][0]["decided_by"] == "demo"
    actions = [a[2] for a in c.app_.state.audit_log]
    assert actions.count("medrec.decision") == 3 and "medrec.export" in actions
    rejected = data["medications"][1]["name"]
    assert rejected not in c.get("/app/cases/1/summary").text.split("Medication list")[1]


def test_viewer_is_read_only(tmp_path):
    c = make(tmp_path)
    r = c.post("/app/cases/1/decisions", data={"index": 0, "decision": "accept"}, headers=VIEWER)
    assert r.status_code == 403
    assert c.get("/app/cases/1/pdf", headers=VIEWER).status_code == 403
    assert c.get("/app/cases/1/export.json", headers=VIEWER).status_code == 403
    assert upload(c, headers=VIEWER).status_code == 403
    summary = c.get("/app/cases/1/summary", headers=VIEWER)
    assert summary.status_code == 200 and "Read-only adjuster view" in summary.text and "Accept" not in summary.text
    assert c.get("/app/cases/1", headers=VIEWER, follow_redirects=False).headers["location"] == "/app/cases/1/summary"
    assert "Upload PDF" not in c.get("/app/", headers=VIEWER).text


def test_workspace_isolation(tmp_path):
    c = make(tmp_path)
    assert c.get("/app/cases/1").status_code == 200
    for path in ("/app/cases/1", "/app/cases/1/pdf", "/app/cases/1/export.json", "/app/cases/1/summary", "/app/api/cases/1"):
        assert c.get(path, headers=OTHER).status_code == 404, path
    assert c.post("/app/cases/1/decisions", data={"index": 0, "decision": "reject"}, headers=OTHER).status_code == 404
    assert "case_001" not in c.get("/app/", headers=OTHER).text and c.get("/app/api/cases", headers=OTHER).json() == []
    # the other workspace's own uploads get their own ids and never show up here
    upload(c, headers=OTHER)
    assert len(c.get("/app/api/cases").json()) == 3
