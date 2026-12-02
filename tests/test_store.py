import json
from datetime import UTC, datetime, timedelta

from gemflow import artifacts
from gemflow.domain import Estimate, GenRequest
from gemflow.store import Store


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 2, tzinfo=UTC)

    def __call__(self):
        return self.t


def mk(tmp_path, clock=None):
    return Store(tmp_path / "db.sqlite", clock=clock or Clock())


def test_job_roundtrip_and_find_active(tmp_path):
    s = mk(tmp_path)
    req = GenRequest(kind="music", prompt="lofi")
    jid = s.create_job(req, via=None, account=None)
    job = s.get_job(jid)
    assert job["status"] == "queued" and GenRequest.from_json(job["request"]) == req
    assert s.find_active(req.digest()) == jid
    s.set_job(jid, status="succeeded")
    assert s.find_active(req.digest()) is None
    assert [j["id"] for j in s.list_jobs(10)] == [jid]


def test_consume_approval_once(tmp_path):
    s = mk(tmp_path)
    jid = s.create_job(GenRequest(kind="music", prompt="x"), None, None)
    aid = s.create_approval(jid, "d", "aistudio", "lyria-3.5", Estimate(0.08, 0.08, "lyria-3.5"), 900)
    assert s.consume_approval(aid, "mcp") is True
    assert s.consume_approval(aid, "mcp") is False
    assert s.get_approval(aid)["method"] == "mcp"


def test_consume_expired_approval_false(tmp_path):
    c = Clock()
    s = mk(tmp_path, c)
    jid = s.create_job(GenRequest(kind="music", prompt="x"), None, None)
    aid = s.create_approval(jid, "d", "aistudio", "m", Estimate(0.1, 0.1, "m"), 900)
    c.t += timedelta(seconds=901)
    assert s.consume_approval(aid, "cli-approve") is False


def test_quota_until(tmp_path):
    c = Clock()
    s = mk(tmp_path, c)
    assert s.quota_blocked_until("gemini_web:alice") is None
    s.set_quota_exhausted("gemini_web:alice", c.t + timedelta(hours=5))
    assert s.quota_blocked_until("gemini_web:alice") == c.t + timedelta(hours=5)
    c.t += timedelta(hours=6)
    assert s.quota_blocked_until("gemini_web:alice") is None


def test_block_account_roundtrip(tmp_path):
    s = mk(tmp_path)
    s.block_account("alice", "waf")
    assert s.account_blocked("alice") == "waf"
    s.unblock_account("alice")
    assert s.account_blocked("alice") is None
    s.block_account("flow:alice", "waf")
    s.block_account("gemini_web:alice", "x")
    s.block_account("flow:bob", "y")
    s.unblock_account("alice")  # clears every provider-scoped block of that account
    assert [b["account"] for b in s.block_rows()] == ["flow:bob"]


def test_spend_month_and_meta(tmp_path):
    s = mk(tmp_path)
    s.add_spend("j", "a", "lyria-3.5", 0.08, "estimated")
    s.add_spend("j", "b", "lyria-3.5", 0.08, "unknown")
    assert abs(s.month_spend() - 0.16) < 1e-9
    s.meta_set("k", "v")
    assert s.meta_get("k") == "v" and s.meta_get("x") is None


def test_artifact_sidecar_written(tmp_path):
    src = tmp_path / "raw.mp3"
    src.write_bytes(b"ID3")
    out = artifacts.save(tmp_path / "out", "abcdef1234", "aistudio", [src], {"prompt": "p"},
                         now=datetime(2026, 12, 2, 1, 2, 3))
    assert out[0].name == "20261202-010203_abcdef12_aistudio.mp3"
    assert out[0].read_bytes() == b"ID3"
    side = json.loads(out[0].with_suffix(".mp3.json").read_text())
    assert side["prompt"] == "p"


def test_store_reads_are_thread_safe_during_writes(tmp_path):
    """Readers must never see a half-finished transaction or get None/torn rows from the shared connection."""
    import threading

    s = mk(tmp_path)
    req = GenRequest(kind="music", prompt="p")
    jid = s.create_job(req, None, None)
    aid = s.create_approval(jid, "d", "aistudio", "m", Estimate(0.08, 0.08, "m"), 900)
    errors: list[str] = []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            try:
                a = s.get_approval(aid)
                assert a is not None and a["expires_at"], "torn approval row"
                assert s.get_job(jid)["digest"], "torn job row"
                s.approval_expired(a)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{type(e).__name__}: {e}")
                return

    def writer():
        for i in range(300):
            s.claim_approval(aid, "mcp", jid, "queued")  # begins/rolls back transactions on the shared connection
            s.set_job(jid, status="queued")

    readers = [threading.Thread(target=reader) for _ in range(6)]
    [t.start() for t in readers]
    w = threading.Thread(target=writer)
    w.start()
    w.join()
    stop.set()
    [t.join() for t in readers]
    assert errors == []
