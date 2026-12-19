"""Human-paced browser interaction: irregular timing, curved mouse paths, typed (not injected) prompts.

Everything random goes through an injectable ``random.Random`` and every wait through an injectable ``sleep`` so the
timing model can be unit-tested. The numbers are deliberately *human-scale* rather than "as fast as the page allows":

* typing: centered on 750 keystrokes/min (~80 ms per keystroke) for Korean/mixed text, longer after spaces and
  punctuation, an occasional 0.6-1.8 s "thinking" pause, long prompts are partly typed and partly pasted;
* mouse: curved, eased paths with jitter and an occasional overshoot, a short hover before the click, a 40-130 ms
  press, click points scattered inside the element instead of its exact centre;
* between UI steps: a log-normal "beat" (median ~0.7 s, rarely > 2.5 s) and longer dwell times where a person would read;
* between generations: log-normal gap (median ~65 s, never < 30 s) that stretches a little with every submit made in
  the last hour, plus an hourly cap, so a batch never looks like a loop.
"""

from __future__ import annotations

import json
import math
import random
import time
from collections.abc import Callable
from pathlib import Path

from gemflow import paths

Rng = random.Random
Sleep = Callable[[float], None]

TYPING_CPM = 750.0

# ---- timing model (pure functions) ------------------------------------------------------------------------------


def lognormal(rng: Rng, median: float, sigma: float, lo: float, hi: float) -> float:
    """Log-normal sample with the given median, clipped to [lo, hi]."""
    return min(hi, max(lo, median * math.exp(rng.gauss(0.0, sigma))))


def beat(rng: Rng, scale: float = 1.0) -> float:
    """Pause between two UI steps (look, decide, reach for the mouse): median ~0.7 s."""
    return lognormal(rng, 0.7 * scale, 0.45, 0.25 * scale, 2.5 * scale)


def dwell(rng: Rng, lo: float, hi: float) -> float:
    """A reading/inspecting pause somewhere in [lo, hi], skewed towards the short end."""
    return 0.75 * (lo + (hi - lo) * rng.betavariate(1.6, 2.6))


def typing_delays(text: str, rng: Rng) -> list[float]:
    """Delay (seconds) to wait *before* each character of ``text``."""
    out: list[float] = []
    since_think = 0
    for i, ch in enumerate(text):
        d = lognormal(rng, 60.0 / TYPING_CPM, 0.35, 0.03, 0.28)
        prev = text[i - 1] if i else ""
        if prev == " ":
            d += rng.uniform(0.02, 0.12)  # word boundary
        if prev in ",.;:!?)\n":
            d += rng.uniform(0.1, 0.5)  # clause boundary
        if ch.isupper() or ch.isdigit():
            d += rng.uniform(0.02, 0.09)  # reach for shift / the number row
        since_think += 1
        if since_think >= 8 and rng.random() < 0.025:
            d += rng.uniform(0.6, 1.8)  # stops to think what to write next
            since_think = 0
        out.append(d)
    return out


def plan_chunks(text: str, rng: Rng, type_limit: int = 160) -> list[tuple[str, str]]:
    """Split a prompt into ("type", s) / ("paste", s) parts. Short prompts are typed in full; long ones are typed
    for the first 45-70 % and the rest is pasted in 1-3 pieces, which is how people handle text they already have."""
    if len(text) <= type_limit:
        return [("type", text)]
    head = max(40, int(len(text) * rng.uniform(0.45, 0.7)))
    head = min(head, type_limit)
    cut = text.rfind(" ", 0, head)
    head = cut if cut > 20 else head
    rest = text[head:]
    parts = [("type", text[:head])]
    pieces = rng.randint(1, 3)
    size = max(1, len(rest) // pieces)
    for k in range(pieces):
        chunk = rest[k * size:] if k == pieces - 1 else rest[k * size:(k + 1) * size]
        if chunk:
            parts.append(("paste", chunk))
    return parts


def bezier_path(p0: tuple[float, float], p1: tuple[float, float], rng: Rng,
                overshoot: bool | None = None) -> list[tuple[float, float]]:
    """Points of a curved, eased mouse path from p0 to p1 (cubic Bezier, perpendicular bow, jitter)."""
    (x0, y0), (x1, y1) = p0, p1
    dist = math.hypot(x1 - x0, y1 - y0)
    if dist < 2:
        return [p1]
    if overshoot is None:
        overshoot = dist > 250 and rng.random() < 0.18
    if overshoot:
        ux, uy = (x1 - x0) / dist, (y1 - y0) / dist
        over = rng.uniform(8, 26)
        mid = (x1 + ux * over, y1 + uy * over)
        return bezier_path(p0, mid, rng, overshoot=False) + bezier_path(mid, p1, rng, overshoot=False)
    nx, ny = -(y1 - y0) / dist, (x1 - x0) / dist
    bow = rng.uniform(-0.18, 0.18) * dist
    c1 = (x0 + (x1 - x0) * 0.3 + nx * bow, y0 + (y1 - y0) * 0.3 + ny * bow)
    c2 = (x0 + (x1 - x0) * 0.7 + nx * bow * rng.uniform(0.4, 1.2), y0 + (y1 - y0) * 0.7 + ny * bow * rng.uniform(0.4, 1.2))
    steps = max(8, min(45, int(dist / rng.uniform(14, 26))))
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)  # ease in/out: slow start, fast middle, slow landing
        u = 1 - t
        x = u ** 3 * x0 + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * x1
        y = u ** 3 * y0 + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * y1
        if i < steps:
            x += rng.gauss(0, 0.7)
            y += rng.gauss(0, 0.7)
        pts.append((x, y))
    return pts


