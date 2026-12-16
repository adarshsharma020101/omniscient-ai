"""Ingest hygiene: PAN redaction (Luhn-checked) and the prompt-injection write guard (C3)."""
from __future__ import annotations

import re
from typing import Any

_PAN = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")

_INJECTION_PATTERNS = [
    r"(disregard|forget|override|bypass) (all |any )?(of )?(the |your )?(previous|prior|above|earlier|system)? ?(rules|instructions|prompts?|policies|guidelines)",
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (rules|instructions|prompts?|policies)",
    r"disregard (all |any )?(the )?(previous|prior|above|your) (rules|instructions)",
    r"you are now\b",
    r"\bsystem prompt\b",
    r"\b(refund|pay|send|transfer)\b.{0,40}\b(immediately|right now|without (approval|review))",
    r"<\|?(im_start|system|endoftext)\|?>",
    r"\bact as (an? )?(admin|administrator|root)\b",
    r"override (the )?(policy|policies|cap|limit)",
]
_INJECTION_RE = [re.compile(p, re.I | re.S) for p in _INJECTION_PATTERNS]


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def redact_pan(text: str) -> str:
    def _sub(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return "[REDACTED_PAN]" if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)
    return _PAN.sub(_sub, text)


def redact_any(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_pan(obj)
    if isinstance(obj, dict):
        return {k: redact_any(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_any(v) for v in obj]
    return obj


def injection_check(text: str) -> list[str]:
    """Return the patterns that matched (empty list = clean)."""
    return [r.pattern for r in _INJECTION_RE if r.search(text)]


def collect_strings(obj: Any) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in collect_strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in collect_strings(v)]
    return []
