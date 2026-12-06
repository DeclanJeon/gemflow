import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from click.testing import CliRunner

from gemflow import cli
from gemflow.domain import GenRequest, QuotaExhausted, Success
from tests.test_service import make


def test_every_success_is_recorded_with_billing_and_credits(tmp_path):
    svc, provs = make(tmp_path)
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    provs["flow"].outcomes = {"alice": [Success(files=[f], meta={"model": "omni", "quoted_credits": 10})]}
    svc.submit(GenRequest(kind="video", prompt="v"))                 # flow: credits
    svc.submit(GenRequest(kind="music", prompt="m"))                 # gemini_web: subscription
    u = svc.usage(days=7)
    by = {r["route"]: r for r in u["by_route"]}
    assert by["flow:alice"]["runs"] == 1 and by["flow:alice"]["flow_credits"] == 10
    assert by["gemini_web:alice"]["runs"] == 1 and by["gemini_web:alice"]["usd"] == 0
    assert u["totals"]["runs"] == 2 and u["totals"]["flow_credits"] == 10


def test_api_cost_included_in_usage(tmp_path):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria is the metered music route
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted()] * 2}
    svc.submit(GenRequest(kind="music", prompt="m"), approver=lambda a: True)
    u = svc.usage(days=1)
    assert u["totals"]["usd"] == 0.08 and u["by_route"][0]["route"] == "lyria"


def test_failed_jobs_counted_separately(tmp_path):
    svc, provs = make(tmp_path)
    from gemflow.domain import UiDrift
    provs["gemini_web"].outcomes = {"alice": [UiDrift("x")]}
    svc.submit(GenRequest(kind="music", prompt="m"))
    assert svc.usage(days=1)["totals"]["failed"] == 1


def test_usage_window(tmp_path):
    svc, provs = make(tmp_path)
    svc.submit(GenRequest(kind="music", prompt="m"))
    svc.store.clock = lambda: datetime.now(UTC) + timedelta(days=10)
    assert svc.usage(days=7)["totals"]["runs"] == 0


def test_cli_usage_json(tmp_path, monkeypatch):
    svc, _ = make(tmp_path)
    svc.submit(GenRequest(kind="music", prompt="m"))
    monkeypatch.setattr(cli, "_service", lambda: svc)
    out = CliRunner().invoke(cli.main, ["usage", "--days", "7", "--json"])
    assert out.exit_code == 0 and json.loads(out.output)["totals"]["runs"] == 1


def test_sidecar_has_flow_credits(tmp_path):
    svc, provs = make(tmp_path)
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    provs["flow"].outcomes = {"alice": [Success(files=[f], meta={"model": "omni", "quoted_credits": 12})]}
    r = svc.submit(GenRequest(kind="video", prompt="v"))
    side = json.loads(Path(r.files[0] + ".json").read_text())
    assert side["flow_credits"] == 12


def test_usage_backfilled_from_existing_jobs(tmp_path):
    import sqlite3

    from gemflow.store import Store

    db = tmp_path / "old.db"
    s = Store(db)
    jid = s.create_job(GenRequest(kind="music", prompt="old"), None, None)
    s.set_job(jid, status="succeeded", route="gemini_web:alice")
    s._x("DELETE FROM usage")  # simulate a DB created before the usage table existed
    s2 = Store(db)
    assert [r["route"] for r in s2.usage_rows(datetime(2000, 1, 1, tzinfo=UTC))] == ["gemini_web:alice"]
    assert len(Store(db).usage_rows(datetime(2000, 1, 1, tzinfo=UTC))) == 1  # idempotent
