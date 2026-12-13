"""Turn free-text drug names, doses and frequencies into numbers the rules can use.

Anything that can't be parsed returns None, and the rules skip it rather than guess.
"""

from __future__ import annotations

import re

_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}

_FREQ_ABBR = {
    "qd": 1, "daily": 1, "once daily": 1, "once a day": 1, "every day": 1, "qam": 1, "qpm": 1,
    "qhs": 1, "at bedtime": 1, "nightly": 1, "every morning": 1, "every evening": 1,
    "bid": 2, "twice daily": 2, "twice a day": 2,
    "tid": 3, "three times daily": 3, "three times a day": 3,
    "qid": 4, "four times daily": 4, "four times a day": 4,
}


def drug_key(name: str, aliases: dict[str, str] | None = None) -> str:
    """Lowercase generic-ish key: 'Norco 10/325' -> 'hydrocodone' (with aliases), 'Ibuprofen' -> 'ibuprofen'."""
    words = re.findall(r"[a-z]+", name.lower())
    aliases = aliases or {}
    for w in words:
        if w in aliases:
            return aliases[w]
    for w in words:
        if w not in {"tab", "tablet", "tablets", "cap", "capsule", "capsules", "er", "sr", "xr", "ir", "hcl", "mg"}:
            return w
    return words[0] if words else name.lower()


def dose_mg(dose: str | None) -> float | None:
    """First strength in mg. '5 mg/325 mg' -> 5, '10-325 mg' -> 10, '0.5 g' -> 500, '2 x 200 mg' -> 400."""
    if not dose:
        return None
    s = dose.lower().replace(",", "")
    mult = 1.0
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(?:x|×|tabs?|tablets?|caps?|capsules?)\s*(?:of\s*)?", s)
    if m and re.search(r"(mg|mcg|g)\b", s[m.end():]):
        mult = float(m.group(1))
        s = s[m.end():]
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:[-/]\s*\d+(?:\.\d+)?\s*)?(mcg|mg|g)\b", s)
    if not m:
        return None
    value, unit = float(m.group(1)), m.group(2)
    if unit == "g":
        value *= 1000
    elif unit == "mcg":
        value /= 1000
    return value * mult


def times_per_day(freq: str | None) -> float | None:
    """Maximum administrations per day. 'every 6 hours as needed' -> 4, 'BID' -> 2, 'q4-6h' -> 6."""
    if not freq:
        return None
    s = freq.lower().replace(".", "")
    m = re.search(r"(?:every|q)\s*(\d+)\s*(?:-|to)\s*(\d+)\s*(?:h|hr|hrs|hours?)\b", s)
    if m:
        return 24 / min(int(m.group(1)), int(m.group(2)))
    m = re.search(r"(?:every|q)\s*(\d+)\s*(?:h|hr|hrs|hours?)\b", s)
    if m:
        return 24 / int(m.group(1))
    m = re.search(r"(\d+|one|two|three|four|five|six)\s*times\s*(?:a|per)?\s*day", s)
    if m:
        g = m.group(1)
        return float(_WORD_NUM.get(g, g))
    for phrase, n in sorted(_FREQ_ABBR.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(phrase)}\b", s):
            return float(n)
    return None


def daily_mg(dose: str | None, freq: str | None) -> float | None:
    d, t = dose_mg(dose), times_per_day(freq)
    if d is None or t is None:
        return None
    return d * t
