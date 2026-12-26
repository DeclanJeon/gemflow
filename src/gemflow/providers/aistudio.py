"""Gemini Developer API (AI Studio) via the Interactions API. Metered: router gates every call."""

from __future__ import annotations

import base64
import mimetypes
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gemflow import paths, pricing
from gemflow.config import Settings
from gemflow.domain import (
    ContentRefused,
    Estimate,
    GenRequest,
    Outcome,
    QuotaExhausted,
    Success,
    Transient,
    UiDrift,
    Unsupported,
)

_EXT = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav",
        "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "video/mp4": ".mp4"}
_DEFAULT_EXT = {"music": ".mp3", "image": ".png", "video": ".mp4"}
_OUTPUT_ATTR = {"music": "output_audio", "image": "output_image", "video": "output_video"}


def load_api_key() -> str | None:
    if key := os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return key
    env = paths.config_dir() / ".env"
    if env.is_file():
        for line in env.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v.strip():
                return v.strip().strip("'\"")
    return None


def _default_client(key: str) -> Any:
    from google import genai

    return genai.Client(api_key=key)


class AiStudioProvider:
    name = "aistudio"
    billing = "metered"

    def __init__(
        self,
        settings: Settings,
        api_key_loader: Callable[[], str | None] = load_api_key,
        client_factory: Callable[[str], Any] = _default_client,
    ) -> None:
        self.settings = settings
        self._key = api_key_loader
        self._client_factory = client_factory

    def model_for(self, req: GenRequest) -> str:
        if req.model:
            return req.model
        m = self.settings.models
        if req.kind == "music":
            return m["music_clip"] if req.clip else m["music"]
        if req.kind == "image":
            return m["image_pro"] if req.pro else m["image"]
        return m["video"]

    def unsupported_reason(self, req: GenRequest) -> str | None:
        if not self._key():
            return "GEMINI_API_KEY 없음 (환경변수 또는 ~/.config/gemflow/.env)"
        if req.kind == "image" and req.count > 4:
            return "API 경로는 한 번에 4장까지"  # one approval should not buy a large batch
        if any(not Path(r).is_file() for r in req.refs):
            return "API 경로는 로컬 파일 참조만 지원 (Flow 미디어 ID 참조는 Flow 전용)"
        if req.kind == "video" and len(req.refs) > 3:
            return "Omni 참조 이미지는 최대 3개"
        return None

    def estimate(self, req: GenRequest) -> Estimate:
        return pricing.estimate(self.model_for(req), req)

    def _input(self, req: GenRequest) -> Any:
        if not req.refs:
            return req.prompt
        parts: list[dict] = [{"type": "text", "text": req.prompt}]
        for ref in req.refs:
            p = Path(ref)
            mime = mimetypes.guess_type(p.name)[0] or "image/png"
            parts.append({"type": "image", "data": base64.b64encode(p.read_bytes()).decode(), "mime_type": mime})
        return parts

    def _response_format(self, req: GenRequest) -> dict | None:
        if req.kind == "video":
            rf: dict = {"type": "video"}
            if req.aspect:
                rf["aspect_ratio"] = req.aspect
            if req.duration:
                rf["duration"] = f"{req.duration}s"
            return rf
        if req.kind == "image" and req.aspect:
            return {"type": "image", "aspect_ratio": req.aspect}
        return None

    def generate(self, req: GenRequest, account: str | None, out_dir: Path) -> Outcome:
        if reason := self.unsupported_reason(req):
            return Unsupported(reason)
        client = self._client_factory(self._key())
        body: dict[str, Any] = {"model": self.model_for(req), "input": self._input(req)}
        if rf := self._response_format(req):
            body["response_format"] = rf
        files: list[Path] = []
        text: str | None = None
        usages: list[dict | None] = []
        try:
            for i in range(max(1, req.count) if req.kind == "image" else 1):
                res = client.interactions.create(**body)
                out = getattr(res, _OUTPUT_ATTR[req.kind], None)
                if out is None or not getattr(out, "data", None):
                    return UiDrift(f"API 응답에 {req.kind} 결과가 없음: {getattr(res, 'output_text', None)!r}")
                mime = getattr(out, "mime_type", None) or ""
                ext = _EXT.get(mime, _DEFAULT_EXT[req.kind])
                out_dir.mkdir(parents=True, exist_ok=True)
                f = out_dir / f"aistudio_{i}{ext}"
                f.write_bytes(base64.b64decode(out.data))
                files.append(f)
                text = getattr(res, "output_text", None) or text
                u = getattr(res, "usage", None)
                usages.append(u.model_dump() if hasattr(u, "model_dump") else (u if isinstance(u, dict) else None))
        except Exception as e:  # noqa: BLE001 - classified below
            if not files:
                return _classify(e)
            # the failed call may still have been billed: never claim an "actual" cost for a partial result
            partial = f"{len(files)}/{req.count}"
            return Success(files=files, text=text, meta={"model": body["model"], "partial": partial,
                                                         "partial_error": str(_classify(e))})
        meta = {"model": body["model"]}
        if merged := _merge_usage(usages):
            meta["usage"] = merged
        return Success(files=files, text=text, meta=meta)


def _merge_usage(usages: list[dict | None]) -> dict | None:
    """Sum the usage blocks of several calls; ``None`` if any call reported none (cost then stays an estimate)."""
    if not usages or any(u is None for u in usages):
        return None
    merged: dict = {"total_input_tokens": 0, "output_tokens_by_modality": []}
    by: dict[str, int] = {}
    for u in usages:
        merged["total_input_tokens"] += int(u.get("total_input_tokens") or 0)
        for o in u.get("output_tokens_by_modality") or []:
            by[str(o.get("modality"))] = by.get(str(o.get("modality")), 0) + int(o.get("tokens") or 0)
    merged["output_tokens_by_modality"] = [{"modality": m, "tokens": t} for m, t in by.items()]
    return merged


def _classify(e: Exception) -> Outcome:
    import httpx

    if isinstance(e, (httpx.TimeoutException, httpx.TransportError, TimeoutError, ConnectionError)):
        return Transient(f"{type(e).__name__}: {e}")
    code = getattr(e, "code", None)
    status = str(getattr(e, "status", "") or "")
    msg = f"{code} {status} {getattr(e, 'message', '') or e}"
    low = msg.lower()
    if code == 429 or "RESOURCE_EXHAUSTED" in status:
        return QuotaExhausted(f"AI Studio 한도: {msg}")
    if "safety" in low or "blocked" in low or "prohibited" in low:
        return ContentRefused(msg)
    if code in (500, 502, 503, 504):
        return Transient(msg)
    return UiDrift(f"AI Studio 오류: {msg}")