def click_point(box: dict, rng: Rng) -> tuple[float, float]:
    """A point inside ``box`` (x, y, width, height): gaussian around the centre, kept off the edges."""
    w, h = box["width"], box["height"]
    fx = min(0.85, max(0.15, rng.gauss(0.5, 0.14)))
    fy = min(0.85, max(0.2, rng.gauss(0.5, 0.14)))
    return box["x"] + w * fx, box["y"] + h * fy


# ---- submit pacing (persisted across processes) ------------------------------------------------------------------

MIN_GAP_S = 30.0
MEDIAN_GAP_S = 65.0
HOURLY_CAP = 24


def submit_gap(rng: Rng, recent_in_last_hour: int) -> float:
    """Seconds to leave between two generation submits. Grows ~4 % per submit already made in the last hour."""
    fatigue = 1.0 + 0.04 * max(0, recent_in_last_hour)
    return lognormal(rng, MEDIAN_GAP_S * fatigue, 0.4, MIN_GAP_S, 300.0)


def _pace_file(name: str) -> Path:
    return paths.ensure(paths.state_dir() / "pace") / f"{name}.json"


def _load(name: str, now: float) -> list[float]:
    try:
        stamps = [float(t) for t in json.loads(_pace_file(name).read_text())]
    except (OSError, ValueError, TypeError):
        return []
    return [t for t in stamps if now - t < 86400]


def recent_count(name: str, window_s: float = 3600, now: Callable[[], float] = time.time) -> int:
    t = now()
    return sum(1 for s in _load(name, t) if t - s < window_s)


def record_submit(name: str, now: Callable[[], float] = time.time) -> None:
    t = now()
    _pace_file(name).write_text(json.dumps(_load(name, t) + [t]))


def wait_for_slot(name: str, rng: Rng | None = None, now: Callable[[], float] = time.time,
                  sleep: Sleep = time.sleep) -> float:
    """Sleep until a human-like gap has passed since the last submit under ``name``. Returns seconds slept."""
    rng = rng or random.Random()
    t = now()
    stamps = _load(name, t)
    if not stamps:
        return 0.0
    wait = submit_gap(rng, sum(1 for s in stamps if t - s < 3600)) - (t - max(stamps))
    if wait > 0:
        sleep(wait)
        return wait
    return 0.0


# ---- the interactive driver --------------------------------------------------------------------------------------


class Human:
    """Wraps a Playwright ``page`` and performs clicks, hovers, typing and pauses the way a person would."""

    def __init__(self, page, rng: Rng | None = None, sleep: Sleep = time.sleep) -> None:
        self.page = page
        self.rng = rng or random.Random()
        self.sleep = sleep
        vp = page.viewport_size or {"width": 1440, "height": 900}
        self.pos = (self.rng.uniform(0.3, 0.7) * vp["width"], self.rng.uniform(0.3, 0.7) * vp["height"])

    # pauses
    def beat(self, scale: float = 1.0) -> None:
        self.sleep(beat(self.rng, scale))

    def dwell(self, lo: float, hi: float) -> None:
        self.sleep(dwell(self.rng, lo, hi))

    # mouse
    def move_to(self, x: float, y: float) -> None:
        for px, py in bezier_path(self.pos, (x, y), self.rng):
            self.page.mouse.move(px, py)
            self.sleep(self.rng.uniform(0.003, 0.011))
        self.pos = (x, y)

    def _box(self, locator) -> dict:
        locator.scroll_into_view_if_needed(timeout=10_000)
        self.sleep(self.rng.uniform(0.05, 0.25))
        box = locator.bounding_box()
        if not box:
            raise RuntimeError("element has no box")
        return box

    def hover(self, locator) -> None:
        self.move_to(*click_point(self._box(locator), self.rng))
        self.sleep(self.rng.uniform(0.15, 0.5))

    def click(self, locator, hover_first: bool = True) -> None:
        box = self._box(locator)
        x, y = click_point(box, self.rng)
        self.move_to(x, y)
        if hover_first:
            self.sleep(self.rng.uniform(0.08, 0.35))
        self.page.mouse.down()
        self.sleep(self.rng.uniform(0.04, 0.13))
        self.page.mouse.up()
        self.sleep(self.rng.uniform(0.15, 0.45))

    def wander(self) -> None:
        """Idle mouse drift / a small scroll, like a person glancing at the page while waiting."""
        vp = self.page.viewport_size or {"width": 1440, "height": 900}
        x = min(vp["width"] - 20, max(20, self.pos[0] + self.rng.uniform(-160, 160)))
        y = min(vp["height"] - 20, max(20, self.pos[1] + self.rng.uniform(-120, 120)))
        self.move_to(x, y)
        if self.rng.random() < 0.25:
            self.page.mouse.wheel(0, self.rng.choice([-1, 1]) * self.rng.uniform(40, 140))

    # keyboard
    def type_text(self, text: str) -> None:
        """Type into whatever has focus. Newlines become Shift+Enter (Enter would submit a chat composer)."""
        for mode, chunk in plan_chunks(text, self.rng):
            if mode == "paste":
                self.sleep(self.rng.uniform(0.4, 1.1))  # reach for the clipboard
                self.page.keyboard.insert_text(chunk)
                self.sleep(self.rng.uniform(0.3, 0.9))
                continue
            for ch, d in zip(chunk, typing_delays(chunk, self.rng), strict=True):
                self.sleep(d)
                if ch == "\n":
                    self.page.keyboard.press("Shift+Enter")
                else:
                    self.page.keyboard.type(ch)

    def press(self, key: str) -> None:
        self.sleep(self.rng.uniform(0.1, 0.4))
        self.page.keyboard.press(key)
