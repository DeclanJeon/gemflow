"""Phase 2: one shared gflow MCP process behind gemflow's HTTP server."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from gemflow.mcp_bridge import BridgeError, StdioBridge

FAKE = str(Path(__file__).parent / "fixtures" / "mcp" / "fake_gflow_server.py")


@pytest.fixture
def bridge():
    b = StdioBridge(sys.executable, [FAKE], start_timeout=30, call_timeout=30)
    yield b
    b.close()


def _text(res) -> str:
    return " ".join(c.text for c in res.content if getattr(c, "text", None))


def test_lists_and_calls_through_one_process(bridge):
    assert {"gflow_echo", "gflow_crash"} <= bridge.names()
    a = _text(bridge.call_tool("gflow_echo", {"text": "a"}))
    b = _text(bridge.call_tool("gflow_echo", {"text": "b"}))
    assert a.startswith("a|pid=") and a.split("pid=")[1] == b.split("pid=")[1]  # same upstream process
    assert bridge.schema("gflow_echo")["properties"]["text"]["type"] == "string"


def test_restarts_after_upstream_dies(bridge):
    first = _text(bridge.call_tool("gflow_echo", {"text": "x"})).split("pid=")[1]
    with pytest.raises(Exception):
        bridge.call_tool("gflow_crash", {})
    for _ in range(50):
        if not bridge.alive():
            break
        import time

        time.sleep(0.1)
    second = _text(bridge.call_tool("gflow_echo", {"text": "y"})).split("pid=")[1]
    assert second != first


def test_bad_command_raises_bridge_error():
    b = StdioBridge("/nonexistent/gflow", ["mcp", "run"], start_timeout=10)
    with pytest.raises(BridgeError):
        b.list_tools()
    assert b.names() == set()


def test_gemflow_server_merges_proxied_tools(bridge, monkeypatch):
    from gemflow import mcp_server

    monkeypatch.setattr(mcp_server.server, "bridge", bridge)
    names = [t.name for t in asyncio.run(mcp_server.server.list_tools())]
    assert "gemflow_image" in names and "gflow_echo" in names
    res = asyncio.run(mcp_server.server.call_tool("gflow_echo", {"text": "hi"}))
    assert _text(res).startswith("hi|pid=")
    assert mcp_server.server._tool_input_schema("gflow_echo")["required"] == ["text"]


def test_gflow_only_server_exposes_only_proxied_tools(bridge):
    from gemflow import mcp_server

    only = mcp_server.gflow_only_server(bridge)
    names = [t.name for t in asyncio.run(only.list_tools())]
    assert names and all(n.startswith("gflow_") for n in names) and "gemflow_image" not in names


def test_upstream_failure_keeps_own_tools(monkeypatch):
    from gemflow import mcp_server

    monkeypatch.setattr(mcp_server.server, "bridge", StdioBridge("/nonexistent/gflow", [], start_timeout=5))
    names = [t.name for t in asyncio.run(mcp_server.server.list_tools())]
    assert "gemflow_image" in names and not any(n.startswith("gflow_") for n in names)


def test_restarts_when_the_upstream_program_is_updated(tmp_path):
    import shutil

    script = tmp_path / "server.py"
    shutil.copy(FAKE, script)
    b = StdioBridge(sys.executable, [str(script)], start_timeout=30, call_timeout=30, watch=str(script))
    try:
        first = _text(b.call_tool("gflow_echo", {"text": "a"})).split("pid=")[1]
        same = _text(b.call_tool("gflow_echo", {"text": "b"})).split("pid=")[1]
        assert first == same
        import os
        import time

        st = script.stat()
        os.utime(script, (st.st_atime, st.st_mtime + 10))  # gflow was upgraded (new files on disk)
        after = _text(b.call_tool("gflow_echo", {"text": "c"})).split("pid=")[1]
        assert after != first
    finally:
        b.close()
