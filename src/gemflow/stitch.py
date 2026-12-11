"""Official Google Stitch MCP client and artifact helpers."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from gemflow import paths

STITCH_MCP_URL = "https://stitch.googleapis.com/mcp"


class StitchConfigError(RuntimeError):
    pass


class StitchToolError(RuntimeError):
    pass


def _env_file_value(name: str) -> str | None:
    env = paths.config_dir() / ".env"
    if not env.is_file():
        return None
    for line in env.read_text().splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name and value.strip():
            return value.strip().strip("'\"")
    return None


def credential_value(name: str) -> str | None:
    return os.environ.get(name) or _env_file_value(name)


def auth_headers(api_key: str | None, access_token: str | None, project_id: str | None = None) -> dict[str, str]:
    if api_key:
        return {"X-Goog-Api-Key": api_key}
    if access_token:
        headers = {"Authorization": f"Bearer {access_token}"}
        if project_id:
            headers["X-Goog-User-Project"] = project_id
        return headers
    raise StitchConfigError("Stitch 인증이 없음 — STITCH_API_KEY 또는 STITCH_ACCESS_TOKEN 필요")


def parse_tool_result(result: Any, tool_name: str) -> Any:
    if getattr(result, "isError", False):
        text = "".join(str(getattr(c, "text", "")) for c in getattr(result, "content", []) if getattr(c, "type", "") == "text")
        raise StitchToolError(f"Stitch tool 실패 [{tool_name}]: {text or type(result).__name__}")
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    for content in getattr(result, "content", []) or []:
        if getattr(content, "type", "") != "text":
            continue
        text = str(getattr(content, "text", ""))
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return result


def normalize_project_id(project: str) -> str:
    value = str(project or "").strip()
    if value.startswith("projects/"):
        value = value.split("/", 1)[1]
    if not value or "/" in value:
        raise ValueError("project id가 비어 있거나 잘못됨")
    return value


def generate_screen_args(project: str, prompt: str, device_type: str = "DESKTOP", model_id: str | None = None,
                         design_system: str | None = None) -> dict:
    if not str(prompt or "").strip():
        raise ValueError("Stitch prompt가 비어 있음")
    args = {"projectId": normalize_project_id(project), "prompt": prompt, "deviceType": device_type}
    if model_id:
        args["modelId"] = model_id
    if design_system:
        args["designSystem"] = design_system
    return args


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def extract_file_field(payload: Any, field: str) -> dict | None:
    for obj in _walk(payload):
        value = obj.get(field)
        if isinstance(value, dict):
            return value
    return None


def extract_resource_name(payload: Any, suffix: str) -> str | None:
    for obj in _walk(payload):
        name = obj.get("name")
        if isinstance(name, str) and name.startswith("projects/") and f"/{suffix}/" in name:
            return name
        if suffix == "projects" and isinstance(name, str) and name.startswith("projects/") and name.count("/") == 1:
            return name
    return None


def sanitize_response(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, child in value.items():
            if key in {"fileContentBase64", "downloadUrl"}:
                continue
            out[key] = sanitize_response(child)
        return out
    if isinstance(value, list):
        return [sanitize_response(x) for x in value]
    return value


def _download(url: str) -> bytes:
    response = httpx.get(url, timeout=60)
    response.raise_for_status()
    return response.content


def _write_file(file_obj: dict, path: Path) -> bool:
    if data := file_obj.get("fileContentBase64"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
        return True
    if url := file_obj.get("downloadUrl"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_download(str(url)))
        return True
    return False


def save_screen_artifacts(payload: Any, out_dir: Path) -> dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    if html := extract_file_field(payload, "htmlCode"):
        if _write_file(html, out_dir / "screen.html"):
            files["html"] = str(out_dir / "screen.html")
    if shot := extract_file_field(payload, "screenshot"):
        ext = ".jpg" if shot.get("mimeType") in {"image/jpeg", "image/jpg"} else ".png"
        if _write_file(shot, out_dir / f"screen{ext}"):
            files["screenshot"] = str(out_dir / f"screen{ext}")
    (out_dir / "stitch-response.json").write_text(
        json.dumps(sanitize_response(payload), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    files["response"] = str(out_dir / "stitch-response.json")
    return files


def artifact_summary(payload: Any, files: dict[str, str]) -> dict:
    return {"screen_name": extract_resource_name(payload, "screens"), "files": files}


@dataclass
class StitchClient:
    api_key: str | None = None
    access_token: str | None = None
    project_id: str | None = None
    base_url: str = STITCH_MCP_URL
    timeout: float = 300.0
    async_caller: Callable[[str, dict], Awaitable[Any]] | None = None

    @classmethod
    def from_env(cls, **kwargs) -> StitchClient:
        return cls(api_key=kwargs.pop("api_key", None) or credential_value("STITCH_API_KEY"),
                   access_token=kwargs.pop("access_token", None) or credential_value("STITCH_ACCESS_TOKEN"),
                   project_id=kwargs.pop("project_id", None) or credential_value("STITCH_PROJECT_ID"), **kwargs)

    def headers(self) -> dict[str, str]:
        return auth_headers(self.api_key, self.access_token, self.project_id)

    async def call_tool_async(self, name: str, arguments: dict | None = None) -> Any:
        arguments = arguments or {}
        if self.async_caller is not None:
            return await self.async_caller(name, arguments)
        try:
            import httpx2
            from mcp import ClientSession
            from mcp.client.streamable_http import streamable_http_client
        except ImportError as e:  # pragma: no cover - dependency is installed with gemflow MCP support
            raise StitchConfigError(f"MCP client dependency 없음: {e}") from e
        async with httpx2.AsyncClient(headers=self.headers(), timeout=self.timeout) as http_client:
            async with streamable_http_client(self.base_url, http_client=http_client) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments, read_timeout_seconds=self.timeout)
                    return parse_tool_result(result, name)

    def call_tool(self, name: str, arguments: dict | None = None) -> Any:
        return asyncio.run(self.call_tool_async(name, arguments))

    def list_projects(self) -> Any:
        return self.call_tool("list_projects", {})

    def create_project(self, title: str) -> Any:
        if not str(title or "").strip():
            raise ValueError("project title이 비어 있음")
        return self.call_tool("create_project", {"title": title})

    def list_screens(self, project: str) -> Any:
        return self.call_tool("list_screens", {"projectId": normalize_project_id(project)})

    def get_screen(self, screen_name: str) -> Any:
        if not str(screen_name or "").startswith("projects/") or "/screens/" not in str(screen_name):
            raise ValueError("screen name은 projects/{project}/screens/{screen} 형식이어야 함")
        return self.call_tool("get_screen", {"name": screen_name})

    def generate_screen(self, project: str, prompt: str, device_type: str = "DESKTOP", model_id: str | None = None,
                        design_system: str | None = None) -> Any:
        return self.call_tool("generate_screen_from_text",
                              generate_screen_args(project, prompt, device_type, model_id, design_system))
