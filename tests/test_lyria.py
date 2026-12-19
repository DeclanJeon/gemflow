"""Music routing: Flow Music leads, the Gemini app is the last subscription fallback.

Vector art and video stay on Flow (`tests/test_router.py` covers the block/fallthrough rules);
these tests pin the ordering contract the user asked for:

    music : flow_music -> gemini_web  (Flow Music first, Gemini app last; no metered fallback)
    image : gemini_web -> flow -> aistudio
    video : flow -> aistudio
"""

import json

from click.testing import CliRunner

from gemflow import cli
from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.providers.lyria import LyriaProvider
from tests.support import S
from tests.test_service import make


def test_lyria_is_music_only():
    p = LyriaProvider(S(), api_key_loader=lambda: "key", client_factory=lambda k: None)
    assert p.unsupported_reason(GenRequest(kind="music", prompt="p")) is None
    assert "음악만" in (p.unsupported_reason(GenRequest(kind="image", prompt="p")) or "")


def test_lyria_uses_clip_model_and_needs_a_key():
    p = LyriaProvider(S(), api_key_loader=lambda: None, client_factory=lambda k: None)
    assert p.model_for(GenRequest(kind="music", prompt="p")) == "lyria-3.5"
    assert p.model_for(GenRequest(kind="music", prompt="p", clip=True)) == "lyria-3-clip-preview"
    assert "GEMINI_API_KEY" in (p.unsupported_reason(GenRequest(kind="music", prompt="p")) or "")


def test_default_config_puts_gemini_first_for_images_and_flow_first_for_videos():
    s = Settings()
    assert s.order["image"][0] == "gemini_web" and s.order["video"][0] == "flow"
    assert s.order["music"] == ["gemini_web", "flow_music"]
    assert "music" not in s.metered


def test_music_falls_through_to_gemini_web_without_key(tmp_path):
    svc, provs = make(tmp_path)  # fixtures model a machine without GEMINI_API_KEY
    res = svc.submit(GenRequest(kind="music", prompt="p"))
    assert res.status == "succeeded" and res.route == "gemini_web:alice"
    assert provs["lyria"].calls == []


def test_lyria_is_not_in_the_default_music_chain_even_when_key_present(tmp_path):
    svc, provs = make(tmp_path)
    provs["lyria"].unsupported = None
    res = svc.submit(GenRequest(kind="music", prompt="p"), approver=lambda a: True)
    assert res.status == "succeeded" and res.route == "gemini_web:alice"
    assert provs["lyria"].calls == []


def test_cli_routes_preview_lists_chain_without_generating(tmp_path, monkeypatch):
    svc, provs = make(tmp_path)
    monkeypatch.setattr(cli, "_service", lambda: svc)
    res = CliRunner().invoke(cli.main, ["routes", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert [r["route"] for r in data["music"]] == ["flow_music:alice", "flow_music:bob", "gemini_web:alice", "gemini_web:bob", "lyria"]
    assert [r["route"] for r in data["image"]][:4] == ["gemini_web:alice", "gemini_web:bob", "flow:alice", "flow:bob"]
    assert data["music"][0]["unavailable"]  # fixtures are not signed in to Flow Music
    assert provs["gemini_web"].calls == [] and provs["flow"].calls == []
