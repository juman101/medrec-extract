"""A small, readable rules engine for medication checks.

Rules live in YAML (see medication_rules.yaml) so a clinical team can read and change them
without touching code. Every hit names the rule, the medication and the page, so a reviewer
can go straight to the evidence. Rules only raise questions; they never approve or deny.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .normalize import daily_mg, drug_key
from .schema import CaseReport, CheckedMedication, RuleHit, Verification

INACTIVE = {"discontinued", "stopped", "inactive"}


class RuleSet:
    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.aliases: dict[str, str] = {k.lower(): v.lower() for k, v in (config.get("aliases") or {}).items()}
        self.classes: dict[str, set[str]] = {
            cls: {d.lower() for d in drugs} for cls, drugs in (config.get("drug_classes") or {}).items()
        }
        self.mme: dict[str, float] = {k.lower(): float(v) for k, v in (config.get("mme_factors") or {}).items()}
        self.rules: list[dict[str, Any]] = config.get("rules") or []

    @classmethod
    def load(cls, path: str | Path) -> "RuleSet":
        return cls(yaml.safe_load(Path(path).read_text()))

    @classmethod
    def default(cls) -> "RuleSet":
        text = resources.files("medrec").joinpath("medication_rules.yaml").read_text()
        return cls(yaml.safe_load(text))

    # --- helpers -------------------------------------------------------------------------

    def key(self, med: CheckedMedication) -> str:
        return drug_key(med.name, self.aliases)

    def class_of(self, key: str) -> set[str]:
        return {c for c, drugs in self.classes.items() if key in drugs}

    @staticmethod
    def active(meds: list[CheckedMedication]) -> list[CheckedMedication]:
        return [m for m in meds if (m.status or "").lower() not in INACTIVE]

    def _unique_active(self, meds: list[CheckedMedication]) -> dict[str, CheckedMedication]:
        """One entry per drug, keeping the highest daily dose when a drug is listed twice."""
        out: dict[str, CheckedMedication] = {}
        for m in self.active(meds):
            k = self.key(m)
            if k not in out or (daily_mg(m.dose, m.frequency) or 0) > (daily_mg(out[k].dose, out[k].frequency) or 0):
                out[k] = m
        return out

    # --- evaluation ----------------------------------------------------------------------

    def evaluate(self, report: CaseReport) -> list[RuleHit]:
        hits: list[RuleHit] = []
        for rule in self.rules:
            fn = getattr(self, f"_rule_{rule['type']}", None)
            if fn is None:
                raise ValueError(f"Unknown rule type {rule['type']!r} in rule {rule.get('id')}")
            hits.extend(fn(rule, report.medications))
        return hits

    def _hit(self, rule: dict, med: CheckedMedication | None, extra: str = "") -> RuleHit:
        msg = rule["message"] + (f" {extra}" if extra else "")
        return RuleHit(
            rule_id=rule["id"],
            severity=rule.get("severity", "review"),
            medication=med.name if med else None,
            message=msg,
            page=med.page if med else None,
        )

    def _rule_unverified_citation(self, rule, meds):
        return [
            self._hit(rule, m, f"({m.verification.value.replace('_', ' ')})")
            for m in meds
            if m.verification != Verification.VERIFIED
        ]

    def _rule_missing_field(self, rule, meds):
        out = []
        for m in self.active(meds):
            missing = [f for f in rule["fields"] if not getattr(m, f)]
            if missing:
                out.append(self._hit(rule, m, f"Missing: {', '.join(missing)}."))
        return out

    def _rule_max_daily_dose(self, rule, meds):
        out = []
        target = rule["drug"].lower()
        for k, m in self._unique_active(meds).items():
            if k != target:
                continue
            mg = daily_mg(m.dose, m.frequency)
            if mg is not None and mg > rule["max_mg_per_day"]:
                out.append(self._hit(rule, m, f"Computed {mg:g} mg/day from '{m.dose}', '{m.frequency}'."))
        return out

    def total_mme(self, meds: list[CheckedMedication]) -> tuple[float, list[CheckedMedication], list[CheckedMedication]]:
        """Total MME/day across active opioids, plus the meds counted and the opioids that couldn't be."""
        total, counted, unparsed = 0.0, [], []
        for k, m in self._unique_active(meds).items():
            if "opioid" not in self.class_of(k):
                continue
            factor = self.mme.get(k)
            mg = daily_mg(m.dose, m.frequency)
            if factor is None or mg is None:
                unparsed.append(m)
                continue
            total += mg * factor
            counted.append(m)
        return total, counted, unparsed

    def _rule_opioid_mme(self, rule, meds):
        total, counted, unparsed = self.total_mme(meds)
        lo, hi = rule.get("min_mme", 0), rule.get("max_mme")
        if counted and total >= lo and (hi is None or total < hi):
            names = ", ".join(m.name for m in counted)
            note = f" Not counted (dose unclear): {', '.join(m.name for m in unparsed)}." if unparsed else ""
            hit = self._hit(rule, counted[0], f"Computed {total:g} MME/day from {names}.{note}")
            hit.medication = names
            return [hit]
        return []

    def _rule_duplicate_class(self, rule, meds):
        cls = rule["drug_class"]
        members = [m for k, m in self._unique_active(meds).items() if cls in self.class_of(k)]
        if len(members) > 1:
            hit = self._hit(rule, members[0], f"({', '.join(m.name for m in members)})")
            hit.medication = ", ".join(m.name for m in members)
            return [hit]
        return []

    def _rule_combination(self, rule, meds):
        uniq = self._unique_active(meds)
        groups = []
        for cls in rule["classes"]:
            found = [m for k, m in uniq.items() if cls in self.class_of(k)]
            if not found:
                return []
            groups.append(found)
        names = ", ".join(m.name for g in groups for m in g)
        hit = self._hit(rule, groups[0][0], f"({names})")
        hit.medication = names
        return [hit]
