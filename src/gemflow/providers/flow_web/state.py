"""Flow web (flow.google.com) selectors and text classification."""

from __future__ import annotations

import tomllib
from datetime import datetime
from functools import cache
from pathlib import Path

from gemflow.domain import Outcome
from gemflow.providers.gemini_web.state import classify as _classify

SELECTORS = Path(__file__).with_name("selectors.toml")


@cache
def config() -> dict:
    return tomllib.loads(SELECTORS.read_text())


def classify(text: str, url: str, now: datetime) -> Outcome | None:
    return _classify(text, url, now, states=config()["states"])
