"""Regression tests for the final-review findings (C1, I1-I6)."""

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from tests.support import S
from gemflow.config import Settings
from gemflow.domain import GenRequest, QuotaExhausted, Success, Transient, UiDrift
from gemflow.providers.gemini_web.state import classify
from gemflow.router import Router
from gemflow.service import Service
from gemflow.store import Store
from tests.fakes import FakeProvider
from tests.test_service import SlowProvider, make


# C1 ---------------------------------------------------------------------------
def test_c1_gemini_reset_time_does_not_break_next_run(tmp_path):
    q = classify("사용량 한도에 도달했습니다. 오후 3:10에 다시 사용할 수 있습니다.",
                 "https://gemini.google.com/app", datetime.now().astimezone())
    svc, provs = make(tmp_path)
    provs["gemini_web"].outcomes = {"alice": [q]}
    assert svc.submit(GenRequest(kind="music", prompt="a")).route == "gemini_web:bob"
    assert svc.submit(GenRequest(kind="music", prompt="b")).route == "gemini_web:bob"
    assert svc.quota()["exhausted_routes"]


def test_c1_store_accepts_naive_until(tmp_path):
    s = Store(tmp_path / "db")
    s.set_quota_exhausted("x", datetime.now() + timedelta(hours=1))
    assert s.quota_blocked_until("x") is not None


# I1 ---------------------------------------------------------------------------
def test_i1_concurrent_submit_creates_one_job(tmp_path, monkeypatch):
    gate = threading.Event()
    svc, provs = make(tmp_path, SlowProvider(gate))
    orig = GenRequest.digest

    def slow_digest(self):
        time.sleep(0.05)
        return orig(self)

    monkeypatch.setattr(GenRequest, "digest", slow_digest)
    req = GenRequest(kind="music", prompt="dup")
    results = []
    ts = [threading.Thread(target=lambda: results.append(svc.submit_background(req, None, None, 0.3)))
          for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    gate.set()
    assert results[0].job_id == results[1].job_id
    time.sleep(0.3)
    assert len(provs["gemini_web"].calls) == 1


# I2 ---------------------------------------------------------------------------
def test_i2_retry_supersedes_old_approval(tmp_path):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted()] * 4}
    a = svc.submit(GenRequest(kind="music", prompt="p"))
    svc.store.clear_quota()
    b = svc.retry(a.job_id)
    old, new = a.approval["approval_id"], b.approval["approval_id"]
    assert old != new
    assert svc.approve(old, "mcp").status == "rejected"
    assert svc.approve(new, "mcp").status == "succeeded"
    assert len(provs["lyria"].calls) == 1


def test_i2_concurrent_approve_same_job_calls_once(tmp_path, monkeypatch):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted()] * 2}
    a = svc.submit(GenRequest(kind="music", prompt="p"))
    # forge a second live approval for the same job (as a race would)
    from gemflow.domain import Estimate
    job = svc.store.get_job(a.job_id)
    second = svc.store.create_approval(a.job_id, job["digest"], "lyria", "m", Estimate(0.08, 0.08, "m"), 900)
    out = []
    ts = [threading.Thread(target=lambda x=x: out.append(svc.approve(x, "mcp")))
          for x in (a.approval["approval_id"], second)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(r.status for r in out) == ["rejected", "succeeded"]
    assert len(provs["lyria"].calls) == 1


# I3 ---------------------------------------------------------------------------
def test_i3_metered_drift_records_unknown_spend(tmp_path):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted()] * 2}
    provs["lyria"].outcomes = {None: [UiDrift("no output")]}
    r = svc.submit(GenRequest(kind="music", prompt="p"), approver=lambda a: True)
    assert r.status == "failed"
    assert [x["status"] for x in svc.store.spend_rows()] == ["unknown"]


def test_i3_aistudio_partial_images_kept(tmp_path):
    import base64
    from types import SimpleNamespace

    from gemflow.providers.aistudio import AiStudioProvider

    class C:
        def __init__(self):
            self.n = 0
            self.interactions = self

        def create(self, **b):
            self.n += 1
            if self.n == 2:
                raise TimeoutError("t")
            return SimpleNamespace(output_image=SimpleNamespace(data=base64.b64encode(b"i").decode(),
                                                                mime_type="image/png"), output_text=None, usage=None)

    out = AiStudioProvider(S(), lambda: "k", lambda k: C()).generate(
        GenRequest(kind="image", prompt="x", count=3), None, tmp_path)
    assert isinstance(out, Success) and len(out.files) == 1 and out.meta["partial"] == "1/3"


# I4 ---------------------------------------------------------------------------
NOW = datetime(2026, 12, 2, 1, 0).astimezone()


@pytest.mark.parametrize("text", [
    "문제가 발생했습니다. 나중에 다시 시도해 주세요.",
    "Something went wrong. Please try again later.",
])
def test_i4_generic_error_is_transient_not_quota(text):
    assert isinstance(classify(text, "https://gemini.google.com/app", NOW), Transient)


@pytest.mark.parametrize("text", [
    "개인정보처리방침이 업데이트되었습니다",
    "Gemini 앱 정책 안내",
    "captcha 우회 방법 정리",
    "API quota 계산기 만들기",
])
def test_i4_ordinary_text_is_not_a_state(text):
    assert classify(text, "https://gemini.google.com/app", NOW) is None


def test_i4_google_sorry_page_is_blocked():
    from gemflow.domain import Blocked
    assert isinstance(classify("", "https://www.google.com/sorry/index?continue=x", NOW), Blocked)


# I5 ---------------------------------------------------------------------------
class Boom(FakeProvider):
    def generate(self, req, account, out_dir):
        raise KeyboardInterrupt


def test_i5_interrupt_marks_job_failed(tmp_path):
    svc, provs = make(tmp_path, Boom("gemini_web"))
    with pytest.raises(KeyboardInterrupt):
        svc.submit(GenRequest(kind="music", prompt="p"))
    job = svc.store.list_jobs(1)[0]
    assert job["status"] == "failed" and svc.store.active_count() == 0


def test_i5_stale_running_not_counted_active(tmp_path):
    store = Store(tmp_path / "db")
    jid = store.create_job(GenRequest(kind="music", prompt="p"), None, None)
    store.set_job(jid, status="running")
    store.clock = lambda: datetime.now(UTC) + timedelta(hours=3)
    assert store.active_count() == 0
    assert store.get_job(jid)["status"] == "failed"


# I6 ---------------------------------------------------------------------------
def test_i6_failed_rollback_is_reported(tmp_path):
    from tests.test_updater import FakeGflow, mk

    class Flaky(FakeGflow):
        def __call__(self, argv, env, timeout):
            if argv[0] == "uv" and argv[3].endswith("0.111.0"):
                return 1, "", "network"
            return super().__call__(argv, env, timeout)

    g = Flaky(broken={"0.112.0"})
    u, store, notes = mk(tmp_path, gflow=g)
    r = u.run()
    assert r["result"] == "rollback-failed"
    assert any("되돌리기 실패" in n for n in notes)


def test_i6_missing_gflow_reported(tmp_path):
    from tests.test_updater import FakeGflow, mk

    class Gone(FakeGflow):
        def __call__(self, argv, env, timeout):
            if argv[1:] == ["--version"]:
                return 127, "", "not found"
            return super().__call__(argv, env, timeout)

    u, store, notes = mk(tmp_path, gflow=Gone())
    assert u.run()["result"] == "gflow-missing" and notes
