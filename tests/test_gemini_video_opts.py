from tests.support import S
from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.providers.gemini_web.driver import GeminiWebProvider, _prompt_text


def test_video_duration_only_10_or_15():
    p = GeminiWebProvider(S())
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", duration=8)) is not None
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", duration=10)) is None
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", duration=15)) is None
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x")) is None
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", duration=8)) is None


def test_video_prompt_has_no_aspect_or_duration_text():
    t = _prompt_text(GenRequest(kind="video", prompt="duck", aspect="16:9", duration=10))
    assert t == "duck"


def test_image_prompt_keeps_hints():
    assert "1:1" in _prompt_text(GenRequest(kind="image", prompt="duck", aspect="1:1"))


def test_flow_only_image_controls_are_unsupported_on_gemini_web():
    p = GeminiWebProvider(S())
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x")) is None
    for req in (
        GenRequest(kind="image", prompt="x", transparent=True),
        GenRequest(kind="image", prompt="x", project="project-id"),
        GenRequest(kind="image", prompt="x", characters=("char-id",)),
        GenRequest(kind="image", prompt="x", thinking="high"),
        GenRequest(kind="image", prompt="x", pro=True),
        GenRequest(kind="image", prompt="x", model="nano3"),
    ):
        assert p.unsupported_reason(req) is not None, req


def test_flow_media_uuid_reference_is_unsupported_on_gemini_web(tmp_path):
    p = GeminiWebProvider(S())
    local = tmp_path / "ref.png"
    local.write_bytes(b"png")
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", refs=(str(local),))) is None
    uuid_ref = "619edd60-ed09-4302-a567-2acbd7a59006"
    assert "Flow 미디어" in (p.unsupported_reason(GenRequest(kind="image", prompt="x", refs=(uuid_ref,))) or "")
