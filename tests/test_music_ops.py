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


def test_music_op_execute_defaults_false_and_can_be_enabled():
    req = MusicOpRequest.from_values("stems", "song-1")
    assert req.execute is False
    req = MusicOpRequest.from_values("stems", "song-1", execute=True)
    assert req.execute is True


def test_select_more_options_label_matches_exact_or_unique_substring():
    from gemflow.providers.flow_music.operations import select_more_options_label

    labels = ["More options for Alpha", "More options for Beta Live", "More options for Beta Studio"]
    assert select_more_options_label(labels, "Alpha") == "More options for Alpha"
    assert select_more_options_label(labels, "Beta Live") == "More options for Beta Live"
    with pytest.raises(ValueError, match="여러 곡"):
        select_more_options_label(labels, "Beta")
    with pytest.raises(ValueError, match="찾지"):
        select_more_options_label(labels, "Gamma")


def test_operation_without_execute_is_not_delegated_to_runner(tmp_path):
    contract_path = tmp_path / "contract.json"
    contract(contract_path, {"composer_input", "submit"})
    calls = []
    provider = FlowMusicProvider(S(), contract_path=contract_path,
                                 operation_runner=lambda *args: calls.append(args))
    profile = browser.profile_dir("alice") / "Default"
    profile.mkdir(parents=True, exist_ok=True)
    out = provider.operation(MusicOpRequest.from_values("stems", "song-1"), "alice", tmp_path / "out")
    assert isinstance(out, Unsupported) and "--execute" in out.reason
    assert calls == []


def test_stems_execute_delegates_to_runner_and_returns_success(tmp_path):
    from gemflow.domain import Success

    contract_path = tmp_path / "contract.json"
    contract(contract_path, {"composer_input", "submit"})
    calls = []

    def runner(provider, req, account, out_dir):
        calls.append((req, account, out_dir))
        return Success(files=[tmp_path / "stems.zip"], meta={"operation": "stems"})

    provider = FlowMusicProvider(S(), contract_path=contract_path, operation_runner=runner)
    profile = browser.profile_dir("alice") / "Default"
    profile.mkdir(parents=True, exist_ok=True)
    req = MusicOpRequest.from_values("stems", "song-1", execute=True)
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, Success) and out.files == [tmp_path / "stems.zip"]
    assert calls and calls[0][0] == req and calls[0][1] == "alice"


def test_non_stems_execute_remains_fail_closed_until_recon(tmp_path):
    contract_path = tmp_path / "contract.json"
    contract(contract_path, {"composer_input", "submit"})
    provider = FlowMusicProvider(S(), contract_path=contract_path, operation_runner=lambda *args: None)
    profile = browser.profile_dir("alice") / "Default"
    profile.mkdir(parents=True, exist_ok=True)
    req = MusicOpRequest.from_values("extend", "song-1", execute=True)
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, Unsupported) and "recon" in out.reason


def test_required_action_mapping():
    assert required_actions(MusicOpRequest.from_values("edit", "s", instruction="x")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("cover", "s", style="folk")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("extend", "s")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("stems", "s")) == {"composer_input", "submit"}
    assert required_actions(MusicOpRequest.from_values("music_video", "s", instruction="x")) == {"composer_input", "submit"}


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
    assert isinstance(out, Unsupported)
    assert "--execute" in out.reason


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


def test_cli_music_stems_requires_execute_and_passes_out_dir(monkeypatch, tmp_path):
    from gemflow.domain import Success

    calls = []

    def fake_operation(self, req, account=None, out_dir=None):
        calls.append((req, account, out_dir))
        if not req.execute:
            return Unsupported("stems은 Flow Music 서버 처리를 시작할 수 있음 — 실제 실행은 --execute 필요")
        return Success(files=[tmp_path / "stem.wav"], meta={"operation": "stems"})

    monkeypatch.setattr(FlowMusicProvider, "operation", fake_operation)
    r = CliRunner().invoke(cli.main, ["music-stems", "song-1", "--json"])
    assert r.exit_code == 1
    assert "--execute" in json.loads(r.output)["detail"]
    calls.clear()

    monkeypatch.setattr(FlowMusicProvider, "operation", fake_operation)
    r = CliRunner().invoke(cli.main, ["music-stems", "song-1", "--execute", "--out", str(tmp_path), "--json"])
    assert r.exit_code == 0, r.output
    req, account, out_dir = calls[0]
    assert req.execute is True and out_dir == tmp_path


