"""Cost estimates for metered (AI Studio) calls. Reference values, not caps.

Defaults from ai.google.dev pricing (checked 2026-12-02); override in
``<config_dir>/pricing.toml`` as ``["model-id"] low=.. high=.. per="request|count|second"``.
"""

from __future__ import annotations

import tomllib

from gemflow import paths
from gemflow.domain import Estimate, GenRequest

# per: request -> flat; count -> x req.count; second -> x duration (default 10s)
DEFAULTS: dict[str, dict] = {
    "lyria-3.5": {"low": 0.08, "high": 0.08, "per": "request"},
    "lyria-3-pro-preview": {"low": 0.08, "high": 0.08, "per": "request"},
    "lyria-3-clip-preview": {"low": 0.04, "high": 0.04, "per": "request"},
    "gemini-nano-banana-2.1": {"low": 0.067, "high": 0.151, "per": "count"},
    "gemini-3.1-flash-image": {"low": 0.067, "high": 0.151, "per": "count"},
    "gemini-3-pro-image": {"low": 0.134, "high": 0.24, "per": "count"},
    "gemini-omni-1.2-flash": {"low": 0.023, "high": 0.07, "per": "second"},
}
DEFAULT_VIDEO_SECONDS = 10


def _table() -> dict[str, dict]:
    t = {k: dict(v) for k, v in DEFAULTS.items()}
    p = paths.config_dir() / "pricing.toml"
    if p.is_file():
        for model, v in tomllib.loads(p.read_text()).items():
            t.setdefault(model, {"per": "request"}).update(v)
    return t


def estimate(model: str, req: GenRequest) -> Estimate:
    row = _table().get(model)
    if row is None:
        return Estimate(0.0, 0.0, model, note="가격 정보 없음 (pricing.toml에 추가 필요)")
    per = row.get("per", "request")
    mult = 1.0
    if per == "count":
        mult = max(1, req.count)
    elif per == "second":
        mult = req.duration or DEFAULT_VIDEO_SECONDS
    note = {"request": "곡/요청당", "count": f"{int(mult)}개 기준", "second": f"{int(mult)}초 기준"}[per]
    return Estimate(round(row["low"] * mult, 4), round(row["high"] * mult, 4), model, note)
