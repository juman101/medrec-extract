import json

import pytest
from cryptography.fernet import InvalidToken

from medrec.audit import AuditLog
from medrec.auth import Users, check_password, hash_password
from medrec.store import Store, new_key


def test_store_encrypts_at_rest(tmp_path):
    store = Store(tmp_path, new_key())
    store.save_pdf("c_1", b"%PDF-1.4 secret")
    raw = (tmp_path / "c_1" / "source.pdf").read_bytes()
    assert b"secret" not in raw
    assert store.load_pdf("c_1") == b"%PDF-1.4 secret"
    with pytest.raises(InvalidToken):
        Store(tmp_path, new_key()).load_pdf("c_1")


def test_store_rejects_path_tricks(tmp_path):
    store = Store(tmp_path, new_key())
    with pytest.raises(ValueError):
        store.load_pdf("../etc")


def test_passwords():
    h = hash_password("correct horse battery")
    assert check_password("correct horse battery", h)
    assert not check_password("wrong", h)


def test_users(tmp_path):
    users = Users(tmp_path / "u.json")
    with pytest.raises(ValueError):
        users.add("a", "short", "reviewer")
    users.add("nina", "a-long-password-1", "reviewer")
    assert users.authenticate("nina", "a-long-password-1") == "reviewer"
    assert users.authenticate("nina", "nope") is None
    assert users.authenticate("ghost", "a-long-password-1") is None


def test_audit_chain_detects_tampering(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    log.record("nina", "reviewer", "view_pdf", "c_1")
    log.record("nina", "reviewer", "sign_off", "c_1")
    log.record("sam", "adjuster", "view_adjuster", "c_1")
    assert log.verify_chain() == (True, None)
    lines = log.path.read_text().splitlines()
    e = json.loads(lines[1])
    e["actor"] = "someone-else"
    lines[1] = json.dumps(e)
    log.path.write_text("\n".join(lines) + "\n")
    assert log.verify_chain() == (False, 2)
