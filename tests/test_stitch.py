import asyncio
import base64
import json
from pathlib import Path

import pytest

from gemflow.stitch import (
    StitchClient,
    StitchConfigError,
    StitchToolError,
    artifact_summary,
    auth_headers,
    extract_file_field,
    generate_screen_args,
    normalize_project_id,
    parse_tool_result,
    sanitize_response,
    save_screen_artifacts,
)


class Text:
    type = "text"

    def __init__(self, text):
        self.text = text


class Result:
    def __init__(self, content=None, structured=None, is_error=False):
        self.content = content or []
        self.structuredContent = structured
        self.isError = is_error


def test_auth_headers_prefer_api_key_and_do_not_embed_project_for_key_auth():
    assert auth_headers(api_key="key", access_token="token", project_id="p") == {"X-Goog-Api-Key": "key"}
    assert auth_headers(api_key=None, access_token="token", project_id="p") == {
        "Authorization": "Bearer token", "X-Goog-User-Project": "p"}
    with pytest.raises(StitchConfigError):
        auth_headers(api_key=None, access_token=None, project_id=None)


def test_parse_tool_result_prefers_structured_content_then_json_text():
    structured = {"project": {"name": "projects/123"}}
    assert parse_tool_result(Result(structured=structured), "x") == structured
    payload = {"screen": {"name": "projects/123/screens/abc"}}
    assert parse_tool_result(Result(content=[Text(json.dumps(payload))]), "x") == payload
    assert parse_tool_result(Result(content=[Text("plain")]), "x") == "plain"
    with pytest.raises(StitchToolError, match="generate_screen"):
        parse_tool_result(Result(content=[Text("rate limited")], is_error=True), "generate_screen")


def test_project_id_normalization_rejects_empty_and_resource_prefix():
    assert normalize_project_id("projects/123") == "123"
    assert normalize_project_id("123") == "123"
    with pytest.raises(ValueError):
        normalize_project_id("")
    with pytest.raises(ValueError):
        normalize_project_id("projects/")


def test_generate_screen_args_include_prompt_device_and_optional_model():
    args = generate_screen_args("projects/123", "landing page", device_type="DESKTOP", model_id="GEMINI_3_FLASH")
    assert args == {"projectId": "123", "prompt": "landing page", "deviceType": "DESKTOP", "modelId": "GEMINI_3_FLASH"}


def test_extract_file_field_finds_nested_html_and_screenshot():
    payload = {"screen": {"htmlCode": {"fileContentBase64": base64.b64encode(b"<html>x</html>").decode(), "mimeType": "text/html"},
                          "screenshot": {"downloadUrl": "https://example.test/signed", "mimeType": "image/png"}}}
    assert extract_file_field(payload, "htmlCode")["mimeType"] == "text/html"
    assert extract_file_field(payload, "screenshot")["downloadUrl"].startswith("https://")


def test_save_screen_artifacts_writes_base64_and_sanitized_provenance(tmp_path):
    payload = {"screen": {"name": "projects/123/screens/abc",
                          "htmlCode": {"fileContentBase64": base64.b64encode(b"<html>x</html>").decode(), "mimeType": "text/html"},
                          "screenshot": {"fileContentBase64": base64.b64encode(b"pngbytes").decode(), "mimeType": "image/png",
                                          "downloadUrl": "https://signed.example/token"}}}
    saved = save_screen_artifacts(payload, tmp_path)
    assert (tmp_path / "screen.html").read_text() == "<html>x</html>"
    assert (tmp_path / "screen.png").read_bytes() == b"pngbytes"
    report = json.loads((tmp_path / "stitch-response.json").read_text())
    encoded = json.dumps(report)
    assert "signed.example" not in encoded and "fileContentBase64" not in encoded
    assert saved["html"].endswith("screen.html") and saved["screenshot"].endswith("screen.png")


def test_save_screen_artifacts_downloads_url_when_no_inline_content(tmp_path, monkeypatch):
    class Response:
        content = b"downloaded"

        def raise_for_status(self):
            return None

    calls = []

    def fake_get(url, timeout=60):
        calls.append((url, timeout))
        return Response()

    monkeypatch.setattr("gemflow.stitch.httpx.get", fake_get)
    payload = {"screen": {"screenshot": {"downloadUrl": "https://example.test/img", "mimeType": "image/png"}}}
    saved = save_screen_artifacts(payload, tmp_path)
    assert (tmp_path / "screen.png").read_bytes() == b"downloaded"
    assert calls and calls[0][0] == "https://example.test/img"
    assert saved["screenshot"].endswith("screen.png")


def test_artifact_summary_reports_paths_and_screen_name(tmp_path):
    payload = {"screen": {"name": "projects/123/screens/abc",
                          "htmlCode": {"fileContentBase64": base64.b64encode(b"x").decode(), "mimeType": "text/html"}}}
    saved = save_screen_artifacts(payload, tmp_path)
    summary = artifact_summary(payload, saved)
    assert summary["screen_name"] == "projects/123/screens/abc"
    assert summary["files"]["html"].endswith("screen.html")


def test_stitch_client_call_tool_uses_injected_async_caller():
    calls = []

    async def caller(name, args):
        calls.append((name, args))
        return {"ok": True}

    client = StitchClient(api_key="key", async_caller=caller)
    assert asyncio.run(client.call_tool_async("list_projects", {})) == {"ok": True}
    assert calls == [("list_projects", {})]
