import json
from pathlib import Path

import pytest

from gemflow.config import Settings
from gemflow.domain import (AuthRequired, Blocked, GenRequest, QuotaExhausted, Success, Transient,
                            UiDrift, Unsupported)
from gemflow.providers.flow import CONTRACT, FlowProvider, classify

FX = Path(__file__).parent / "fixtures" / "gflow"


@pytest.fixture(autouse=True)
def no_xvfb(monkeypatch):
    """Keep argv assertions independent of whether this machine has xvfb-run."""
    monkeypatch.setattr("gemflow.providers.flow.shutil.which", lambda name: None)


def fx(name, out_dir=None):
    text = (FX / name).read_text()
    if out_dir:
        text = text.replace("__OUT__", str(out_dir))
    return text


class Runner:
    def __init__(self, code, stdout):
        self.code, self.stdout, self.calls = code, stdout, []

    def __call__(self, argv, env, timeout):
        self.calls.append((argv, env))
        return self.code, self.stdout, ""


@pytest.mark.parametrize("name,cls", [
    ("rate_limit.json", QuotaExhausted), ("waf.json", Blocked), ("auth.json", AuthRequired),
    ("drift.json", UiDrift), ("bad_parameter.json", UiDrift), ("locked.json", Unsupported),
])
def test_classify_errors(name, cls):
    data = json.loads(fx(name))
    assert isinstance(classify(data["error"]["exit_code"], fx(name)), cls)


def test_unknown_output_is_drift():
    out = classify(99, fx("unknown_type.json"))
    assert isinstance(out, UiDrift) and "해석 불가" in out.detail
    out2 = classify(1, "Traceback (most recent call last): boom")
    assert isinstance(out2, UiDrift) and "해석 불가" in out2.detail


def test_charged_maybe_never_transient():
    out = classify(42, fx("network_maybe.json"))
    assert isinstance(out, UiDrift) and "charged" in out.detail


def test_ok_image_success(tmp_path):
    (tmp_path / "m1.png").write_bytes(b"png")
    r = Runner(0, fx("ok_image.json", tmp_path))
    p = FlowProvider(Settings(), runner=r)
    out = p.generate(GenRequest(kind="image", prompt="cat", aspect="1:1"), "main", tmp_path)
    assert isinstance(out, Success) and out.files == [tmp_path / "m1.png"]
    assert out.meta["warnings"] == [{"type": "aspect_mismatch"}]
    argv, env = r.calls[0]
    assert argv[1:4] == ["image", "t2i", "cat"]
    assert argv[argv.index("--profile") + 1] == "main"
    assert "--json" in argv and argv[argv.index("--aspect") + 1] == "1:1"
    assert env["GFLOW_CLI_EXIT_CODES"] == "2" and env["GFLOW_CLI_UPDATE_CHECK"] == "0"


def test_i2i_and_pro(tmp_path):
    (tmp_path / "m1.png").write_bytes(b"png")
    r = Runner(0, fx("ok_image.json", tmp_path))
    FlowProvider(Settings(), runner=r).generate(
        GenRequest(kind="image", prompt="cat", refs=("a.png", "b.png"), pro=True), "backup", tmp_path)
    argv = r.calls[0][0]
    assert argv[1:4] == ["image", "i2i", "cat"]
    assert argv.count("--ref") == 2 and argv[argv.index("--model") + 1] == "nano-pro"


def test_video_t2v_and_i2v(tmp_path):
    (tmp_path / "v1.mp4").write_bytes(b"mp4")
    r = Runner(0, fx("ok_video.json", tmp_path))
    p = FlowProvider(Settings(flow_max_credits=50), runner=r)
    out = p.generate(GenRequest(kind="video", prompt="sea", duration=8, aspect="16:9"), "main", tmp_path)
    assert isinstance(out, Success) and out.files == [tmp_path / "v1.mp4"]
    argv = r.calls[0][0]
    assert argv[1:4] == ["video", "t2v", "sea"]
    assert argv[argv.index("--max-credits") + 1] == "50" and argv[argv.index("--duration") + 1] == "8"
    p.generate(GenRequest(kind="video", prompt="sea", refs=("f.png",)), "main", tmp_path)
    argv = r.calls[1][0]
    assert argv[1:3] == ["video", "i2v"] and argv[argv.index("--initial-frame") + 1] == "f.png"


