"""Regression tests for the ten deferred minors (M1-M11)."""

import fcntl
import json
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.support import S
from gemflow import paths, pricing
from gemflow.config import Settings
from gemflow.domain import (Blocked, Estimate, GenRequest, QuotaExhausted, Success, Transient, UiDrift)
from gemflow.providers.flow import FlowProvider, classify
from gemflow.router import Router
from gemflow.store import Store
from tests.fakes import FakeProvider
from tests.test_router import Clock, job
from tests.test_service import make


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    s = S(output_dir=tmp_path / "out")
    s.metered["music"] = "lyria"  # explicit legacy config: these tests exercise the metered approval gate
    store = Store(tmp_path / "db", clock=clock)
    provs = {"gemini_web": FakeProvider("gemini_web"), "flow": FakeProvider("flow"),
             "aistudio": FakeProvider("aistudio", billing="metered"),
             "lyria": FakeProvider("lyria", billing="metered", unsupported="GEMINI_API_KEY 없음")}  # no key = falls through to the Gemini app
    return Router(s, store, provs), store, provs, clock


# M1 ---------------------------------------------------------------------------
def test_m1_flow_video_quota_does_not_block_flow_images(env):
    r, store, provs, _ = env
    provs["flow"].outcomes = {"alice": [QuotaExhausted("credits")]}
    r.run(job(store, kind="video"))
    assert store.quota_blocked_until("flow:alice:video")
    provs["flow"].calls.clear()
    res = r.run(job(store, kind="image", prompt="img"))
    assert res.route == "flow:alice" and provs["flow"].calls == [("alice", "img")]


# M2 ---------------------------------------------------------------------------
def test_m2_non_retryable_transient_runs_once(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [Transient("timeout", retryable=False), "ok"]}
    res = r.run(job(store))
    assert res.exit_code == 40 and len(provs["gemini_web"].calls) == 1


def test_m2_gemini_driver_timeout_is_not_retryable():
    from gemflow.providers.gemini_web import driver

    assert driver.timeout_outcome(30).retryable is False


# M4 ---------------------------------------------------------------------------
@pytest.mark.parametrize("kwargs", [
    {"kind": "image", "prompt": "x", "count": 9},
    {"kind": "image", "prompt": "x", "count": 0},
    {"kind": "video", "prompt": "x", "duration": 99},
    {"kind": "video", "prompt": "x", "duration": 1},
    {"kind": "image", "prompt": "x", "aspect": "7:3"},
    {"kind": "music", "prompt": "  "},
])
def test_m4_validate_rejects(kwargs):
    with pytest.raises(ValueError):
        GenRequest(**kwargs).validate()


def test_m4_mcp_rejects_bad_count(tmp_path, monkeypatch):
    import asyncio

    from gemflow import mcp_server

    svc, provs = make(tmp_path)
    monkeypatch.setattr(mcp_server, "_svc", svc)
    with pytest.raises(Exception) as ei:
        asyncio.run(mcp_server.server.call_tool("gemflow_image", {"prompt": "x", "count": 9}))
    assert "count는 1~4" in str(ei.value.__cause__ or ei.value)
    assert provs["flow"].calls == [] and svc.store.list_jobs(5) == []


# M5 ---------------------------------------------------------------------------
def test_m5_actual_cost_from_usage_omni():
    usage = {"total_input_tokens": 100, "output_tokens_by_modality": [
        {"modality": "video", "tokens": 57920}, {"modality": "text", "tokens": 100}]}
    c = pricing.actual_cost("gemini-omni-1.2-flash", usage)
    assert abs(c - (100 * 1.5 + 57920 * 12 + 100 * 9) / 1e6) < 1e-9


def test_m5_actual_cost_nano_banana_2_1_image():
    usage = {"total_input_tokens": 10, "output_tokens_by_modality": [{"modality": "image", "tokens": 1120}]}
    assert abs(pricing.actual_cost("gemini-nano-banana-2.1", usage) - (10 * 1.5 + 1120 * 30) / 1e6) < 1e-9


def test_m5_actual_cost_none_without_usage_or_unknown():
    assert pricing.actual_cost("gemini-omni-1.2-flash", None) is None
    assert pricing.actual_cost("lyria-3.5", {"x": 1}) == 0.08  # per-request model: flat price
    assert pricing.actual_cost("mystery", {"total_input_tokens": 1}) is None


def test_m5_router_records_actual_spend(env):
    r, store, provs, _ = env
    for name in ("gemini_web", "flow"):
        provs[name].outcomes = {"*": [QuotaExhausted()] * 3}
    usage = {"total_input_tokens": 0, "output_tokens_by_modality": [{"modality": "video", "tokens": 1_000_000}]}
    import tempfile
    f = Path(tempfile.mkdtemp()) / "a.mp4"
    f.write_bytes(b"x")
    provs["aistudio"].outcomes = {None: [Success(files=[f], meta={"model": "gemini-omni-1.2-flash", "usage": usage})]}
    res = r.run(job(store, kind="video"), approver=lambda a: True)
    assert res.status == "succeeded"
    row = store.spend_rows()[0]
    assert row["status"] == "actual" and abs(row["usd"] - 12.0) < 1e-6