def test_mcp_music_stems_requires_execute_and_passes_flag(monkeypatch, tmp_path):
    from gemflow.domain import Success

    calls = []

    def fake_operation(self, req, account=None, out_dir=None):
        calls.append((req, account, out_dir))
        if not req.execute:
            return Unsupported("stems은 Flow Music 서버 처리를 시작할 수 있음 — 실제 실행은 --execute 필요")
        return Success(files=[tmp_path / "stem.wav"], meta={"operation": "stems"})

    monkeypatch.setattr(FlowMusicProvider, "operation", fake_operation)
    out = json.loads(asyncio.run(mcp_server.gemflow_music_stems("song-1")))
    assert out["status"] == "unsupported" and "--execute" in out["detail"]
    out = json.loads(asyncio.run(mcp_server.gemflow_music_stems("song-1", execute=True, out_dir=str(tmp_path))))
    assert out["status"] == "succeeded"
    assert calls and calls[-1][0].execute is True


def test_mcp_music_ops_return_structured_fail_closed_json(monkeypatch):
    def fake_operation(self, req, account=None, out_dir=None):
        return Unsupported("advanced execution is not enabled")

    monkeypatch.setattr(FlowMusicProvider, "operation", fake_operation)
    out = json.loads(asyncio.run(mcp_server.gemflow_music_stems("song-1")))
    assert out["status"] == "unsupported" and "not enabled" in out["detail"]
    bad = json.loads(asyncio.run(mcp_server.gemflow_music_edit("song-1", "")))
    assert bad["status"] == "error"


def test_flowmusic_target_accepts_song_url_or_uuid():
    from gemflow.providers.flow_music.operations import target_song_url

    uuid = "4bf6e20f-8ea5-40e5-b8f7-3f8cda11f3af"
    assert target_song_url(uuid) == f"https://www.flowmusic.app/song/{uuid}"
    assert target_song_url(f"https://www.flowmusic.app/song/{uuid}?x=1") == f"https://www.flowmusic.app/song/{uuid}"
    assert target_song_url("song title") is None


def test_music_video_template_must_be_explicit_and_known():
    from gemflow.providers.flow_music.operations import select_video_template

    assert select_video_template("Simple") == "Simple"
    assert select_video_template("simple lyric visual") == "Simple"
    assert select_video_template("Modern") == "Modern"
    assert select_video_template("Player") == "Player"
    with pytest.raises(ValueError, match="template"):
        select_video_template("cyberpunk city")


def test_music_video_execute_delegates_to_runner(tmp_path):
    from gemflow.domain import Success

    contract_path = tmp_path / "contract.json"
    contract(contract_path, {"composer_input", "submit"})
    calls = []

    def runner(provider, req, account, out_dir):
        calls.append((req, account, out_dir))
        return Success(files=[tmp_path / "video.mp4"], meta={"operation": "music_video"})

    provider = FlowMusicProvider(S(), contract_path=contract_path, operation_runner=runner)
    profile = browser.profile_dir("alice") / "Default"
    profile.mkdir(parents=True, exist_ok=True)
    req = MusicOpRequest.from_values("music_video", "4bf6e20f-8ea5-40e5-b8f7-3f8cda11f3af", instruction="Simple", execute=True)
    out = provider.operation(req, "alice", tmp_path / "out")
    assert isinstance(out, Success)
    assert calls and calls[0][0] == req


def test_runtime_validated_operations_do_not_require_menu_items_in_cached_landing_contract(tmp_path):
    from gemflow.domain import Success

    contract_path = tmp_path / "contract.json"
    contract(contract_path, {"composer_input", "submit"})
    calls = []

    def runner(provider, req, account, out_dir):
        calls.append(req.operation)
        return Success(files=[], meta={"operation": req.operation})

    provider = FlowMusicProvider(S(), contract_path=contract_path, operation_runner=runner)
    profile = browser.profile_dir("alice") / "Default"
    profile.mkdir(parents=True, exist_ok=True)
    out = provider.operation(MusicOpRequest.from_values("stems", "song-1", execute=True), "alice", tmp_path)
    assert isinstance(out, Success)
    out = provider.operation(MusicOpRequest.from_values("music_video", "song-1", instruction="Simple", execute=True), "alice", tmp_path)
    assert isinstance(out, Success)
    assert calls == ["stems", "music_video"]


