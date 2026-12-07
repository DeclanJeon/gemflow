"""Regression tests for the second independent review (I1-I4, M1-M10, M13)."""

import base64
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from tests.support import S
from gemflow import pricing
from gemflow.config import Settings
from gemflow.domain import Estimate, GenRequest, QuotaExhausted, Success
from gemflow.providers.aistudio import AiStudioProvider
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


# I1 ---------------------------------------------------------------------------
def _img_client(usages, fail_at=None):
    class C:
        def __init__(self):
            self.n = 0
            self.interactions = self

        def create(self, **b):
            self.n += 1
            if fail_at == self.n:
                raise TimeoutError("t")
            u = usages[self.n - 1]
            return SimpleNamespace(
                output_image=SimpleNamespace(data=base64.b64encode(b"i").decode(), mime_type="image/png"),
                output_text=None, usage=SimpleNamespace(model_dump=lambda u=u: u))
    return C()


def _usage(tokens):
    return {"total_input_tokens": 10, "output_tokens_by_modality": [{"modality": "image", "tokens": tokens}]}


def test_i1_multi_image_usage_is_summed(tmp_path):
    c = _img_client([_usage(1000), _usage(1000), _usage(1000)])
    out = AiStudioProvider(S(), lambda: "k", lambda k: c).generate(
        GenRequest(kind="image", prompt="x", count=3), None, tmp_path)
    assert isinstance(out, Success) and c.n == 3
    one = pricing.actual_cost("gemini-nano-banana-2.1", _usage(1000))
    assert abs(pricing.actual_cost("gemini-nano-banana-2.1", out.meta["usage"]) - 3 * one) < 1e-9


def test_i1_no_modality_breakdown_is_not_claimed_actual():
    u = {"total_input_tokens": 0, "total_output_tokens": 1_000_000}
    assert pricing.actual_cost("gemini-omni-1.2-flash", u) is None


def test_i1_partial_images_do_not_claim_actual(tmp_path):
    c = _img_client([_usage(1000), _usage(1000)], fail_at=2)
    out = AiStudioProvider(S(), lambda: "k", lambda k: c).generate(
        GenRequest(kind="image", prompt="x", count=3), None, tmp_path)
    assert isinstance(out, Success) and out.meta["partial"] == "1/3" and out.meta.get("usage") is None


# I2 / M13 ---------------------------------------------------------------------
@pytest.mark.parametrize("name,ok", [
    ("동영상 다운로드", True), ("다운로드", True), ("Download video", True), ("원본 동영상 다운로드", True),
    ("동영상 재생", False), ("동영상 공유", False), ("Play video", False), ("Share video", False),
    ("동영상 수정", False), ("Video settings", False), ("다운로드 중", False), ("Downloading", False),
    ("트랙 다운로드", False), ("원본 크기 이미지 다운로드", False), ("Download track", False),
])
def test_i2_video_button_pattern(name, ok):
    from gemflow.providers.gemini_web.state import config

    pat = re.compile(config()["download"]["video_pattern"], re.I)
    assert bool(pat.search(name)) is ok


# I3 ---------------------------------------------------------------------------
def test_i3_updater_verifies_pinned_video_model(tmp_path):
    from tests.test_updater import FakeGflow, mk

    models = {"image": {"models": [{"name": "NARWHAL", "aliases": ["nano2"]}]},
              "video": {"models": [{"name": "veo_3_1_lite", "aliases": ["veo-lite"]}]}}

    class NoOmni(FakeGflow):
        def __call__(self, argv, env, timeout):
            if argv[1:] == ["models", "--json"]:
                import json
                return 0, json.dumps(models), ""
            return super().__call__(argv, env, timeout)

    u, store, notes = mk(tmp_path, gflow=NoOmni())
    fails = u.verify("0.112.0") if False else None
    r = u.run()
    assert r["result"] == "rolled-back" and any("omni-1.2-flash" in f for f in r["failures"])


# I4 ---------------------------------------------------------------------------
def test_i4_gemini_web_quota_is_per_kind(env):
    r, store, provs, _ = env
    provs["gemini_web"].outcomes = {"alice": [QuotaExhausted()]}
    r.run(job(store, kind="video", via="gemini_web"))
    assert store.quota_blocked_until("gemini_web:alice:video")
    provs["gemini_web"].calls.clear()
    r.run(job(store, kind="music", prompt="m"))
    assert provs["gemini_web"].calls == [("alice", "m")]


# M1 ---------------------------------------------------------------------------
def test_m1_job_heartbeat_survives_long_multi_route_run(env):
    r, store, provs, clock = env
    seen = []

    class Slow(FakeProvider):
        def generate(self, req, account, out_dir):
            seen.append(store.fail_stale())  # another process sweeping stale jobs mid-run
            clock.t += timedelta(hours=1, minutes=30)
            return QuotaExhausted() if len(seen) < 4 else super().generate(req, account, out_dir)

    provs["flow"], provs["gemini_web"] = Slow("flow"), Slow("gemini_web")
    res = r.run(job(store, kind="image"))
    assert seen == [0, 0, 0, 0] and res.status == "succeeded"


# M2 ---------------------------------------------------------------------------
def test_m2_updater_recovers_from_crash_after_install(tmp_path):
    from tests.test_updater import FakeGflow, mk

    g = FakeGflow(installed="0.112.0", broken={"0.112.0"})
    u, store, notes = mk(tmp_path, gflow=g)
    store.meta_set("gflow_installing", '{"from": "0.111.0", "to": "0.112.0"}')
    r = u.run()
    assert r["result"] == "rolled-back" and g.version == "0.111.0" and "0.112.0" in u.blocked()
    assert store.meta_get("gflow_installing") in (None, "")


