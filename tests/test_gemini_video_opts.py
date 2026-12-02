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
