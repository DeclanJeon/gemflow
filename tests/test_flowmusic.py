"""Flow Music routing contract: music tries Flow Music first, then Gemini web, then stops."""

import json

from click.testing import CliRunner

from gemflow import cli
from gemflow.config import Settings
from gemflow.domain import GenRequest, QuotaExhausted
from gemflow.router import Router
from gemflow.store import Store
from tests.fakes import FakeProvider
from tests.support import S


def make_router(tmp_path):
    s = S(output_dir=tmp_path / "out")
    store = Store(tmp_path / "db")
    provs = {
        "flow_music": FakeProvider("flow_music", unsupported="not signed in"),
        "gemini_web": FakeProvider("gemini_web"),
        "flow": FakeProvider("flow"),
        "aistudio": FakeProvider("aistudio", billing="metered"),
    }
    return Router(s, store, provs), store, provs


def test_default_config_puts_flow_music_first_and_music_has_no_metered_fallback():
    s = Settings()
    assert s.order["music"] == ["gemini_web", "flow_music"]
    assert "music" not in s.metered
    assert s.order["image"][0] == "gemini_web" and s.order["video"][0] == "gemini_web"


def test_music_plan_is_flow_music_accounts_then_gemini_accounts(tmp_path):
    router, _, _ = make_router(tmp_path)
    assert [r.key for r in router.plan(GenRequest(kind="music", prompt="p"), None, None)] == [
        "flow_music:alice", "flow_music:bob", "gemini_web:alice", "gemini_web:bob"]
    assert [r.key for r in router.plan(GenRequest(kind="music", prompt="p"), "flow_music", "bob")] == [
        "flow_music:bob"]


def test_music_ends_held_after_flow_music_and_gemini_are_exhausted(tmp_path):
    router, store, provs = make_router(tmp_path)
    provs["flow_music"].unsupported = None
    provs["flow_music"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    jid = store.create_job(GenRequest(kind="music", prompt="p"), None, None)
    res = router.run(jid)
    assert res.status == "held" and res.exit_code == 21
    assert res.approval is None


def test_cli_accepts_flow_music_via(tmp_path, monkeypatch):
    from tests.test_service import make

    svc, _ = make(tmp_path)
    monkeypatch.setattr(cli, "_service", lambda: svc)
    res = CliRunner().invoke(cli.main, ["music", "lofi", "--via", "flow_music", "--json"])
    assert res.exit_code != 2, res.output
    assert json.loads(res.output)["status"] in {"succeeded", "held", "failed"}



def test_music_model_override_does_not_silently_fall_through_to_gemini(tmp_path):
    from gemflow.providers.gemini_web.driver import GeminiWebProvider

    req = GenRequest(kind="music", prompt="p", model="lyria-3.5")
    assert "모델" in (GeminiWebProvider(S()).unsupported_reason(req) or "")



def test_cli_rejects_api_via_for_music_because_music_has_no_metered_fallback(tmp_path, monkeypatch):
    from tests.test_service import make

    svc, _ = make(tmp_path)
    monkeypatch.setattr(cli, "_service", lambda: svc)
    res = CliRunner().invoke(cli.main, ["music", "lofi", "--via", "api", "--json"])
    assert res.exit_code == 2
    assert "음악 API fallback" in res.output



def test_mcp_rejects_api_via_for_music():
    import asyncio
    import json as jsonlib

    from gemflow import mcp_server

    res = asyncio.run(mcp_server.server.call_tool("gemflow_music", {"prompt": "lofi", "via": "api"}))
    data = jsonlib.loads(res.content[0].text)
    assert data["status"] == "error"
    assert "음악 API fallback" in data["detail"]
