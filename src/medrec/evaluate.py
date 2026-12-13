"""Score extraction against a labelled set.

Two levels:
1. Medication level: did we find each labelled medication (recall) without inventing
   extra ones (precision)? Matching is by normalized drug name, then dose.
2. Field level: for each matched pair, is each field right? Fields are compared after
   normalizing (e.g. '10mg' == '10 mg', 'BID' == 'twice daily').

A labelled case is JSON: {"case_id": ..., "medications": [{name, dose, frequency, start_date,
prescriber, page}, ...]}. Predictions are CaseReport JSON from `medrec extract`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .normalize import dose_mg, drug_key, times_per_day
from .rules import RuleSet

FIELDS = ["dose", "frequency", "start_date", "prescriber", "page"]


def _norm_text(s) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(s).lower())) if s is not None else ""


def _prescriber_eq(a, b) -> bool:
    """Same prescriber if the surnames match: 'Dr. Ana Ruiz, MD' == 'A. Ruiz'."""
    drop = {"dr", "md", "do", "np", "pa", "c", "fnp", "rn", "mph", "phd"}
    wa = [w for w in _norm_text(a).split() if w not in drop and len(w) > 1]
    wb = [w for w in _norm_text(b).split() if w not in drop and len(w) > 1]
    if not wa or not wb:
        return not wa and not wb
    return wa[-1] == wb[-1]


def field_equal(name: str, gold, pred) -> bool:
    if gold in (None, "") and pred in (None, ""):
        return True
    if gold in (None, "") or pred in (None, ""):
        return False
    if name == "dose":
        g, p = dose_mg(gold), dose_mg(pred)
        return g == p if g is not None and p is not None else _norm_text(gold) == _norm_text(pred)
    if name == "frequency":
        g, p = times_per_day(gold), times_per_day(pred)
        if g is not None and p is not None and g != p:
            return False
        prn = lambda s: bool(re.search(r"\b(prn|as needed)\b", str(s).lower()))  # noqa: E731
        if prn(gold) != prn(pred):
            return False
        return g is not None and p is not None or _norm_text(gold) == _norm_text(pred)
    if name == "prescriber":
        return _prescriber_eq(gold, pred)
    if name == "page":
        # A label may list every page where the same entry appears; any of them counts.
        accepted = gold if isinstance(gold, list) else [gold]
        return int(pred) in {int(g) for g in accepted}
    return _norm_text(gold) == _norm_text(pred)


@dataclass
class CaseScore:
    case_id: str
    tp: int = 0
    fp: int = 0
    fn: int = 0
    field_correct: dict[str, int] = field(default_factory=lambda: {f: 0 for f in FIELDS})
    field_total: dict[str, int] = field(default_factory=lambda: {f: 0 for f in FIELDS})
    errors: list[dict] = field(default_factory=list)
    cost_usd: float = 0.0


def match(gold: list[dict], pred: list[dict], aliases: dict[str, str]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Greedy one-to-one match: same drug key, preferring same dose, then same page."""
    pairs, unmatched_pred = [], list(pred)
    unmatched_gold = []
    for g in gold:
        gk = drug_key(g["name"], aliases)
        candidates = [p for p in unmatched_pred if drug_key(p["name"], aliases) == gk]
        if not candidates:
            unmatched_gold.append(g)
            continue
        candidates.sort(
            key=lambda p: (
                not field_equal("dose", g.get("dose"), p.get("dose")),
                not field_equal("frequency", g.get("frequency"), p.get("frequency")),
                not field_equal("page", g.get("page"), p.get("page")),
            )
        )
        best = candidates[0]
        unmatched_pred.remove(best)
        pairs.append((g, best))
    return pairs, unmatched_gold, unmatched_pred


def score_case(gold_case: dict, pred_case: dict, rules: RuleSet | None = None) -> CaseScore:
    rules = rules or RuleSet.default()
    gold, pred = gold_case["medications"], pred_case["medications"]
    pairs, missed, extra = match(gold, pred, rules.aliases)
    s = CaseScore(case_id=gold_case["case_id"], tp=len(pairs), fn=len(missed), fp=len(extra))
    s.cost_usd = (pred_case.get("usage") or {}).get("cost_usd", 0.0)
    for g, p in pairs:
        for f in FIELDS:
            s.field_total[f] += 1
            if field_equal(f, g.get(f), p.get(f)):
                s.field_correct[f] += 1
            else:
                s.errors.append({"type": "wrong_field", "medication": g["name"], "field": f, "expected": g.get(f), "got": p.get(f)})
    s.errors += [{"type": "missed", "medication": g["name"], "page": g.get("page")} for g in missed]
    s.errors += [{"type": "extra", "medication": p["name"], "page": p.get("page")} for p in extra]
    return s


def summarize(scores: list[CaseScore]) -> dict:
    tp, fp, fn = (sum(getattr(s, a) for s in scores) for a in ("tp", "fp", "fn"))
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    fields = {}
    for f in FIELDS:
        tot = sum(s.field_total[f] for s in scores)
        fields[f] = round(sum(s.field_correct[f] for s in scores) / tot, 4) if tot else None
    all_fields_tot = sum(sum(s.field_total.values()) for s in scores)
    all_fields_ok = sum(sum(s.field_correct.values()) for s in scores)
    costs = [s.cost_usd for s in scores]
    return {
        "cases": len(scores),
        "medications": {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "tp": tp, "fp": fp, "fn": fn},
        "field_accuracy": fields,
        "all_fields_accuracy": round(all_fields_ok / all_fields_tot, 4) if all_fields_tot else None,
        "cost_usd": {"total": round(sum(costs), 4), "per_case": round(sum(costs) / len(costs), 4) if costs else 0.0},
        "errors": {s.case_id: s.errors for s in scores if s.errors},
    }


def evaluate_dirs(labels_dir: str | Path, preds_dir: str | Path) -> dict:
    labels_dir, preds_dir = Path(labels_dir), Path(preds_dir)
    rules = RuleSet.default()
    scores = []
    for label_file in sorted(labels_dir.glob("*.json")):
        gold = json.loads(label_file.read_text())
        pred_file = preds_dir / f"{gold['case_id']}.json"
        if not pred_file.exists():
            pred = {"case_id": gold["case_id"], "medications": []}
        else:
            pred = json.loads(pred_file.read_text())
        scores.append(score_case(gold, pred, rules))
    return summarize(scores)
