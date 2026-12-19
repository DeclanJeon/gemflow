"""Human-pacing model: typing rhythm, mouse paths, click scatter, submit gaps and caps."""

import math
import random
import statistics

from gemflow import human


def rng(seed=7):
    return random.Random(seed)


def test_typing_targets_750_keystrokes_per_minute_and_stays_irregular():
    d = human.typing_delays("a" * 1000, rng())
    assert len(d) == 1000
    median = statistics.median(d)
    assert 0.07 < median < 0.09  # 60 / 750 = 0.08 s per keystroke
    assert min(d) >= 0.03 and statistics.pstdev(d) > 0.02  # never a constant interval


def test_typing_still_stretches_word_and_clause_boundaries():
    text = "잔잔한 호수 위로 안개가 천천히 흐르는 새벽 풍경, soft light."
    d = human.typing_delays(text, rng())
    assert len(d) == len(text)
    assert max(d) > 0.2


def test_typing_has_occasional_thinking_pauses():
    d = human.typing_delays("가나다라마바사 " * 60, rng(3))
    assert any(x > 0.6 for x in d)


def test_short_prompts_are_typed_long_ones_partly_pasted():
    assert human.plan_chunks("짧은 프롬프트", rng()) == [("type", "짧은 프롬프트")]
    long = ("긴 프롬프트 " * 80).strip()
    parts = human.plan_chunks(long, rng())
    assert parts[0][0] == "type" and any(m == "paste" for m, _ in parts)
    assert "".join(t for _, t in parts).replace(" ", "") == long.replace(" ", "")  # nothing lost
    assert len(parts[0][1]) <= 160


def test_mouse_path_is_curved_eased_and_lands_on_target():
    p0, p1 = (100.0, 100.0), (900.0, 500.0)
    pts = human.bezier_path(p0, p1, rng(), overshoot=False)
    assert len(pts) >= 8
    end = pts[-1]
    assert math.hypot(end[0] - p1[0], end[1] - p1[1]) < 1.5
    # not a straight line: some point deviates from the chord
    def off(p):
        return abs((p1[1] - p0[1]) * p[0] - (p1[0] - p0[0]) * p[1] + p1[0] * p0[1] - p1[1] * p0[0]) / math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    assert max(off(p) for p in pts) > 3
    # ease in/out: steps near the ends are shorter than in the middle
    steps = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:], strict=False)]
    assert steps[0] < max(steps) and steps[-1] < max(steps)


def test_overshoot_path_returns_to_target():
    pts = human.bezier_path((0.0, 0.0), (800.0, 0.0), rng(), overshoot=True)
    assert max(p[0] for p in pts) > 800
    assert abs(pts[-1][0] - 800) < 1.5


def test_click_points_scatter_inside_the_box_not_at_the_centre():
    box = {"x": 100, "y": 200, "width": 120, "height": 40}
    pts = [human.click_point(box, rng(i)) for i in range(40)]
    assert all(100 + 18 <= x <= 100 + 102 and 200 + 8 <= y <= 200 + 34 for x, y in pts)
    assert len({(round(x), round(y)) for x, y in pts}) > 20
    assert any(abs(x - 160) > 8 for x, _ in pts)


def test_beats_are_under_a_second_and_bounded():
    xs = [human.beat(rng(i)) for i in range(200)]
    assert 0.45 < statistics.median(xs) < 1.1
    assert min(xs) >= 0.25 and max(xs) <= 2.5


def test_submit_gap_never_below_floor_and_grows_with_load():
    calm = [human.submit_gap(rng(i), 0) for i in range(200)]
    busy = [human.submit_gap(rng(i), 15) for i in range(200)]
    assert min(calm) >= human.MIN_GAP_S
    assert 45 < statistics.median(calm) < 100
    assert statistics.median(busy) > statistics.median(calm)


def test_pacing_state_enforces_gap_and_counts_hourly(gemflow_home):
    clock = [10_000.0]
    slept = []
    assert human.wait_for_slot("t", rng(), now=lambda: clock[0], sleep=slept.append) == 0.0  # first submit: no wait
    human.record_submit("t", now=lambda: clock[0])
    clock[0] += 5
    waited = human.wait_for_slot("t", rng(), now=lambda: clock[0], sleep=slept.append)
    assert waited >= human.MIN_GAP_S - 5 - 1e-6 and slept == [waited]
    assert human.recent_count("t", now=lambda: clock[0]) == 1
    clock[0] += 7200
    assert human.recent_count("t", now=lambda: clock[0]) == 0


class _Mouse:
    def __init__(self):
        self.moves, self.events = [], []

    def move(self, x, y):
        self.moves.append((x, y))

    def down(self):
        self.events.append("down")

    def up(self):
        self.events.append("up")

    def wheel(self, dx, dy):
        self.events.append(("wheel", dy))


class _Keyboard:
    def __init__(self):
        self.log = []

    def type(self, ch):
        self.log.append(("type", ch))

    def press(self, key):
        self.log.append(("press", key))

    def insert_text(self, t):
        self.log.append(("insert", t))


class _Loc:
    def scroll_into_view_if_needed(self, timeout=None):
        pass

    def bounding_box(self):
        return {"x": 300, "y": 400, "width": 100, "height": 30}


class _Page:
    viewport_size = {"width": 1440, "height": 900}

    def __init__(self):
        self.mouse, self.keyboard = _Mouse(), _Keyboard()


def test_human_click_moves_along_a_path_then_presses_briefly():
    page, naps = _Page(), []
    h = human.Human(page, rng(), naps.append)
    h.click(_Loc())
    assert len(page.mouse.moves) >= 8 and page.mouse.events == ["down", "up"]
    assert 300 <= page.mouse.moves[-1][0] <= 400 and 400 <= page.mouse.moves[-1][1] <= 430
    assert all(n > 0 for n in naps)


def test_human_types_char_by_char_with_shift_enter_for_newlines():
    page, naps = _Page(), []
    h = human.Human(page, rng(), naps.append)
    h.type_text("a b\nc")
    assert [k for k in page.keyboard.log if k[0] == "type"] == [("type", "a"), ("type", " "), ("type", "b"), ("type", "c")]
    assert ("press", "Shift+Enter") in page.keyboard.log
    assert sum(naps) > 0.5