def test_failed_video_charged_maybe_is_drift(tmp_path):
    out = FlowProvider(Settings(), runner=Runner(1, fx("fail_video.json"))).generate(
        GenRequest(kind="video", prompt="x"), "main", tmp_path)
    assert isinstance(out, UiDrift)


def test_unsupported_shapes():
    p = FlowProvider(Settings(), runner=Runner(0, "{}"))
    assert p.unsupported_reason(GenRequest(kind="music", prompt="x"))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", refs=("a", "b")))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", aspect="1:1"))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", count=5))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x")) is None


def test_ok_but_missing_file_is_drift(tmp_path):
    out = FlowProvider(Settings(), runner=Runner(0, fx("ok_image.json", tmp_path / "nope"))).generate(
        GenRequest(kind="image", prompt="x"), "main", tmp_path)
    assert isinstance(out, UiDrift)


def test_contract_names():
    assert "--profile" in CONTRACT[("image", "t2i")] and "--max-credits" in CONTRACT[("video", "t2v")]


def test_real_gflow_success_documents_parse(tmp_path):
    """Fixtures were produced by gflow 0.111.0's own json_output builders (no generation, no spend)."""
    (tmp_path / "m1.png").write_bytes(b"png")
    (tmp_path / "v1.mp4").write_bytes(b"mp4")
    img = FlowProvider(Settings(), runner=Runner(0, fx("real_image_ok.json", tmp_path))).generate(
        GenRequest(kind="image", prompt="x"), "main", tmp_path)
    assert isinstance(img, Success) and img.files == [tmp_path / "m1.png"] and img.meta["gflow_route"] == "ui" and img.meta["project_id"] == "proj"
    vid = FlowProvider(Settings(), runner=Runner(0, fx("real_video_ok.json", tmp_path))).generate(
        GenRequest(kind="video", prompt="x"), "main", tmp_path)
    assert isinstance(vid, Success) and vid.files == [tmp_path / "v1.mp4"] and vid.meta["quoted_credits"] == 10


def test_flow_runs_headed_for_every_command():
    p = FlowProvider(Settings(), runner=Runner(0, "{}"))
    for req in (GenRequest(kind="image", prompt="x"), GenRequest(kind="image", prompt="x", refs=("a.png",)),
                GenRequest(kind="video", prompt="x"), GenRequest(kind="video", prompt="x", refs=("f.png",))):
        argv = p.argv(req, "main", Path("/o"))
        assert argv[argv.index("--browser-visibility") + 1] == "headed"


def test_flow_wrapped_in_xvfb_when_available(monkeypatch, tmp_path):
    (tmp_path / "m1.png").write_bytes(b"png")
    monkeypatch.setattr("gemflow.providers.flow.shutil.which", lambda n: "/usr/bin/xvfb-run" if n == "xvfb-run" else None)
    r = Runner(0, fx("ok_image.json", tmp_path))
    FlowProvider(Settings(), runner=r).generate(GenRequest(kind="image", prompt="cat"), "main", tmp_path)
    assert r.calls[0][0][:3] == ["xvfb-run", "-a", "gflow"]


def test_flow_display_native_skips_xvfb(monkeypatch, tmp_path):
    (tmp_path / "m1.png").write_bytes(b"png")
    monkeypatch.setattr("gemflow.providers.flow.shutil.which", lambda n: "/usr/bin/xvfb-run")
    r = Runner(0, fx("ok_image.json", tmp_path))
    FlowProvider(Settings(flow_display="native"), runner=r).generate(
        GenRequest(kind="image", prompt="cat"), "main", tmp_path)
    assert r.calls[0][0][0] == "gflow"


def test_contract_requires_browser_visibility():
    assert all("--browser-visibility" in opts for opts in CONTRACT.values())
