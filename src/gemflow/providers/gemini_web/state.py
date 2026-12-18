"""Classify what Gemini web is telling us, from response/dialog text and the URL."""

from __future__ import annotations

import re
import tomllib
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

from gemflow.domain import AuthRequired, Blocked, ContentRefused, Outcome, QuotaExhausted, Transient

SELECTORS = Path(__file__).with_name("selectors.toml")
CAPACITY_COOLDOWN_MIN = 15


@cache
def config() -> dict:
    return tomllib.loads(SELECTORS.read_text())


_KO = re.compile(r"(오전|오후)\s*(\d{1,2}):(\d{2})")
_EN = re.compile(r"(\d{1,2}):(\d{2})\s*([AaPp][Mm])")


def parse_reset(text: str, now: datetime) -> datetime | None:
    hour = minute = None
    if m := _KO.search(text):
        hour, minute = int(m.group(2)) % 12 + (12 if m.group(1) == "오후" else 0), int(m.group(3))
    elif m := _EN.search(text):
        hour, minute = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0), int(m.group(2))
    if hour is None:
        return None
    t = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


def classify(text: str, url: str, now: datetime, states: dict | None = None) -> Outcome | None:
    """``now`` should be timezone-aware local time; a naive value is treated as local. ``states`` overrides the
    Gemini phrase lists (the Flow surface passes its own)."""
    now = now.astimezone() if now.tzinfo is None else now
    st = states or config()["states"]
    if any(u in url for u in st["blocked_urls"]):
        return Blocked(f"Google 차단 페이지: {url[:120]}")
    if "accounts.google.com" in url or "/signin" in url:
        return AuthRequired("Google 로그인 화면")
    low = (text or "").lower()
    if any(p.lower() in low for p in st["capacity"]):
        return QuotaExhausted(text.strip()[:200], now + timedelta(minutes=CAPACITY_COOLDOWN_MIN))
    if any(p.lower() in low for p in st["blocked"]):
        return Blocked(text.strip()[:200])
    if any(p.lower() in low for p in st["quota"]):
        return QuotaExhausted(text.strip()[:200], parse_reset(text, now))
    if any(p.lower() in low for p in st["refused"]):
        return ContentRefused(text.strip()[:200])
    if any(p.lower() in low for p in st["error"]):
        return Transient(text.strip()[:200])
    return None
