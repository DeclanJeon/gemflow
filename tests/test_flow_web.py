"""Flow web provider (flow.google.com): model aliases, capability checks, selector contract, routing."""

from datetime import datetime

import pytest

from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.providers.flow_web.driver import FlowWebProvider, resolve_model
from gemflow.providers.flow_web.state import classify, config
from tests.support import S


def prov(**kw):
    return FlowWebProvider(S(**kw))


def test_selector_contract_is_complete():
    ui = config()["ui"]
    for key in ("home", "project_url", "prompt_input", "commands", "settings_button", "generate_button", "tile",
                "media_id", "tile_download", "duration_slider", "credit_text", "new_project"):
        assert ui[key]
    assert set(ui["commands"]) == {"image", "video", "animate"}


@pytest.mark.parametrize("kind,alias,label", [
    ("image", None, "Nano Banana 3"), ("image", "nano-pro", "Nano Banana Pro"), ("image", "NANO2-lite", "Nano Banana 2 Lite"),
    ("image", "Nano Banana 2.1", "Nano Banana 2.1"), ("video", None, "Omni 1.2 Flash"),
    ("video", "veo-lite", "Veo 3.1 - Lite"), ("video", "omni", "Omni 1.2 Flash")])
def test_model_aliases(kind, alias, label):
    assert resolve_model(kind, alias, False, Settings()) == label


def test_pro_flag_selects_nano_banana_pro_and_unknown_alias_is_none():
    assert resolve_model("image", None, True, Settings()) == "Nano Banana Pro"
    assert resolve_model("image", "mystery", False, Settings()) is None


def test_unsupported_options():
    p = prov()
    assert p.unsupported_reason(GenRequest(kind="music", prompt="x"))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", transparent=True))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", model="mystery"))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", aspect="7:3"))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", aspect="9:16", count=2)) is None
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", model="nano-pro", thinking="high"))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", aspect="1:1"))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", duration=16))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", duration=15)) is None
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", model="veo-lite", duration=7))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", model="veo-lite", duration=8)) is None


def test_missing_reference_file_is_reported(tmp_path):
    assert "로컬 파일" in (prov().unsupported_reason(GenRequest(kind="image", prompt="x", refs=(str(tmp_path / "no.png"),))) or "")


def test_states_classify_flow_messages():
    from gemflow.domain import Blocked, ContentRefused, QuotaExhausted
    now = datetime.now().astimezone()
    assert isinstance(classify("PUBLIC_ERROR_UNUSUAL_ACTIVITY", "https://flow.google.com/", now), Blocked)
    assert isinstance(classify("크레딧이 부족합니다", "https://flow.google.com/", now), QuotaExhausted)
    assert isinstance(classify("콘텐츠 정책을 위반", "https://flow.google.com/", now), ContentRefused)
    assert classify("이미지가 다운로드되었습니다", "https://flow.google.com/", now) is None


def test_defaults_route_images_to_gemini_agent_and_videos_to_flow_first():
    s = Settings(accounts=["a"])
    assert s.order["image"] == ["gemini_web", "flow"] and s.order["video"] == ["flow", "gemini_web"]
    assert s.flow_max_per_hour > 0 and s.flow_max_credits > 0


def test_hourly_cap_stops_before_opening_a_browser(tmp_path, gemflow_home):
    from gemflow import human
    from gemflow.domain import Unsupported
    (gemflow_home / "data" / "profiles" / "a" / "Default").mkdir(parents=True)
    p = FlowWebProvider(S(accounts=["a"], flow_max_per_hour=2))
    for _ in range(2):
        human.record_submit("flow-a")
    out = p.generate(GenRequest(kind="image", prompt="x"), "a", tmp_path)
    assert isinstance(out, Unsupported) and "시간당" in out.reason


def test_attach_detects_new_key_when_virtual_grid_count_is_capped(tmp_path, monkeypatch):
    from unittest.mock import MagicMock
    from gemflow.providers.flow_web import driver

    ref = tmp_path / "ref.png"
    ref.write_bytes(b"png")
    p = prov()
    h = MagicMock()
    page = MagicMock()
    monkeypatch.setattr(driver.browser, "paste_files", lambda *_a, **_kw: True)
    monkeypatch.setattr(p, "_upload_count", lambda _pg: 8)
    tile_seq = iter([
        [{"key": f"k{i}", "video": False, "ready": True, "label": ""} for i in range(8)],
        [{"key": "k_new", "video": False, "ready": True, "label": ""}]
        + [{"key": f"k{i}", "video": False, "ready": True, "label": ""} for i in range(7)],
    ])
    monkeypatch.setattr(p, "_tiles", lambda _pg: next(tile_seq))
    monkeypatch.setattr(p, "_progress", lambda _pg: False)
    assert p._attach(page, h, ref) is True


def test_cli_video_end_frame_attaches_both_frames_in_initial_frame_mode(tmp_path, monkeypatch):
    from click.testing import CliRunner
    from gemflow import cli

    start = tmp_path / "start.png"
    end = tmp_path / "end.png"
    ref = tmp_path / "ref.png"
    for p in (start, end, ref):
        p.write_bytes(b"png")

    seen = []
    monkeypatch.setattr(cli, "_run", lambda req, via, account, as_json: seen.append(req))

    res = CliRunner().invoke(cli.main, [
        "video", "slow push-in", "--initial-frame", str(start), "--end-frame", str(end), "--model", "veo-lite",
    ])
    assert res.exit_code == 0, res.output
    assert len(seen) == 1
    assert seen[0].ref_mode == "initial_frame"
    assert seen[0].refs == (str(start), str(end))

    bad_no_start = CliRunner().invoke(cli.main, ["video", "x", "--end-frame", str(end)])
    assert bad_no_start.exit_code != 0

    bad_with_ref = CliRunner().invoke(cli.main, ["video", "x", "--initial-frame", str(start), "--end-frame", str(end), "--ref", str(ref)])
    assert bad_with_ref.exit_code != 0
