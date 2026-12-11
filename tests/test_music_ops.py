import asyncio
import json

import pytest
from click.testing import CliRunner

from gemflow import cli, mcp_server
from gemflow.domain import AuthRequired, UiDrift, Unsupported
from gemflow.music_ops import MusicOpRequest, required_actions
from gemflow.providers.flow_music.contract import ContractStore
from gemflow.providers.flow_music.driver import FlowMusicProvider
from gemflow.providers.flow_music import browser
from tests.support import S


def test_music_op_request_validation():
    assert MusicOpRequest.from_values("edit", "song-1", instruction="more bass").instruction == "more bass"
    assert MusicOpRequest.from_values("extend", "song-1").part == "outro"
    with pytest.raises(ValueError, match="operation"):
        MusicOpRequest.from_values("replace", "song-1", instruction="x")
    with pytest.raises(ValueError, match="target"):
        MusicOpRequest.from_values("stems", "")
    with pytest.raises(ValueError, match="instruction"):
        MusicOpRequest.from_values("edit", "song-1")
    with pytest.raises(ValueError, match="style"):
        MusicOpRequest.from_values("cover", "song-1")
    with pytest.raises(ValueError, match="instruction"):
        MusicOpRequest.from_values("music_video", "song-1")


def test_required_action_mapping():
    assert required_actions(MusicOpRequest.from_values("edit", "s", instruction="x")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("cover", "s", style="folk")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("extend", "s")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("stems", "s")) == {"get_stems"}
    assert required_actions(MusicOpRequest.from_values("music_video", "s", instruction="x")) == {"create_video"}


def contract(path, actions):
    ContractStore(path).save({
        "surface": "flow_music", "build_id": "b1", "locale": "en-US", "viewport": "1440x960",
        "actions": {k: {"role": "button", "name": k} for k in actions},
    })


def test_operation_auth_contract_and_fail_closed_outcomes(tmp_path):
    contract_path = tmp_path / "contract.json"
    provider = FlowMusicProvider(S(), contract_path=contract_path)
    req = MusicOpRequest.from_values("stems", "song-1")
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, AuthRequired)

    profile = browser.profile_dir("alice") / "Default"
    profile.mkdir(parents=True)
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, UiDrift)

    contract(contract_path, {"composer_input", "submit"})
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, UiDrift) and "get_stems" in out.detail

    contract(contract_path, {"get_stems"})
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, Unsupported)
    assert "실행" in out.reason and "recon" in out.reason


def test_recon_capture_learns_advanced_music_controls():
    from gemflow.providers.flow_music.recon import capture_contract

    class Page:
        def evaluate(self, script, arg=None):
            return {
                "build_id": "b1", "locale": "en-US", "viewport": "1440x960",
                "controls": [
                    {"role": "textbox", "name": "Chat message", "text": "", "tag": "textarea", "bbox": {}},
                    {"role": "button", "name": "Send message", "text": "Send message", "tag": "button", "bbox": {}},
                    {"role": "button", "name": "Get stems", "text": "Get stems", "tag": "button", "bbox": {}},
                    {"role": "button", "name": "Create video", "text": "Create video", "tag": "button", "bbox": {}},
                ],
                "wanted": arg,
            }

    c = capture_contract(Page())
    assert c["actions"]["get_stems"]["name"] == "Get stems"
    assert c["actions"]["create_video"]["name"] == "Create video"


def test_cli_music_ops_validation_does_not_call_provider(monkeypatch):
    called = []
    monkeypatch.setattr(FlowMusicProvider, "operation", lambda *a, **kw: called.append((a, kw)))
    r = CliRunner().invoke(cli.main, ["music-edit", "song-1"])
    assert r.exit_code != 0 and called == []
    r = CliRunner().invoke(cli.main, ["music-cover", "song-1"])
    assert r.exit_code != 0 and called == []


def test_cli_music_ops_emit_structured_fail_closed_json(monkeypatch):
    def fake_operation(self, req, account=None, out_dir=None):
        return Unsupported("advanced execution is not enabled")

    monkeypatch.setattr(FlowMusicProvider, "operation", fake_operation)
    r = CliRunner().invoke(cli.main, ["music-stems", "song-1", "--json"])
    assert r.exit_code == 1
    out = json.loads(r.output)
    assert out["status"] == "unsupported" and "not enabled" in out["detail"]


def test_mcp_music_ops_return_structured_fail_closed_json(monkeypatch):
    def fake_operation(self, req, account=None, out_dir=None):
        return Unsupported("advanced execution is not enabled")

    monkeypatch.setattr(FlowMusicProvider, "operation", fake_operation)
    out = json.loads(asyncio.run(mcp_server.gemflow_music_stems("song-1")))
    assert out["status"] == "unsupported" and "not enabled" in out["detail"]
    bad = json.loads(asyncio.run(mcp_server.gemflow_music_edit("song-1", "")))
    assert bad["status"] == "error"