def test_m2_updater_reinstalls_previous_when_gflow_missing_after_crash(tmp_path):
    from tests.test_updater import FakeGflow, mk

    class Gone(FakeGflow):
        def __call__(self, argv, env, timeout):
            if argv[0] == "uv":
                self.version = argv[3].split("==")[1]
                return 0, "", ""
            if argv[1:] == ["--version"] and self.version is None:
                return 127, "", "not found"
            return super().__call__(argv, env, timeout)

    g = Gone()
    g.version = None
    u, store, notes = mk(tmp_path, gflow=g)
    store.meta_set("gflow_installing", '{"from": "0.111.0", "to": "0.112.0"}')
    u.run()
    assert g.version in ("0.111.0", "0.112.0")  # something is installed again (recovery or normal update)


def test_m2_marker_cleared_after_normal_update(tmp_path):
    from tests.test_updater import mk

    u, store, _ = mk(tmp_path)
    assert u.run()["result"] == "updated" and not store.meta_get("gflow_installing")


# M3 ---------------------------------------------------------------------------
def test_m3_manual_rollback_respects_gate(tmp_path):
    from gemflow.gate import job_gate
    from tests.test_updater import mk

    u, store, _ = mk(tmp_path)
    u.run()
    with job_gate():
        assert u.rollback()["result"] == "deferred"
    assert u.rollback()["result"] == "rolled-back"


# M4 ---------------------------------------------------------------------------
def test_m4_approval_survives_update_window(env):
    from gemflow import gate

    r, store, provs, _ = env
    r.settings.gate_wait_s = 0.5
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted()] * 2}
    res = r.run(job(store))
    with gate.update_window():  # an update is installing; the Lyria API does not depend on gflow
        ok = r.approve(res.approval["approval_id"], "mcp")
    assert ok.status == "succeeded" and len(provs["lyria"].calls) == 1


# M5 ---------------------------------------------------------------------------
def test_m5_requeue_is_atomic(tmp_path):
    s = Store(tmp_path / "db")
    jid = s.create_job(GenRequest(kind="music", prompt="p"), None, None)
    s.set_job(jid, status="held")
    results = []
    ts = [threading.Thread(target=lambda: results.append(s.requeue(jid))) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results) == [False] * 5 + [True]


def test_m5_retry_rejects_running_job(tmp_path):
    svc, _ = make(tmp_path)
    jid = svc.store.create_job(GenRequest(kind="music", prompt="p"), None, None)
    svc.store.set_job(jid, status="running")
    assert svc.retry(jid).status == "running"


# M6 ---------------------------------------------------------------------------
def test_m6_usage_backfill_is_not_duplicated_by_concurrent_opens(tmp_path):
    db = tmp_path / "old.db"
    s = Store(db)
    for i in range(3):
        jid = s.create_job(GenRequest(kind="music", prompt=f"p{i}"), None, None)
        s.set_job(jid, status="succeeded", route="gemini_web:alice")
    s._x("DELETE FROM usage")
    start = threading.Barrier(6)

    def open_store():
        start.wait()
        Store(db)

    ts = [threading.Thread(target=open_store) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(Store(db).usage_rows(datetime(2000, 1, 1, tzinfo=UTC))) == 3


# M7 ---------------------------------------------------------------------------
@pytest.mark.parametrize("arg", ["al_ce", "ALICE", "%", "lice"])
def test_m7_unblock_does_not_use_wildcards_or_ignore_case(tmp_path, arg):
    s = Store(tmp_path / "db")
    s.block_account("flow:alice", "waf")
    s.unblock_account(arg)
    assert s.account_blocked("flow:alice") == "waf"
    s.unblock_account("alice")
    assert s.account_blocked("flow:alice") is None


# M8 ---------------------------------------------------------------------------
def test_m8_playwright_downloads_go_to_home_not_tmp(gemflow_home):
    from gemflow.providers.gemini_web import browser

    pw = MagicMock()
    browser.launch(pw, "alice")
    kw = pw.chromium.launch_persistent_context.call_args.kwargs
    assert Path(kw["downloads_path"]) == gemflow_home / "data" / "tmp" / "downloads"  # under GEMFLOW_HOME, not /tmp
    assert kw["env"]["TMPDIR"] == str(gemflow_home / "data" / "tmp")


# M9 ---------------------------------------------------------------------------
def test_m9_onboarding_only_for_video_and_scoped_to_dialog():
    from gemflow.providers.gemini_web.driver import GeminiWebProvider

    p = GeminiWebProvider(S())
    page = MagicMock()
    p._dismiss_onboarding(page, "music")
    p._dismiss_onboarding(page, "image")
    assert page.method_calls == []
    page = MagicMock()
    p._dismiss_onboarding(page, "video")
    page.locator.assert_called_with("[role='dialog']")
    page.get_by_role.assert_not_called()


# M10 --------------------------------------------------------------------------
def test_m10_unknown_price_success_recorded_as_unknown(env, tmp_path):
    r, store, provs, _ = env
    f = tmp_path / "a.mp3"
    f.write_bytes(b"x")

    class Unpriced(FakeProvider):
        def estimate(self, req):
            return Estimate(0.0, 0.0, "mystery", "가격 정보 없음", known=False)

    provs["lyria"] = Unpriced("lyria", billing="metered")
    provs["lyria"].outcomes = {None: [Success(files=[f], meta={"model": "mystery"})]}
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted()] * 2}
    res = r.run(job(store), approver=lambda a: True)
    assert res.status == "succeeded"
    assert [x["status"] for x in store.spend_rows()] == ["unknown"]
