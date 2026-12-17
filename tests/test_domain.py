from pathlib import Path

from gemflow import paths
from gemflow.config import Settings
from gemflow.domain import GenRequest, Route


def test_digest_stable_and_sensitive(tmp_path):
    a = GenRequest(kind="music", prompt="lofi")
    assert a.digest() == GenRequest(kind="music", prompt="lofi").digest()
    assert a.digest() != GenRequest(kind="music", prompt="jazz").digest()
    ref = tmp_path / "r.png"
    ref.write_bytes(b"1")
    d1 = GenRequest(kind="image", prompt="x", refs=(str(ref),)).digest()
    ref.write_bytes(b"2")
    d2 = GenRequest(kind="image", prompt="x", refs=(str(ref),)).digest()
    assert d1 != d2


def test_request_json_roundtrip():
    r = GenRequest(kind="video", prompt="p", aspect="16:9", duration=8, refs=("a.png",))
    assert GenRequest.from_json(r.to_json()) == r


def test_paths_respect_gemflow_home(gemflow_home):
    assert paths.config_dir() == gemflow_home / "config"
    assert paths.state_dir() == gemflow_home / "state"
    assert paths.data_dir() == gemflow_home / "data"


def test_settings_defaults():
    s = Settings.load()
    assert s.order["music"] == ["flow_music", "gemini_web"]  # Flow Music first, Gemini app final fallback
    assert s.order["image"] == ["gemini_web", "flow"]  # Gemini web first, Flow image fallback
    assert s.order["video"] == ["flow"]  # video stays Flow-only
    assert s.flow_image_model == "nano3"  # Nano Banana 3 by default
    assert s.models["image"] == "gemini-nano-banana-3"
    assert s.accounts == []  # no accounts are baked in: users register their own
    assert s.approval_ttl_s == 900
    assert s.mcp_wait_s == 150


def test_settings_override(gemflow_home):
    (gemflow_home / "config").mkdir(parents=True)
    (gemflow_home / "config" / "config.toml").write_text(
        'accounts = ["bob"]\n[order]\nimage = ["gemini_web"]\n'
    )
    s = Settings.load()
    assert s.accounts == ["bob"]
    assert s.order["image"] == ["gemini_web"]
    assert s.order["music"] == ["flow_music", "gemini_web"]  # Flow Music first, Gemini app final fallback


def test_route_key():
    assert Route("flow", "alice").key == "flow:alice"
    assert Route("aistudio", None).key == "aistudio"
