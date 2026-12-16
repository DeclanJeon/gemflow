"""Tests for generic Google Flow Tools (applet flow-sdk runner)."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from gemflow.flow_tools import (
    FLOW_TOOLS,
    FlowToolError,
    build_options,
    resolve_op,
    resolve_tool,
    run_generate,
    save_outputs,
)


class FakeApplet:
    def __init__(self, gen_result=None, media_b64=None, url=None):
        self.gen_result = gen_result if gen_result is not None else {"mediaId": "m-1"}
        self._media_b64 = media_b64 or {"base64": base64.b64encode(b"PNGDATA").decode(), "mimeType": "image/png"}
        self._url = url or "https://flow-content.google/x.png"
        self.uploads: list[tuple[int, str, str]] = []
        self.calls: list[tuple[str, dict]] = []
        self.evals: list[tuple[str, object]] = []

    def upload(self, b64: str, mime: str, name: str) -> str:
        self.uploads.append((len(b64), mime, name))
        return f"u-{len(self.uploads)}"

    def generate(self, op: str, options: dict) -> dict:
        self.calls.append((op, options))
        return self.gen_result

    def media_url(self, media_id: str) -> str:
        return self._url

    def media_base64(self, media_id: str) -> dict:
        return self._media_b64

    def evaluate(self, script: str, arg=None):
        self.evals.append((script, arg))
        return None


def test_catalog_has_recon_tools_and_resolves_by_slug_uuid_name():
    assert len(FLOW_TOOLS) == 13
    assert len({t.tool_id for t in FLOW_TOOLS.values()}) == 13
    for slug in ("image-editor", "storyboard-studio", "grid-architect", "scout360", "image-extract"):
        assert slug in FLOW_TOOLS
    assert resolve_tool("image-editor").tool_id == "1b12bbd4-51d7-4c76-8b62-24ac2473e07e"
    assert resolve_tool("1b12bbd4-51d7-4c76-8b62-24ac2473e07e").slug == "image-editor"
    assert resolve_tool("Image Editor").slug == "image-editor"
    with pytest.raises(FlowToolError):
        resolve_tool("nope-tool")


def test_resolve_op_aliases():
    assert resolve_op("image") == "image"
    assert resolve_op("image_layers") == "imageLayers"
    assert resolve_op("layers") == "imageLayers"
    assert resolve_op("svg_layers") == "svgLayers"
    assert resolve_op("svg") == "svgLayers"
    assert resolve_op("video") == "video"
    assert resolve_op("video_experimental") == "videoExperimental"
    assert resolve_op("text") == "text"
    with pytest.raises(FlowToolError):
        resolve_op("nope")


def test_build_options_maps_per_op_and_args_override():
    assert build_options("image", prompt="a cat", source_media_id="s1", ref_media_ids=("r1",)) == {
        "prompt": "a cat", "referenceImageMediaIds": ["s1", "r1"]
    }
    assert build_options("imageLayers", prompt="split", source_media_id="s1") == {
        "prompt": "split", "mediaId": "s1"
    }
    assert build_options("svgLayers", prompt="poster", source_media_id="s1", ref_media_ids=("r1",)) == {
        "prompt": "poster", "baseImageMediaId": "s1", "referenceImageMediaIds": ["r1"]
    }
    assert build_options("video", prompt="pan", source_media_id="s1", source_is_video=False) == {
        "prompt": "pan", "firstFrameImageMediaId": "s1"
    }
    assert build_options("video", prompt="continue", source_media_id="v1", source_is_video=True) == {
        "prompt": "continue", "sourceVideoMediaId": "v1"
    }
    opts = build_options("image", prompt="a cat", args={"aspectRatio": "3:4", "prompt": "override"})
    assert opts == {"prompt": "override", "aspectRatio": "3:4"}
    with pytest.raises(FlowToolError):
        build_options("text", source_media_id="s1")


def test_run_generate_uploads_source_ref_and_saves_media(tmp_path: Path):
    src = tmp_path / "src.png"
    src.write_bytes(b"img")
    ref = tmp_path / "ref.png"
    ref.write_bytes(b"ref")
    applet = FakeApplet(gen_result={"mediaId": "m-1", "mimeType": "image/png"})
    out = run_generate(
        applet, resolve_tool("image-editor"), "image", prompt="make it pop",
        source=str(src), refs=(str(ref),), out_dir=tmp_path / "out",
    )
    assert out["status"] == "succeeded"
    assert out["tool"] == "image-editor"
    assert out["op"] == "image"
    assert out["options"]["prompt"] == "make it pop"
    assert out["options"]["referenceImageMediaIds"] == ["u-1", "u-2"]
    assert applet.calls == [("image", out["options"])]
    assert len(out["files"]) == 1
    saved = Path(out["files"][0])
    assert saved.is_file() and saved.read_bytes() == b"PNGDATA"
    assert saved.suffix == ".png"


def test_run_generate_saves_svg_layers_and_text_and_uploads(tmp_path: Path):
    applet = FakeApplet(gen_result={
        "svgCode": "<svg></svg>",
        "layers": [{"displayName": "bg", "mimeType": "image/png", "imageUri": "data:image/png;base64," +
                    base64.b64encode(b"L0").decode()}],
    })
    out = run_generate(
        applet, resolve_tool("image-editor"), "svg_layers", prompt="poster",
        out_dir=tmp_path / "out",
    )
    assert applet.calls[0][0] == "svgLayers"
    names = [Path(f).name for f in out["files"]]
    assert any(n.endswith(".svg") for n in names)
    assert any("_00" in n for n in names)

    applet2 = FakeApplet(gen_result={"text": "hello script"})
    out2 = run_generate(applet2, resolve_tool("storyboard-studio"), "text", prompt="write", out_dir=tmp_path / "out2")
    assert applet2.calls[0][0] == "text"
    assert Path(out2["files"][0]).read_text() == "hello script"


def test_save_outputs_uses_fetch_when_no_base64(tmp_path: Path):
    applet = FakeApplet()
    fetched: list[tuple[str, Path]] = []

    def fake_fetch(url: str, dest: Path) -> Path:
        fetched.append((url, dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"FETCHED")
        return dest

    got = save_outputs(applet, {"imageUri": "https://cdn/x.png"}, tmp_path / "o", stem="s", fetch=fake_fetch)
    assert got["files"] and Path(got["files"][0]).read_bytes() == b"FETCHED"
    assert fetched[0][0] == "https://cdn/x.png"


def test_cli_flow_tool_list_and_run(monkeypatch, tmp_path: Path):
    from gemflow import cli

    r = CliRunner().invoke(cli.main, ["flow-tool", "list", "--json"])
    assert r.exit_code == 0, r.output
    rows = json.loads(r.output)
    assert len(rows) == 13 and any(x["slug"] == "image-editor" for x in rows)

    class FakeSession:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return FakeApplet(gen_result={"text": "draft script"})

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("gemflow.flow_tools.FlowToolSession", FakeSession)
    monkeypatch.setattr("gemflow.providers.flow.flow_pace", lambda *a, **kw: None)
    monkeypatch.setattr(cli, "_service_settings_for_test", None, raising=False)

    # Ensure settings has an account and no real gate waiting
    from gemflow.config import Settings

    monkeypatch.setattr("gemflow.config.Settings.load", classmethod(lambda cls: Settings(accounts=["alice"])))
    r2 = CliRunner().invoke(
        cli.main,
        ["flow-tool", "run", "storyboard-studio", "--project", "p1", "--op", "text",
         "--prompt", "write a storyboard", "--out-dir", str(tmp_path / "out"), "--json"],
    )
    assert r2.exit_code == 0, r2.output
    data = json.loads(r2.output)
    assert data["status"] == "succeeded" and data["op"] == "text"
    assert data["result"]["text"] == "draft script"


def test_mcp_registers_flow_tool() -> None:
    import asyncio

    from gemflow.mcp_server import server

    names = {t.name for t in asyncio.run(server.list_tools())}
    assert "gemflow_flow_tool" in names