def test_open_target_more_menu_uses_visible_song_menu_as_session_evidence(monkeypatch):
    from gemflow.providers.flow_music import operations as ops

    monkeypatch.setattr(ops, "_signed_in", lambda page: False)
    monkeypatch.setattr(ops.time, "sleep", lambda _: None)
    clicked = []

    class Labels:
        def evaluate_all(self, script):
            return ["More options for Last Gift"]

    class Button:
        @property
        def first(self):
            return self

        def click(self):
            clicked.append(True)

    class Page:
        url = "https://www.flowmusic.app/library/songs"

        def goto(self, *args, **kwargs):
            return None

        def locator(self, selector):
            assert "More options for" in selector
            return Labels()

        def get_by_role(self, role, name):
            assert role == "button" and name == "More options for Last Gift"
            return Button()

    label, error = ops._open_target_more_menu(Page(), "Last Gift")
    assert error is None
    assert label == "More options for Last Gift"
    assert clicked == [True]


def test_video_template_matches_live_normalized_card_text():
    from gemflow.providers.flow_music.operations import template_card_matches

    assert template_card_matches("Simple", "Simple")
    assert template_card_matches("NEW\nMusic video", "Music video")
    assert template_card_matches("YOUR HOOK\nMADE FOR FEEDS\n15s\n8s\n10 FREE / DAY\nSocial video", "Social video")
    assert template_card_matches("Modern", "Modern")
    assert template_card_matches("Player", "Player")
    assert not template_card_matches("Player", "Modern")
    assert not template_card_matches("NEW\nMusic video", "Social video")


def test_music_video_server_failure_returns_nonretryable_transient(tmp_path, monkeypatch):
    import contextlib

    import playwright.sync_api as sync_api
    from gemflow.domain import Transient
    from gemflow.providers.flow_music import operations as ops

    class Menu:
        def count(self):
            return 1

        @property
        def first(self):
            return self

        def click(self):
            return None

    class Card:
        def inner_text(self):
            return "Simple"

        def click(self):
            return None

    class Cards:
        def filter(self, **kwargs):
            return self

        def count(self):
            return 1

        def nth(self, index):
            assert index == 0
            return Card()

    class Keyboard:
        def press(self, key):
            return None

    class Page:
        url = "https://www.flowmusic.app/song/4bf6e20f-8ea5-40e5-b8f7-3f8cda11f3af"
        keyboard = Keyboard()

        def on(self, *args, **kwargs):
            return None

        def get_by_role(self, *args, **kwargs):
            return Menu()

        def locator(self, selector):
            assert selector == "div.cursor-pointer"
            return Cards()

        def evaluate(self, *args, **kwargs):
            return "Failed to generate video"

    class Ctx:
        pages = [Page()]

        def close(self):
            return None

    monkeypatch.setattr(sync_api, "sync_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(ops.browser, "watchdog", lambda *args, **kwargs: contextlib.nullcontext())
    monkeypatch.setattr(ops.browser, "launch", lambda pw, account, headless=False: Ctx())
    monkeypatch.setattr(ops, "_open_target_more_menu", lambda page, target: ("More options for x", None))
    monkeypatch.setattr(ops.browser, "mark_submit", lambda account: None)
    monkeypatch.setattr(ops.time, "sleep", lambda _: None)

    req = MusicOpRequest.from_values(
        "music_video", "4bf6e20f-8ea5-40e5-b8f7-3f8cda11f3af", instruction="Simple", execute=True)
    out = ops.run_music_video_operation(type("Provider", (), {"headless": False})(), req, "alice", tmp_path)
    assert isinstance(out, Transient)
    assert out.retryable is False
    assert "자동 재시도" in out.detail


def test_write_operation_sidecars_preserves_flowmusic_provenance(tmp_path):
    from gemflow.artifacts import sidecar_path
    from gemflow.providers.flow_music.operations import write_operation_sidecars

    media = tmp_path / "flowmusic_music_video.mp4"
    media.write_bytes(b"mp4")
    write_operation_sidecars([media], {"operation": "music_video", "template": "Simple", "target": "song-1"})
    data = json.loads(sidecar_path(media).read_text())
    assert data["provider"] == "flow_music"
    assert data["operation"] == "music_video"
    assert data["template"] == "Simple"
    assert data["file"] == media.name
    assert data["created_at"]
