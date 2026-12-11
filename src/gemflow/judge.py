"""Opt-in multimodal LLM judge for eval artifacts."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from gemflow import paths

DEFAULT_JUDGE_MODEL = "gemini-3.8-flash"
DEFAULT_RUBRIC = "프롬프트와의 일치, 시각/청각 완성도, 실제 사용 가능성을 평가"
MAX_INLINE_BYTES = 20 * 1024 * 1024

_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "number", "description": "0.0부터 1.0 사이 종합 점수"},
        "passed": {"type": "boolean", "description": "사용 가능한 품질인지"},
        "rationale": {"type": "string", "description": "두세 문장의 구체적 근거"},
    },
    "required": ["score", "passed", "rationale"],
}


@dataclass(frozen=True)
class JudgeConfig:
    enabled: bool = False
    model: str = DEFAULT_JUDGE_MODEL
    min_score: float = 0.7
    rubric: str = DEFAULT_RUBRIC
    max_inline_bytes: int = MAX_INLINE_BYTES

    @classmethod
    def from_mapping(cls, data: dict | None) -> JudgeConfig:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("judge 설정은 object여야 함")
        enabled = data.get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("judge.enabled는 boolean이어야 함")
        model = str(data.get("model") or DEFAULT_JUDGE_MODEL)
        min_score = data.get("min_score", 0.7)
        if isinstance(min_score, bool) or not isinstance(min_score, (int, float)) or not 0 <= float(min_score) <= 1:
            raise ValueError("judge.min_score는 0..1 숫자여야 함")
        rubric = str(data.get("rubric") or DEFAULT_RUBRIC)
        max_inline_bytes = data.get("max_inline_bytes", MAX_INLINE_BYTES)
        if isinstance(max_inline_bytes, bool) or not isinstance(max_inline_bytes, int) or max_inline_bytes < 1:
            raise ValueError("judge.max_inline_bytes는 양의 정수여야 함")
        return cls(enabled=enabled, model=model, min_score=float(min_score), rubric=rubric,
                   max_inline_bytes=max_inline_bytes)

    def to_dict(self) -> dict:
        return {"enabled": self.enabled, "model": self.model, "min_score": self.min_score,
                "rubric": self.rubric, "max_inline_bytes": self.max_inline_bytes}


def _usage_dict(usage: Any) -> dict | None:
    if usage is None:
        return None
    if hasattr(usage, "model_dump"):
        return usage.model_dump()
    return usage if isinstance(usage, dict) else None


def _media_type(path: Path, kind: str) -> str | None:
    if kind == "image":
        return "image"
    if kind == "video":
        return "video"
    if kind == "music":
        return "audio"
    return None


def _extract_json(text: str) -> dict:
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, flags=re.S)
    if match:
        value = json.loads(match.group(0))
        if isinstance(value, dict):
            return value
    raise ValueError("judge 응답이 JSON object가 아님")


class GeminiJudge:
    """Metered Gemini API judge. Construct only after the caller explicitly opts in."""

    def __init__(self, config: JudgeConfig | None = None, client_factory: Callable[[str], Any] | None = None) -> None:
        self.config = config or JudgeConfig(enabled=True)
        self.client_factory = client_factory or self._default_client_factory

    @staticmethod
    def _default_client_factory(api_key: str):
        from google import genai

        return genai.Client(api_key=api_key)

    def _key(self) -> str | None:
        if key := os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
            return key
        env = paths.config_dir() / ".env"
        if env.is_file():
            for line in env.read_text().splitlines():
                key, _, value = line.partition("=")
                if key.strip() in {"GEMINI_API_KEY", "GOOGLE_API_KEY"} and value.strip():
                    return value.strip().strip("'\"")
        return None

    def evaluate(self, *, kind: str, files: list[Path], prompt: str, expect: dict) -> dict:
        key = self._key()
        if not key:
            return {"status": "error", "detail": "Gemini judge API key가 없음 — GEMINI_API_KEY 또는 GOOGLE_API_KEY 필요",
                    "model": self.config.model}
        media_type = _media_type(Path(files[0]) if files else Path(""), kind)
        existing = [Path(f) for f in files if Path(f).is_file()]
        if not existing:
            return {"status": "skipped", "detail": "judge할 파일이 없음", "model": self.config.model}
        too_large = [f for f in existing if f.stat().st_size > self.config.max_inline_bytes]
        if too_large:
            return {"status": "skipped",
                    "detail": "인라인 judge 크기 초과: " + ", ".join(f.name for f in too_large),
                    "model": self.config.model}
        parts: list[dict[str, Any]] = [{"type": "text", "text": self._prompt(kind, prompt, expect)}]
        for f in existing:
            mime = mimetypes.guess_type(f.name)[0] or f"{media_type}/octet-stream"
            parts.append({"type": media_type, "data": base64.b64encode(f.read_bytes()).decode(), "mime_type": mime})
        try:
            client = self.client_factory(key)
            response = client.interactions.create(
                model=self.config.model,
                input=parts,
                response_format={"type": "text", "mime_type": "application/json", "schema": _JSON_SCHEMA},
            )
            parsed = _extract_json(str(getattr(response, "output_text", "") or ""))
            score = float(parsed.get("score"))
            if not 0 <= score <= 1:
                raise ValueError("score가 0..1 범위를 벗어남")
            model_passed = bool(parsed.get("passed"))
            passed = model_passed and score >= self.config.min_score
            result = {"status": "pass" if passed else "fail", "score": score, "passed": passed,
                      "model_passed": model_passed, "min_score": self.config.min_score,
                      "rationale": str(parsed.get("rationale") or ""), "model": self.config.model}
            if usage := _usage_dict(getattr(response, "usage", None)):
                result["usage"] = usage
            return result
        except Exception as e:  # noqa: BLE001 - judge failure must not hide deterministic evidence
            return {"status": "error", "detail": f"judge 호출/파싱 실패: {type(e).__name__}: {str(e)[:240]}",
                    "model": self.config.model}

    def _prompt(self, kind: str, prompt: str, expect: dict) -> str:
        return (
            "You are a strict multimodal generation evaluator. Return only the requested JSON object.\n"
            f"Artifact kind: {kind}\n"
            f"Original prompt: {prompt}\n"
            f"Deterministic expectations: {json.dumps(expect, ensure_ascii=False, sort_keys=True)}\n"
            f"Rubric: {self.config.rubric}\n"
            "Score from 0.0 to 1.0. Be strict: artifacts that miss the subject, are unusable, or contain obvious artifacts should score low."
        )
