"""Tests for extended Google Flow operations (gflow-cli 0.119+ integration)."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from gemflow.config import Settings
from gemflow.flow_ops import FlowOps
from gemflow.providers.flow import CONTRACT


def _settings(tmp_path: Path, accounts: list[str] | None = None) -> Settings:
    return Settings(
        accounts=accounts if accounts is not None else ["main", "alt"],
        output_dir=tmp_path / "out",
        gflow_bin="gflow",
    )


def test_contract_includes_new_flow_commands() -> None:
    expected = {
        ("image", "svg"),
        ("image", "layers"),
        ("image", "upload"),
        ("video", "edit"),
        ("video", "extend"),
        ("video", "upscale"),
        ("character", "create"),
        ("character", "list"),
        ("character", "show"),
        ("character", "rm"),
        ("character", "voices"),
        ("voice", "tts"),
        ("scene", "create"),
        ("scene", "show"),
        ("instructions", "list"),
        ("instructions", "add"),
        ("credits", "user"),
        ("credits", "list"),
    }
    assert expected.issubset(CONTRACT.keys())


def test_no_accounts_returns_failed(tmp_path: Path) -> None:
    ops = FlowOps(_settings(tmp_path, accounts=[]), use_gate=False)
    res = ops.image_svg("minimalist poster")
    assert res["status"] == "failed"
    assert "계정" in res["detail"]


def test_image_svg_builds_argv_and_parses_json(tmp_path: Path) -> None:
    img = tmp_path / "base.png"
    img.write_bytes(b"png")
    ref = tmp_path / "ref.png"
    ref.write_bytes(b"png")
    seen: list[list[str]] = []

    def runner(argv, env, timeout):
        seen.append(argv)
        return 0, json.dumps({"svg_path": str(tmp_path / "out.svg"), "layers": ["a.png"]}), ""

    ops = FlowOps(_settings(tmp_path), runner=runner, use_gate=False)
    res = ops.image_svg(
        "coffee poster",
        image=str(img),
        refs=(str(ref),),
        aspect="3:4",
        embed=True,
        project="proj-1",
        account="alt",
    )
    assert res["status"] == "succeeded"
    assert res["route"] == "flow:alt"
    assert res["data"]["svg_path"].endswith("out.svg")
    argv = seen[0]
    assert argv[1:4] == ["image", "svg", "coffee poster"]
    assert "--image" in argv and str(img) in argv
    assert "--ref" in argv and str(ref) in argv
    assert "--aspect" in argv and "3:4" in argv
    assert "--embed" in argv
    assert "--project" in argv and "proj-1" in argv
    assert "--profile" in argv and "alt" in argv
    assert "--json" in argv


def test_image_layers_and_upload(tmp_path: Path) -> None:
    src = tmp_path / "hero.png"
    src.write_bytes(b"png")
    seen: list[list[str]] = []

    def runner(argv, env, timeout):
        seen.append(argv)
        if argv[1:3] == ["image", "layers"]:
            return 0, json.dumps({"layers": ["00.png", "01.png"]}), ""
        if argv[1:3] == ["image", "upload"]:
            return 0, json.dumps({"media_id": "11111111-2222-3333-4444-555555555555"}), ""
        return 1, "", "unexpected"

    ops = FlowOps(_settings(tmp_path), runner=runner, use_gate=False)
    r1 = ops.image_layers(str(src), prompt="split bg and subject", project="p1")
    assert r1["status"] == "succeeded"
    assert seen[0][1:4] == ["image", "layers", str(src)]
    assert "--prompt" in seen[0]

    r2 = ops.image_upload(str(src), project="p1")
    assert r2["status"] == "succeeded"
    assert r2["data"]["media_id"] == "11111111-2222-3333-4444-555555555555"
    assert seen[1][1:4] == ["image", "upload", str(src)]


def test_video_edit_extend_upscale(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"mp4")
    seen: list[list[str]] = []

    def runner(argv, env, timeout):
        seen.append(argv)
        return 0, json.dumps({"local_path": str(tmp_path / "done.mp4")}), ""

    ops = FlowOps(_settings(tmp_path), runner=runner, use_gate=False)
    r_edit = ops.video_edit(str(clip), "add rain", model="omni-1.2", aspect="16:9", resolution="720p", max_credits=20)
    assert r_edit["status"] == "succeeded"
    assert seen[0][1:5] == ["video", "edit", str(clip), "add rain"]
    assert "--max-credits" in seen[0] and "20" in seen[0]

    r_ext = ops.video_extend(str(clip), "camera pans up", duration=5, max_credits=20, project="p1")
    assert r_ext["status"] == "succeeded"
    assert seen[1][1:5] == ["video", "extend", str(clip), "camera pans up"]
    assert "--duration" in seen[1] and "5" in seen[1]
    assert "--yes" in seen[1]

    r_up = ops.video_upscale("11111111-2222-3333-4444-555555555555", scale="1080p", project="p1")
    assert r_up["status"] == "succeeded"
    assert seen[2][1:4] == ["video", "upscale", "11111111-2222-3333-4444-555555555555"]
    assert "--scale" in seen[2] and "1080p" in seen[2]


def test_character_voice_scene_instructions_credits(tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def runner(argv, env, timeout):
        seen.append(argv)
        if argv[1] == "instructions" and argv[2] != "list":
            return 0, "ok\n", ""
        return 0, json.dumps({"ok": True, "cmd": argv[1:3]}), ""

    ops = FlowOps(_settings(tmp_path), runner=runner, use_gate=False)
    assert ops.character_create("p1", "Mina", face_prompt="warm smile", voice="Charon")["status"] == "succeeded"
    assert ops.character_list("p1")["status"] == "succeeded"
    assert ops.character_show("p1", name="Mina")["status"] == "succeeded"
    assert ops.character_rm("p1", name="Mina")["status"] == "succeeded"
    assert ops.character_voices()["status"] == "succeeded"
    assert ops.voice_tts("hello", str(tmp_path / "hi.mp3"))["status"] == "succeeded"
    assert ops.scene_create("p1", ("wf1:0-5", "wf2"), out_file=str(tmp_path / "scene.mp4"))["status"] == "succeeded"
    assert ops.scene_show("p1", "sc-1")["status"] == "succeeded"
    assert ops.instructions_list("p1")["status"] == "succeeded"
    assert ops.instructions_add("p1", "Style", "2D watercolor")["status"] == "succeeded"
    assert ops.instructions_enable("p1", title="Style")["status"] == "succeeded"
    assert ops.instructions_disable("p1", title="Style")["status"] == "succeeded"
    assert ops.instructions_rm("p1", title="Style")["status"] == "succeeded"
    assert ops.instructions_toggle_mode("p1", on=True)["status"] == "succeeded"
    assert ops.credits(account="main")["status"] == "succeeded"
    assert ops.credits(account=None)["status"] == "succeeded"

    assert any(a[1:3] == ["credits", "user"] for a in seen)
    assert any(a[1:3] == ["credits", "list"] for a in seen)


def test_error_classification_on_gflow_failure(tmp_path: Path) -> None:
    def runner(argv, env, timeout):
        err = {"status": "fail", "error": {"type": "urn:gflow:error/auth", "detail": "login needed", "charged": "no"}}
        return 3, json.dumps(err), ""

    ops = FlowOps(_settings(tmp_path), runner=runner, use_gate=False)
    res = ops.credits(account="main")
    assert res["status"] == "failed"
    assert res["kind"] == "AuthRequired"


def test_cli_credits_and_image_svg_smoke(monkeypatch) -> None:
    from gemflow import cli

    class FakeOps:
        def credits(self, *, account=None, refresh=False):
            return {"status": "succeeded", "route": "flow:all", "data": {"credits": 100}}

        def image_svg(self, prompt, **kw):
            return {"status": "succeeded", "route": "flow:main", "data": {"svg_path": "/tmp/a.svg"}, "prompt": prompt}

    monkeypatch.setattr(cli, "_flow_ops", lambda: FakeOps())
    r1 = CliRunner().invoke(cli.main, ["credits", "--json"])
    assert r1.exit_code == 0, r1.output
    assert json.loads(r1.output)["data"]["credits"] == 100

    r2 = CliRunner().invoke(cli.main, ["image-svg", "retro badge", "--aspect", "1:1", "--json"])
    assert r2.exit_code == 0, r2.output
    assert json.loads(r2.output)["data"]["svg_path"] == "/tmp/a.svg"


def test_mcp_registers_new_flow_tools() -> None:
    import asyncio

    from gemflow.mcp_server import server

    names = {t.name for t in asyncio.run(server.list_tools())}
    expected = {
        "gemflow_image_svg",
        "gemflow_image_layers",
        "gemflow_image_upload",
        "gemflow_video_edit",
        "gemflow_video_extend",
        "gemflow_video_upscale",
        "gemflow_character",
        "gemflow_voice_tts",
        "gemflow_scene",
        "gemflow_instructions",
        "gemflow_credits",
    }
    assert expected.issubset(names)
