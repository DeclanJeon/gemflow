"""Classify Flow Music app state from app-owned visible text and the URL."""

from __future__ import annotations

import tomllib
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path

from gemflow.domain import AuthRequired, Blocked, ContentRefused, Outcome, QuotaExhausted, Transient

SELECTORS = Path(__file__).with_name("selectors.toml")
CAPACITY_COOLDOWN_MIN = 15
QUOTA_COOLDOWN_HOURS = 5


@cache
def config() -> dict:
    return tomllib.loads(SELECTORS.read_text())


def classify(text: str, url: str, now: datetime) -> Outcome | None:
    now = now.astimezone() if now.tzinfo is None else now
    st = config()["states"]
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
        # Flow Music credits normally top up daily; without a reliable reset clock use the shared quota horizon.
        return QuotaExhausted(text.strip()[:200], now + timedelta(hours=QUOTA_COOLDOWN_HOURS))
    if any(p.lower() in low for p in st["refused"]):
        return ContentRefused(text.strip()[:200])
    if any(p.lower() in low for p in st["error"]):
        return Transient(text.strip()[:200])
    return None
