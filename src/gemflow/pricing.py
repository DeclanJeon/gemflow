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
    "gemini-nano-banana-2.1": {"low": 0.0336, "high": 0.113, "per": "count",
                               "tokens": {"in": 1.5, "text": 7.5, "image": 30.0}},
    "gemini-nano-banana-3": {"low": 0.0336, "high": 0.113, "per": "count",
                             "tokens": {"in": 1.5, "text": 7.5, "image": 30.0}},
    "gemini-3.1-flash-image": {"low": 0.067, "high": 0.151, "per": "count",
                               "tokens": {"in": 0.5, "text": 3.0, "image": 60.0}},
    "gemini-3-pro-image": {"low": 0.134, "high": 0.24, "per": "count",
                           "tokens": {"in": 2.0, "text": 12.0, "image": 120.0}},
    "gemini-omni-1.2-flash": {"low": 0.023, "high": 0.07, "per": "second",
                              "tokens": {"in": 1.5, "text": 9.0, "video": 12.0}},
}
DEFAULT_VIDEO_SECONDS = 10


def _table() -> dict[str, dict]:
    t = {k: dict(v) for k, v in DEFAULTS.items()}
    p = paths.config_dir() / "pricing.toml"
    if p.is_file():
        for model, v in tomllib.loads(p.read_text()).items():
            t.setdefault(model, {"per": "request"}).update(v)
    return t


def actual_cost(model: str, usage: dict | None) -> float | None:
    """USD from the API's usage block (per 1M-token rates), flat price for per-request models.

    ``None`` when we cannot compute it (unknown model, or no usable usage block).
    """
    row = _table().get(model)
    if row is None:
        return None
    if row.get("per") == "request":
        return float(row["high"])
    rates = row.get("tokens")
    if not rates or not isinstance(usage, dict):
        return None
    outs = usage.get("output_tokens_by_modality") or []
    if not outs:
        return None  # without a per-modality breakdown the output rate is unknowable: do not claim "actual"
    cost = float(usage.get("total_input_tokens") or 0) * rates.get("in", 0)
    for o in outs:
        cost += float(o.get("tokens") or 0) * rates.get(str(o.get("modality")), rates.get("text", 0))
    return round(cost / 1e6, 6)


def estimate(model: str, req: GenRequest) -> Estimate:
    row = _table().get(model)
    if row is None:
        return Estimate(0.0, 0.0, model, note="가격 정보 없음 (pricing.toml에 추가 필요)", known=False)
    per = row.get("per", "request")
    mult = 1.0
    if per == "count":
        mult = max(1, req.count)
    elif per == "second":
        mult = req.duration or DEFAULT_VIDEO_SECONDS
    note = {"request": "곡/요청당", "count": f"{int(mult)}개 기준", "second": f"{int(mult)}초 기준"}[per]
    return Estimate(round(row["low"] * mult, 4), round(row["high"] * mult, 4), model, note)
