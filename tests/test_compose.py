import json
from pathlib import Path

import pytest

from gemflow import compose
from gemflow.compose import ComposeError
from gemflow.domain import GenRequest
from gemflow.router import JobResult
from tests.support import S


class Runner:
    def __init__(self, code=0, stdout="{}", touch=None):
        self.code, self.stdout, self.touch, self.calls = code, stdout, touch, []

    def __call__(self, argv, env, timeout):
        self.calls.append(argv)
        if self.touch:
            Path(argv[argv.index("--out-file") + 1]).write_bytes(b"mp4")
        return self.code, self.stdout, ""


def test_narrate_uses_gflow_audio_and_writes_file(tmp_path):
    r = Runner(touch=True)
    out = tmp_path / "voice.mp3"
    p = compose.narrate(S(), "안녕하세요", out, voice="kr-1", runner=r)
    assert p == out and out.exists()
    argv = r.calls[0]
    assert argv[1:3] == ["audio", "narrate"] and "--voice" in argv and "kr-1" in argv


def test_narrate_uses_configured_default_voice(tmp_path):
    r = Runner(touch=True)
    compose.narrate(S(), "text", tmp_path / "v.mp3", runner=r)
    argv = r.calls[0]
    assert argv[argv.index("--voice") + 1] == S().narrate_voice


def test_narrate_refuses_existing_output(tmp_path):
    out = tmp_path / "voice.mp3"
    out.write_bytes(b"x")
    with pytest.raises(ComposeError):
        compose.narrate(S(), "text", out, runner=Runner())


def test_assemble_builds_music_and_duck_flags(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"mp4")
    music = tmp_path / "b.mp3"
    music.write_bytes(b"mp3")
    vo = tmp_path / "c.mp3"
    vo.write_bytes(b"mp3")
    out = tmp_path / "o.mp4"
    r = Runner(touch=True)
    compose.assemble(S(), [clip], out, music=music, voiceover=vo, music_volume=0.2, runner=r)
    argv = r.calls[0]
    assert argv[1:3] == ["video", "assemble"] and "--music" in argv and "--voiceover" in argv
    assert "--duck" in argv and argv[argv.index("--music-volume") + 1] == "0.2"


def test_assemble_no_duck_and_missing_clip(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"mp4")
    out = tmp_path / "o.mp4"
    r = Runner(touch=True)
    compose.assemble(S(), [clip], out, duck=False, runner=r)
    assert "--no-duck" in r.calls[0]
    with pytest.raises(ComposeError):
        compose.assemble(S(), [tmp_path / "nope.mp4"], tmp_path / "x.mp4", runner=Runner(touch=True))


def test_assemble_failure_surfaces_stderr(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"mp4")
    with pytest.raises(ComposeError) as e:
        compose.assemble(S(), [clip], tmp_path / "o.mp4", runner=Runner(code=1, stdout="boom"))
    assert "합성 실패" in str(e.value)


class FakeSvc:
    def __init__(self, res):
        self.res, self.requests = res, []

    def submit(self, req: GenRequest, via=None, account=None, approver=None):
        self.requests.append((req, via, account))
        return self.res


def test_generate_music_returns_file_and_passes_route(tmp_path):
    f = tmp_path / "m.mp3"
    f.write_bytes(b"mp3")
    svc = FakeSvc(JobResult("j1", "succeeded", 0, files=[str(f)]))
    p = compose.generate_music(S(), "잔잔한 피아노", clip=True, via="api", account="alice", provider=lambda: svc)
    assert p == f
    req, via, account = svc.requests[0]
    assert req.kind == "music" and req.clip is True and via == "api" and account == "alice"


def test_generate_music_needs_approval_is_error(tmp_path):
    svc = FakeSvc(JobResult("j1", "needs_approval", 20, approval={"approval_id": "abc"}))
    with pytest.raises(ComposeError) as e:
        compose.generate_music(S(), "x", provider=lambda: svc)
    assert "approve abc" in str(e.value)


def test_default_out_file_is_under_output_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
    from gemflow.config import Settings

    out = compose.default_out_file(Settings.load())
    assert out.suffix == ".mp4" and out.parent.is_dir()


def test_parse_outputs_tolerates_plain_text():
    assert compose.parse_outputs('{"ok": 1}') == {"ok": 1}
    assert compose.parse_outputs("not json") == {}


def test_assemble_writes_reproducible_sidecar(tmp_path):
    clip = tmp_path / "a.mp4"
    clip.write_bytes(b"mp4-bytes")
    music = tmp_path / "b.mp3"
    music.write_bytes(b"mp3-bytes")
    out = tmp_path / "o.mp4"
    compose.assemble(S(), [clip], out, music=music, music_volume=0.25, runner=Runner(touch=True))
    side = compose.sidecar_path(out)
    assert side.is_file()
    data = json.loads(side.read_text())
    assert data["kind"] == "compose" and data["file"] == out.name
    assert data["inputs"]["clips"][0]["sha256"] == compose._fingerprint(clip)["sha256"]
    assert data["inputs"]["music"]["bytes"] == len(b"mp3-bytes")
    assert data["inputs"]["voiceover"] is None
    assert data["params"] == {"clip_volume": 1.0, "music_volume": 0.25, "voiceover_volume": 1.0, "duck": True}
    assert data["command"][1:3] == ["video", "assemble"]
    assert "flow_credits" not in data and "cost_usd" not in data  # local work is never billed
