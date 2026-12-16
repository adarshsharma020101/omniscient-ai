"""Scrub exported text before it can enter a training set. Order matters: redact first, then drop what cannot be made safe."""
from __future__ import annotations

import re

from manthan_api.connect.guard import injection_check, redact_pan

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)")
_SECRET = re.compile(r"\b(?:sk|pk|rk|xox[abp]|ghp|AKIA)[-_A-Za-z0-9]{12,}\b")


def scrub_text(text: str) -> str | None:
    """Return scrubbed text, or None when the record must be dropped (instruction-like text never trains a model)."""
    if injection_check(text):
        return None
    t = redact_pan(text)
    t = _EMAIL.sub("<EMAIL>", t)
    t = _SECRET.sub("<SECRET>", t)
    t = _PHONE.sub("<PHONE>", t)
    return t


def scrub_record(rec: dict, text_fields: tuple[str, ...] = ("brief", "text")) -> dict | None:
    out = dict(rec)
    for f in text_fields:
        if f in out and isinstance(out[f], str):
            s = scrub_text(out[f])
            if s is None:
                return None
            out[f] = s
    return out
