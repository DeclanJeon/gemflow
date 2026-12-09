"""WO-05 (headed retry, submit gap, Pro warning) and WO-06 (transparent images + alpha QA)."""

import json
from pathlib import Path

import pytest
from PIL import Image

from gemflow import alpha
from gemflow.config import Settings
from gemflow.domain import GenRequest, Success, UiDrift
from gemflow.providers.flow import FlowProvider
from tests.support import S
from tests.test_flow import fx


def make_png(path: Path, transparent_frac: float, size=(40, 40)) -> Path:
    im = Image.new("RGBA", size, (255, 200, 0, 255))
    cut = int(size[1] * transparent_frac)
    for y in range(cut):
        for x in range(size[0]):
            im.putpixel((x, y), (0, 0, 0, 0))
    im.save(path)
    return path


# ---- alpha ----------------------------------------------------------------------
def test_alpha_report_measures_transparency(tmp_path):
    r = alpha.report(make_png(tmp_path / "a.png", 0.5))
    assert r["has_alpha"] and 0.45 <= r["transparent_pct"] / 100 <= 0.55 and r["size"] == [40, 40]


def test_alpha_report_flags_opaque_and_non_rgba(tmp_path):
    Image.new("RGB", (8, 8), (1, 2, 3)).save(tmp_path / "rgb.png")
    assert alpha.report(tmp_path / "rgb.png")["has_alpha"] is False
    assert alpha.report(make_png(tmp_path / "o.png", 0.0))["ok"] is False  # RGBA but nothing is transparent
    assert alpha.report(make_png(tmp_path / "t.png", 0.6))["ok"] is True


# ---- transparent request ----------------------------------------------------------
class Runner:
    def __init__(self, results):
        self.results, self.calls = list(results), []

    def __call__(self, argv, env, timeout):
        if argv[1:] == ["models", "--json"]:
            return 1, "", ""
        self.calls.append(argv)
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def ok_json(tmp_path, name="m1.png", frac=0.6):
    make_png(tmp_path / name, frac)
    return 0, fx("ok_image.json", tmp_path).replace("m1.png", name), ""


def test_transparent_adds_prompt_instruction_and_checks_alpha(tmp_path):
    r = Runner([ok_json(tmp_path)])
    p = FlowProvider(S(flow_image_model="nano3"), runner=lambda a, e, t: (r(a, e, t)[0:2] + ("",)))
    out = p.generate(GenRequest(kind="image", prompt="a banana", transparent=True), "alice", tmp_path)
    assert isinstance(out, Success) and out.meta["alpha"][0]["ok"] is True
    prompt = r.calls[0][3]
    assert "a banana" in prompt and "transparent background" in prompt.lower()


def test_transparent_without_alpha_is_rejected(tmp_path):
    r = Runner([ok_json(tmp_path, frac=0.0)])
    p = FlowProvider(S(flow_image_model="nano3"), runner=r)
    out = p.generate(GenRequest(kind="image", prompt="x", transparent=True), "alice", tmp_path)
    assert isinstance(out, UiDrift) and "투명" in out.detail


def test_transparent_only_for_image():
    with pytest.raises(ValueError):
        GenRequest(kind="video", prompt="x", transparent=True).validate()
    assert "transparent" not in GenRequest(kind="image", prompt="x").to_json()  # old digests unchanged
    t = GenRequest(kind="image", prompt="x", transparent=True)
    assert GenRequest.from_json(t.to_json()) == t


# ---- headed retry -----------------------------------------------------------------
DRIFT = (23, fx("drift.json"), "")


def test_image_drift_retries_once_headed(tmp_path):
    r = Runner([DRIFT, ok_json(tmp_path)])
    p = FlowProvider(S(flow_image_model="nano3"), runner=r)
    out = p.generate(GenRequest(kind="image", prompt="x"), "alice", tmp_path)
    assert isinstance(out, Success)
    assert "--browser-visibility" not in r.calls[0]
    i = r.calls[1].index("--browser-visibility")
    assert r.calls[1][i + 1] == "headed" and len(r.calls) == 2


def test_headed_retry_can_be_disabled_and_never_for_video(tmp_path):
    r = Runner([DRIFT])
    p = FlowProvider(S(flow_headed_retry=False), runner=r)
    assert isinstance(p.generate(GenRequest(kind="image", prompt="x"), "alice", tmp_path), UiDrift)
    assert len(r.calls) == 1
    r2 = Runner([DRIFT])
    p2 = FlowProvider(S(), runner=r2)
    assert isinstance(p2.generate(GenRequest(kind="video", prompt="x"), "alice", tmp_path), UiDrift)
    assert len(r2.calls) == 1


def test_no_retry_when_flow_may_have_charged(tmp_path):
    r = Runner([(42, fx("network_maybe.json"), "")])
    p = FlowProvider(S(), runner=r)
    assert isinstance(p.generate(GenRequest(kind="image", prompt="x"), "alice", tmp_path), UiDrift)
    assert len(r.calls) == 1


# ---- submit gap -----------------------------------------------------------------
def test_flow_submit_gap_waits_between_submissions(tmp_path):
    slept = []
    clock = [1000.0]
    r = Runner([ok_json(tmp_path)])
    p = FlowProvider(S(flow_image_model="nano3", flow_submit_gap_s=(30.0, 30.0)), runner=r,
                     pacer=lambda account, lo, hi: slept.append((account, lo, hi)))
    p.generate(GenRequest(kind="image", prompt="x"), "alice", tmp_path)
    assert slept == [("alice", 30.0, 30.0)]


def test_pace_helper_sleeps_only_the_remaining_gap(tmp_path):
    from gemflow.providers.flow import flow_pace

    f = tmp_path / "p.ts"
    f.write_text("100.0")
    slept = []
    waited = flow_pace("alice", 30, 30, state=f, now=lambda: 110.0, sleep=slept.append, rand=lambda a, b: 30)
    assert slept == [20.0] and waited == 20.0
    f.write_text("0")
    assert flow_pace("alice", 30, 30, state=f, now=lambda: 110.0, sleep=slept.append, rand=lambda a, b: 30) == 0.0


def test_settings_defaults_and_toml(tmp_path):
    s = Settings()
    assert s.flow_headed_retry is True and s.flow_submit_gap_s == (30.0, 60.0)
    cfg = tmp_path / "config.toml"
    cfg.write_text("flow_submit_gap_s = [5, 6]\nflow_headed_retry = false\n")
    s2 = Settings.load(cfg)
    assert s2.flow_submit_gap_s == (5.0, 6.0) and s2.flow_headed_retry is False


def test_pro_model_gets_a_deprecation_warning(tmp_path):
    r = Runner([ok_json(tmp_path)])
    p = FlowProvider(S(), runner=r)
    out = p.generate(GenRequest(kind="image", prompt="x", pro=True), "alice", tmp_path)
    assert any("Pro" in w for w in out.meta["warnings"] if isinstance(w, str))
