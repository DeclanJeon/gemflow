import asyncio
import json

from gemflow import mcp_server
from gemflow.domain import QuotaExhausted
from tests.test_service import make


def call(name, args):
    res = asyncio.run(mcp_server.server.call_tool(name, args))
    text = res.content[0].text
    return json.loads(text)


def test_tools_listed():
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {"gemflow_music", "gemflow_image", "gemflow_video", "gemflow_approve", "gemflow_job",
            "gemflow_retry", "gemflow_quota", "gemflow_spend"} <= names
    approve = next(t for t in asyncio.run(mcp_server.server.list_tools()) if t.name == "gemflow_approve")
    assert "동의" in approve.description


def test_music_needs_approval_then_approve(tmp_path, monkeypatch):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None  # API key present: Lyria leads for music
    provs["gemini_web"].outcomes = {"*": [QuotaExhausted(), QuotaExhausted()]}
    monkeypatch.setattr(mcp_server, "_svc", svc)
    r = call("gemflow_music", {"prompt": "lofi"})
    assert r["status"] == "needs_approval" and provs["lyria"].calls == []
    assert "사용자" in r["instruction"]
    ok = call("gemflow_approve", {"approval_id": r["approval"]["approval_id"]})
    assert ok["status"] == "succeeded"
    assert svc.store.get_approval(r["approval"]["approval_id"])["method"] == "mcp"


def test_image_success(tmp_path, monkeypatch):
    svc, provs = make(tmp_path)
    monkeypatch.setattr(mcp_server, "_svc", svc)
    r = call("gemflow_image", {"prompt": "cat", "count": 2, "via": "flow"})
    assert r["status"] == "succeeded" and r["files"]


def test_mcp_cli_chooses_transport(monkeypatch):
    from click.testing import CliRunner

    from gemflow import cli, mcp_server

    seen = []
    monkeypatch.setattr(mcp_server, "run", lambda transport="stdio", host="127.0.0.1", port=18792: seen.append((transport, host, port)))
    assert CliRunner().invoke(cli.main, ["mcp"]).exit_code == 0
    assert CliRunner().invoke(cli.main, ["mcp", "--transport", "http", "--port", "18999"]).exit_code == 0
    assert seen == [("stdio", "127.0.0.1", 18792), ("http", "127.0.0.1", 18999)]
    assert CliRunner().invoke(cli.main, ["mcp", "--transport", "http", "--host", "0.0.0.0"]).exit_code != 0  # loopback only


def test_mcp_run_http_uses_streamable_http_on_loopback(monkeypatch):
    from gemflow import mcp_server

    calls = []
    monkeypatch.setattr(mcp_server.server, "run", lambda transport, **kw: calls.append((transport, kw)))
    mcp_server.run("http", "127.0.0.1", 18792)
    transport, kw = calls[0]
    assert transport == "streamable-http" and kw["host"] == "127.0.0.1" and kw["port"] == 18792
    assert kw["transport_security"].enable_dns_rebinding_protection is True
    assert "127.0.0.1:18792" in kw["transport_security"].allowed_hosts
