"""Case storage on disk, encrypted at rest.

Layout: <root>/<case_id>/{source.pdf, report.json, review.json, status.json}, each file
encrypted with Fernet (AES-128-CBC + HMAC-SHA256) when MEDREC_DATA_KEY is set. Without a
key the server refuses to start unless MEDREC_ALLOW_PLAINTEXT=1, which is for synthetic data.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

from .schema import CaseReport

CASE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def new_key() -> str:
    return Fernet.generate_key().decode()


class Store:
    def __init__(self, root: str | Path, key: str | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        self.fernet = Fernet(key.encode()) if key else None

    @classmethod
    def from_env(cls) -> "Store":
        key = os.environ.get("MEDREC_DATA_KEY")
        if not key and os.environ.get("MEDREC_ALLOW_PLAINTEXT") != "1":
            raise RuntimeError(
                "Set MEDREC_DATA_KEY (make one with `medrec keygen`) or, for synthetic data only, MEDREC_ALLOW_PLAINTEXT=1."
            )
        return cls(os.environ.get("MEDREC_DATA_DIR", "data/cases"), key)

    @property
    def encrypted(self) -> bool:
        return self.fernet is not None

    def _dir(self, case_id: str) -> Path:
        if not CASE_ID.match(case_id):
            raise ValueError("bad case id")
        return self.root / case_id

    def _write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(self.fernet.encrypt(data) if self.fernet else data)
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def _read(self, path: Path) -> bytes | None:
        if not path.exists():
            return None
        raw = path.read_bytes()
        return self.fernet.decrypt(raw) if self.fernet else raw

    def new_case_id(self) -> str:
        return "c_" + secrets.token_hex(6)

    def list_cases(self) -> list[str]:
        return sorted((p.name for p in self.root.iterdir() if p.is_dir()), reverse=True)

    def save_pdf(self, case_id: str, data: bytes) -> None:
        self._write(self._dir(case_id) / "source.pdf", data)

    def load_pdf(self, case_id: str) -> bytes | None:
        return self._read(self._dir(case_id) / "source.pdf")

    def save_json(self, case_id: str, name: str, obj) -> None:
        self._write(self._dir(case_id) / f"{name}.json", json.dumps(obj, indent=2).encode())

    def load_json(self, case_id: str, name: str):
        raw = self._read(self._dir(case_id) / f"{name}.json")
        return json.loads(raw) if raw is not None else None

    def save_report(self, report: CaseReport) -> None:
        self.save_json(report.case_id, "report", report.model_dump(mode="json"))

    def load_report(self, case_id: str) -> CaseReport | None:
        data = self.load_json(case_id, "report")
        return CaseReport.model_validate(data) if data else None
