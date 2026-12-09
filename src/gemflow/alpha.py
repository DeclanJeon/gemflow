"""Alpha-channel QA for transparent images (Nano Banana 3 'true transparency')."""

from __future__ import annotations

from pathlib import Path

MIN_TRANSPARENT_PCT = 2.0  # below this a "transparent background" request produced no usable cut-out
_FULLY = 10  # alpha <= this counts as transparent
_OPAQUE = 245  # alpha >= this counts as opaque


def report(path: Path | str) -> dict:
    from PIL import Image

    with Image.open(path) as im:
        size = list(im.size)
        has_alpha = "A" in im.getbands()
        if not has_alpha:
            return {"has_alpha": False, "ok": False, "transparent_pct": 0.0, "semi_pct": 0.0, "size": size,
                    "file": str(path)}
        hist = im.getchannel("A").histogram()
    total = max(1, sum(hist))
    transparent = sum(hist[: _FULLY + 1]) / total * 100
    semi = sum(hist[_FULLY + 1:_OPAQUE]) / total * 100
    return {"has_alpha": True, "ok": transparent >= MIN_TRANSPARENT_PCT, "transparent_pct": round(transparent, 2),
            "semi_pct": round(semi, 2), "size": size, "file": str(path)}
