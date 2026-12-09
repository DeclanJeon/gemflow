import base64
from types import SimpleNamespace

from tests.support import S
from gemflow.config import Settings
from gemflow.domain import ContentRefused, GenRequest, QuotaExhausted, Success, Transient, Unsupported
from gemflow.providers.aistudio import AiStudioProvider


class FakeClient:
    def __init__(self, result=None, exc=None):
        self.calls = []
        self.result, self.exc = result, exc
        self.interactions = self

    def create(self, **body):
        self.calls.append(body)
        if self.exc:
            raise self.exc
        return self.result


def blob(data: bytes, mime="audio/mpeg"):
    return SimpleNamespace(data=base64.b64encode(data).decode(), mime_type=mime)


def prov(client, key="k"):
    return AiStudioProvider(S(), api_key_loader=lambda: key, client_factory=lambda k: client)


def test_music_writes_mp3_and_lyrics(tmp_path):
    c = FakeClient(SimpleNamespace(output_audio=blob(b"ID3x"), output_text="[Verse]\nla", usage=None))
    out = prov(c).generate(GenRequest(kind="music", prompt="lofi"), None, tmp_path)
    assert isinstance(out, Success)
    assert out.files[0].suffix == ".mp3" and out.files[0].read_bytes() == b"ID3x"
    assert out.text == "[Verse]\nla"
    assert c.calls[0]["model"] == "lyria-3.5" and c.calls[0]["input"] == "lofi"


def test_clip_model(tmp_path):
    c = FakeClient(SimpleNamespace(output_audio=blob(b"a"), output_text=None, usage=None))
    prov(c).generate(GenRequest(kind="music", prompt="x", clip=True), None, tmp_path)
    assert c.calls[0]["model"] == "lyria-3-clip-preview"


def test_no_key_unsupported(tmp_path):
    p = prov(FakeClient(), key=None)
    assert p.unsupported_reason(GenRequest(kind="music", prompt="x"))
    assert isinstance(p.generate(GenRequest(kind="music", prompt="x"), None, tmp_path), Unsupported)


def test_video_response_format(tmp_path):
    c = FakeClient(SimpleNamespace(output_video=blob(b"mp4", "video/mp4"), output_text=None, usage=None))
    out = prov(c).generate(GenRequest(kind="video", prompt="x", aspect="9:16", duration=8), None, tmp_path)
    assert c.calls[0]["response_format"] == {"type": "video", "aspect_ratio": "9:16", "duration": "8s"}
    assert out.files[0].suffix == ".mp4"


def test_image_refs_become_parts(tmp_path):
    ref = tmp_path / "r.png"
    ref.write_bytes(b"png")
    c = FakeClient(SimpleNamespace(output_image=blob(b"img", "image/png"), output_text=None, usage=None))
    prov(c).generate(GenRequest(kind="image", prompt="x", refs=(str(ref),)), None, tmp_path)
    parts = c.calls[0]["input"]
    assert parts[0] == {"type": "text", "text": "x"}
    assert parts[1]["type"] == "image" and parts[1]["mime_type"] == "image/png"


def test_default_image_api_model_is_nano_banana_3(tmp_path):
    c = FakeClient(SimpleNamespace(output_image=blob(b"img", "image/png"), output_text=None, usage=None))
    prov(c).generate(GenRequest(kind="image", prompt="x"), None, tmp_path)
    assert c.calls[0]["model"] == "gemini-nano-banana-3"


def _api_error(code, status, msg="m"):
    from google.genai import errors
    return errors.ClientError(code, {"error": {"code": code, "status": status, "message": msg}})


def test_429_maps_quota(tmp_path):
    out = prov(FakeClient(exc=_api_error(429, "RESOURCE_EXHAUSTED"))).generate(
        GenRequest(kind="music", prompt="x"), None, tmp_path)
    assert isinstance(out, QuotaExhausted)


def test_safety_maps_refused(tmp_path):
    out = prov(FakeClient(exc=_api_error(400, "INVALID_ARGUMENT", "blocked by SAFETY filters"))).generate(
        GenRequest(kind="music", prompt="x"), None, tmp_path)
    assert isinstance(out, ContentRefused)


def test_timeout_transient(tmp_path):
    import httpx
    out = prov(FakeClient(exc=httpx.ReadTimeout("t"))).generate(GenRequest(kind="music", prompt="x"), None, tmp_path)
    assert isinstance(out, Transient)


def test_missing_output_is_drift(tmp_path):
    from gemflow.domain import UiDrift
    out = prov(FakeClient(SimpleNamespace(output_text="sorry", usage=None))).generate(
        GenRequest(kind="music", prompt="x"), None, tmp_path)
    assert isinstance(out, UiDrift)
