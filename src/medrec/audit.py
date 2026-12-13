"""Append-only audit log with a hash chain.

Each line is JSON with the previous line's hash, so editing or deleting a past entry breaks
the chain and `verify_chain` reports where. Entries hold who, what, when and which case:
never record contents (no medication names, no patient details) in the log itself.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()
GENESIS = "0" * 64


def _hash(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = None
        with self.path.open() as f:
            for line in f:
                if line.strip():
                    last = line
        return json.loads(last)["hash"] if last else GENESIS

    def record(self, actor: str, role: str, action: str, case_id: str | None = None, detail: dict | None = None) -> dict:
        with _lock:
            entry = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "actor": actor,
                "role": role,
                "action": action,
                "case_id": case_id,
                "detail": detail or {},
                "prev": self._last_hash(),
            }
            entry["hash"] = _hash(entry)
            with self.path.open("a") as f:
                f.write(json.dumps(entry) + "\n")
            return entry

    def entries(self, case_id: str | None = None) -> list[dict]:
        if not self.path.exists():
            return []
        out = [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()]
        return [e for e in out if case_id is None or e.get("case_id") == case_id]

    def verify_chain(self) -> tuple[bool, int | None]:
        """(True, None) if intact, else (False, line number of the first bad entry)."""
        prev = GENESIS
        for i, e in enumerate(self.entries(), start=1):
            body = {k: v for k, v in e.items() if k != "hash"}
            if e.get("prev") != prev or _hash(body) != e.get("hash"):
                return False, i
            prev = e["hash"]
        return True, None
