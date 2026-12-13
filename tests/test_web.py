import base64

import pytest
from fastapi.testclient import TestClient

from medrec.audit import AuditLog
from medrec.auth import Users
from medrec.store import Store, new_key
from medrec.web import create_app

from conftest import CASES, oracle_result

PW = "test-password-123"


def auth(user):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{PW}".encode()).decode()}


@pytest.fixture
def client(tmp_path, fake_usage):
    users = Users(tmp_path / "users.json")
    for name, role in [("rita", "reviewer"), ("adam", "adjuster"), ("root", "admin")]:
        users.add(name, PW, role)
    audit = AuditLog(tmp_path / "audit.jsonl")
    app = create_app(Store(tmp_path / "cases", new_key()), users, audit,
                     extractor=lambda path: (oracle_result("case_001"), fake_usage))
    c = TestClient(app)
    c.audit = audit
    return c


def upload(client):
    r = client.post("/cases", headers=auth("rita"), follow_redirects=False,
                    files={"file": ("case_001.pdf", (CASES / "case_001.pdf").read_bytes(), "application/pdf")})
    assert r.status_code == 303
    page = client.get("/", headers=auth("rita")).text
    return page.split("<code>")[1].split("</code>")[0]


def test_requires_login(client):
    assert client.get("/").status_code == 401
    assert client.get("/", headers={"Authorization": "Basic " + base64.b64encode(b"rita:wrong").decode()}).status_code == 401


def test_full_review_flow(client):
    cid = upload(client)
    # Adjuster can see the summary but not the PDF or the review screen.
    assert client.get(f"/cases/{cid}/adjuster", headers=auth("adam")).status_code == 200
    assert client.get(f"/cases/{cid}/pdf", headers=auth("adam")).status_code == 403
    assert client.get(f"/cases/{cid}/review", headers=auth("adam")).status_code == 403
    assert client.post("/cases", headers=auth("adam"), files={"file": ("x.pdf", b"%PDF", "application/pdf")}).status_code == 403

    r = client.get(f"/cases/{cid}/review", headers=auth("rita"))
    assert r.status_code == 200 and "Cyclobenzaprine" in r.text and "verified" in r.text
    assert client.get(f"/cases/{cid}/pdf", headers=auth("rita")).content.startswith(b"%PDF")

    # Sign-off is refused while rows are pending.
    form = {"count": "3", "action": "sign_off"}
    assert client.post(f"/cases/{cid}/review", headers=auth("rita"), data=form).status_code == 400

    # Accept ibuprofen with a corrected dose, accept cyclobenzaprine, reject tramadol, add one.
    form = {"count": "3", "action": "sign_off", "comment": "checked"}
    rows = [("Ibuprofen", "600 mg", "accepted"), ("Cyclobenzaprine", "10 mg", "accepted"), ("Tramadol", "50 mg", "rejected")]
    for i, (name, dose, decision) in enumerate(rows):
        form.update({f"name_{i}": name, f"dose_{i}": dose, f"frequency_{i}": "three times daily",
                     f"page_{i}": "2", f"decision_{i}": decision, f"prescriber_{i}": "Priya Raman, MD"})
    form.update({"name_3": "Lidocaine patch", "dose_3": "5%", "page_3": "3"})
    r = client.post(f"/cases/{cid}/review", headers=auth("rita"), data=form, follow_redirects=False)
    assert r.status_code == 303

    out = client.get(f"/cases/{cid}/export.json", headers=auth("rita")).json()
    assert out["signed_off"] and out["reviewer"] == "rita"
    names = {m["name"]: m for m in out["medications"]}
    assert set(names) == {"Ibuprofen", "Cyclobenzaprine", "Lidocaine patch"}
    assert names["Ibuprofen"]["dose"] == "600 mg"

    page = client.get(f"/cases/{cid}/adjuster", headers=auth("adam")).text
    assert "signed off" in page and "Tramadol" not in page

    actions = [e["action"] for e in client.audit.entries(cid)]
    assert {"upload", "extraction_done", "view_pdf", "sign_off", "view_adjuster"} <= set(actions)
    assert client.audit.verify_chain() == (True, None)
    # The audit log never holds medication names.
    assert "Ibuprofen" not in client.audit.path.read_text()


def test_rejects_non_pdf(client):
    r = client.post("/cases", headers=auth("rita"), files={"file": ("x.pdf", b"hello", "application/pdf")})
    assert r.status_code == 400
