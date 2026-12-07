import json
import threading
import time
from datetime import UTC, datetime, timedelta

from click.testing import CliRunner

from tests.support import S
from gemflow import cli
from gemflow.config import Settings
from gemflow.domain import GenRequest, QuotaExhausted
from gemflow.router import Router
from gemflow.service import Service
from gemflow.store import Store
from tests.fakes import FakeProvider


def make(tmp_path, gemini=None):
    s = S(output_dir=tmp_path / "out")
    s.metered["music"] = "lyria"  # explicit legacy config: approval tests still exercise the metered gate
    store = Store(tmp_path / "db")
    provs = {"gemini_web": gemini or FakeProvider("gemini_web"), "flow": FakeProvider("flow"),
             "flow_music": FakeProvider("flow_music", unsupported="Flow Music 로그인 필요"),
             "aistudio": FakeProvider("aistudio", billing="metered"),
             "lyria": FakeProvider("lyria", billing="metered", unsupported="GEMINI_API_KEY 없음")}  # no key = falls through to the Gemini app
    return Service(s, store, Router(s, store, provs)), provs


class SlowProvider(FakeProvider):
    def __init__(self, gate):
        super().__init__("gemini_web")
        self.gate = gate

    def generate(self, req, account, out_dir):
        self.gate.wait(5)
        return super().generate(req, account, out_dir)


def test_duplicate_running_returns_same_job(tmp_path):
    gate = threading.Event()
    svc, provs = make(tmp_path, SlowProvider(gate))
    req = GenRequest(kind="music", prompt="same")
    first = svc.submit_background(req, None, None, wait_s=0.2)
    assert first.status == "running"
    second = svc.submit_background(req, None, None, wait_s=0.2)
    assert second.job_id == first.job_id
    gate.set()
    for _ in range(50):
        if svc.job(first.job_id).status == "succeeded":
            break
        time.sleep(0.05)
    assert svc.job(first.job_id).status == "succeeded" and len(provs["gemini_web"].calls) == 1


def test_background_returns_result_when_fast(tmp_path):
    svc, _ = make(tmp_path)
    r = svc.submit_background(GenRequest(kind="music", prompt="x"), None, None, wait_s=5)
    assert r.status == "succeeded" and r.files


def test_needs_approval_resubmit_reuses_and_expired_is_held(tmp_path):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    req = GenRequest(kind="music", prompt="y")
    a = svc.submit(req)
    assert a.status == "needs_approval"
    b = svc.submit(req)
    assert b.job_id == a.job_id and b.approval["approval_id"] == a.approval["approval_id"]
    svc.store.clock = lambda: datetime.now(UTC) + timedelta(minutes=20)
    c = svc.submit(req)
    assert c.job_id != a.job_id and svc.job(a.job_id).status == "held"


def test_retry_held_job(tmp_path):
    svc, provs = make(tmp_path)
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    r = svc.submit(GenRequest(kind="music", prompt="z"), approver=lambda a: False)
    assert r.status == "held"
    svc.store.clear_quota()
    assert svc.retry(r.job_id).status == "succeeded"


def test_cli_music_noninteractive_needs_approval_exit20(tmp_path, monkeypatch):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    monkeypatch.setattr(cli, "_service", lambda: svc)
    res = CliRunner().invoke(cli.main, ["music", "lofi", "--json"])
    assert res.exit_code == 20, res.output
    data = json.loads(res.output)
    assert data["status"] == "needs_approval" and provs["lyria"].calls == []
    res2 = CliRunner().invoke(cli.main, ["approve", data["approval"]["approval_id"], "--json"])
    assert res2.exit_code == 0 and json.loads(res2.output)["status"] == "succeeded"
    assert svc.store.get_approval(data["approval"]["approval_id"])["method"] == "cli-approve"


def test_cli_image_options_reach_request(tmp_path, monkeypatch):
    svc, provs = make(tmp_path)
    monkeypatch.setattr(cli, "_service", lambda: svc)
    res = CliRunner().invoke(cli.main, ["image", "cat", "--aspect", "1:1", "-n", "2", "--via", "flow",
                                        "--account", "bob", "--json"])
    assert res.exit_code == 0, res.output
    assert provs["flow"].calls == [("bob", "cat")]
    job = svc.store.get_job(json.loads(res.output)["job_id"])
    assert GenRequest.from_json(job["request"]).count == 2


def test_cli_unblock_and_quota(tmp_path, monkeypatch):
    svc, _ = make(tmp_path)
    svc.store.block_account("flow:alice", "waf")
    monkeypatch.setattr(cli, "_service", lambda: svc)
    out = CliRunner().invoke(cli.main, ["quota", "--json"]).output
    assert json.loads(out)["blocked_accounts"][0]["account"] == "flow:alice"
    assert CliRunner().invoke(cli.main, ["unblock", "alice"]).exit_code == 0
    assert svc.store.account_blocked("flow:alice") is None