def test_m5_nano_banana_default_price_is_2_1_not_3_1():
    e = pricing.estimate("gemini-nano-banana-2.1", GenRequest(kind="image", prompt="x"))
    assert e.usd_low == 0.0336 and e.usd_high == 0.113


# M6 ---------------------------------------------------------------------------
def test_m6_all_accounts_blocked_exit10_no_api(env):
    r, store, provs, _ = env
    store.block_account("gemini_web:alice", "waf")
    store.block_account("gemini_web:bob", "waf")
    res = r.run(job(store))
    assert res.exit_code == 10 and res.status == "failed" and provs["aistudio"].calls == []
    assert store.get_job(res.job_id)["status"] == "failed"


def test_m6_blocked_plus_quota_still_offers_api(env):
    r, store, provs, _ = env
    store.block_account("gemini_web:alice", "waf")
    provs["gemini_web"].outcomes = {"bob": [QuotaExhausted()]}
    provs["lyria"].unsupported = None  # API key present: Lyria is the music fallback the user approves
    assert r.run(job(store)).status == "needs_approval"


# M7 ---------------------------------------------------------------------------
def test_m7_selectors_hold_done_marker_and_video_pattern():
    from gemflow.providers.gemini_web.state import config

    ui, dl = config()["ui"], config()["download"]
    assert ui["done_marker"] and dl["video_pattern"]


def test_m7_download_extension_must_match_kind():
    from gemflow.providers.gemini_web.driver import check_download

    assert check_download("video", "clip.mp4") is None
    assert check_download("image", "x.png") is None and check_download("image", "x.jpeg") is None
    assert check_download("music", "s.mp3") is None
    assert "mp4" in check_download("video", "pic.png")
    assert check_download("music", "x.png")


# M8 ---------------------------------------------------------------------------
def test_m8_pacing_spans_processes(tmp_path):
    from gemflow.providers.gemini_web import browser

    slept = []
    now = [1000.0]
    f = tmp_path / "last"
    browser.pace("alice", 5, 15, state=f, now=lambda: now[0], sleep=slept.append, rand=lambda a, b: 10.0)
    assert slept == []
    browser.mark_submit("alice", state=f, now=lambda: now[0])
    now[0] += 3  # a *new process* 3s later reads the shared file
    browser.pace("alice", 5, 15, state=f, now=lambda: now[0], sleep=slept.append, rand=lambda a, b: 10.0)
    assert slept == [pytest.approx(7.0)]


# M9 ---------------------------------------------------------------------------
def test_m9_flow_failure_detail_keeps_charged():
    d = json.dumps({"status": "fail", "error": {"type": "https://gflow-cli.dev/errors/rate-limit",
                    "detail": "quota", "charged": "no", "exit_code": 40}})
    out = classify(40, d)
    assert isinstance(out, QuotaExhausted) and "charged: no" in out.detail


def test_m9_flow_success_meta_records_charged(tmp_path):
    (tmp_path / "v.mp4").write_bytes(b"x")
    data = {"status": "ok", "command": "video t2v", "local_path": str(tmp_path / "v.mp4"),
            "quoted_credits": 10, "charged": "yes", "request": {"model": "m"}}
    run = lambda argv, env, t: (0, json.dumps(data), "")  # noqa: E731
    out = FlowProvider(S(), runner=run).generate(GenRequest(kind="video", prompt="x"), "alice", tmp_path)
    assert out.meta["charged"] == "yes" and out.meta["quoted_credits"] == 10


# M10 --------------------------------------------------------------------------
def test_m10_unknown_model_estimate_label():
    e = pricing.estimate("mystery-model", GenRequest(kind="music", prompt="x"))
    assert e.known is False and "알 수 없음" in e.label()
    assert Estimate(0.08, 0.08, "m").label() == "$0.08"


# M11 --------------------------------------------------------------------------
def test_m11_updater_defers_while_job_holds_gate(tmp_path):
    from gemflow.gate import job_gate
    from tests.test_updater import mk

    u, *_ = mk(tmp_path)
    with job_gate():
        assert u.run()["result"] == "deferred"
    assert u.run()["result"] == "updated"


def test_m11_job_waits_for_updater_window(env, monkeypatch):
    from gemflow import gate

    r, store, provs, _ = env
    r.settings.gate_wait_s = 0.3
    with gate.update_window():
        res = r.run(job(store))
    assert res.status == "failed" and res.exit_code == 40 and "업데이트" in res.detail
    assert provs["gemini_web"].calls == []
    assert r.run(job(store, prompt="after")).status == "succeeded"
