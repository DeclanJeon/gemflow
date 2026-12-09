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


def test_mcp_run_http_serves_gemflow_and_gflow_on_loopback_with_rebinding_guard(monkeypatch):
    import sys
    from pathlib import Path

    import uvicorn
    from starlette.testclient import TestClient

    from gemflow import mcp_server
    from gemflow.mcp_bridge import StdioBridge

    fake = str(Path(__file__).parent / "fixtures" / "mcp" / "fake_gflow_server.py")
    monkeypatch.setattr(mcp_server, "gflow_bridge", lambda: StdioBridge(sys.executable, [fake], start_timeout=30))
    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, **kw: seen.update(app=app, host=host, port=port))
    mcp_server.run("http", "127.0.0.1", 18792)
    assert seen["host"] == "127.0.0.1" and seen["port"] == 18792
    paths = {getattr(r, "path", "") for r in seen["app"].routes}
    assert {"/mcp", "/gflow/mcp"} <= paths
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
    hdr = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    try:
        with TestClient(seen["app"], base_url="http://127.0.0.1:18792") as c:
            assert c.post("/mcp", json=init, headers={**hdr, "Host": "evil.com"}).status_code == 421
            ok = c.post("/gflow/mcp", json=init, headers=hdr)
            assert ok.status_code == 200
            sid = ok.headers["mcp-session-id"]
            c.post("/gflow/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                   headers={**hdr, "mcp-session-id": sid})
            r = c.post("/gflow/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                       headers={**hdr, "mcp-session-id": sid})
            body = r.text.split("data:")[-1] if "data:" in r.text else r.text
            import json as _j

            names = [t["name"] for t in _j.loads(body)["result"]["tools"]]
            assert names and all(n.startswith("gflow_") for n in names)
        assert mcp_server.server.bridge is None  # /mcp stays gemflow-only: no duplicate gflow tools
    finally:
        mcp_server.server.bridge = None
