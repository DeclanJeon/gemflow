"""Flow Music advanced-operation request surface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from gemflow.domain import AuthRequired, Blocked, ContentRefused, QuotaExhausted, Success, Transient, UiDrift, Unsupported

MusicOperation = Literal["edit", "cover", "extend", "stems", "music_video"]
OPERATIONS = {"edit", "cover", "extend", "stems", "music_video"}


@dataclass(frozen=True)
class MusicOpRequest:
    operation: MusicOperation
    target: str
    instruction: str = ""
    style: str | None = None
    part: str | None = None
    execute: bool = False

    @classmethod
    def from_values(cls, operation: str, target: str, instruction: str = "", style: str | None = None,
                    part: str | None = None, execute: bool = False) -> MusicOpRequest:
        op = operation.strip().replace("-", "_")
        if op not in OPERATIONS:
            raise ValueError(f"지원하지 않는 music operation: {operation!r}")
        target = target.strip()
        if not target:
            raise ValueError("target이 비어 있음 — 곡 참조 또는 파일이 필요")
        instruction = instruction.strip()
        style = style.strip() if isinstance(style, str) else style
        part = part.strip() if isinstance(part, str) else part
        if op in {"edit", "music_video"} and not instruction:
            raise ValueError(f"{op}에는 instruction이 필요")
        if op == "cover" and not style:
            raise ValueError("cover에는 style이 필요")
        if op == "extend" and not part:
            part = "outro"
        return cls(operation=op, target=target, instruction=instruction, style=style, part=part, execute=execute)


def required_actions(req: MusicOpRequest) -> set[str]:
    if req.operation in {"edit", "cover", "extend"}:
        return {"composer_input", "submit"}
    if req.operation in {"stems", "music_video"}:
        return {"composer_input", "submit"}
    return set()


def outcome_dict(out) -> dict:
    if isinstance(out, Success):
        return {"status": "succeeded", "files": [str(f) for f in out.files], "text": out.text, "meta": out.meta}
    if isinstance(out, Unsupported):
        return {"status": "unsupported", "detail": out.reason}
    if isinstance(out, UiDrift):
        return {"status": "ui_drift", "detail": out.detail}
    if isinstance(out, AuthRequired):
        return {"status": "auth_required", "detail": out.detail}
    if isinstance(out, QuotaExhausted):
        return {"status": "quota_exhausted", "detail": out.detail}
    if isinstance(out, Blocked):
        return {"status": "blocked", "detail": out.reason}
    if isinstance(out, ContentRefused):
        return {"status": "content_refused", "detail": out.reason}
    if isinstance(out, Transient):
        return {"status": "transient", "detail": out.detail, "retryable": out.retryable}
    return {"status": "error", "detail": str(out)}
