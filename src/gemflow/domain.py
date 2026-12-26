"""Core value types shared by router, providers, CLI and MCP."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

Kind = Literal["music", "image", "video"]
KINDS: tuple[Kind, ...] = ("music", "image", "video")


@dataclass(frozen=True)
class GenRequest:
    kind: Kind
    prompt: str
    refs: tuple[str, ...] = ()
    aspect: str | None = None
    count: int = 1
    duration: int | None = None
    clip: bool = False
    pro: bool = False
    model: str | None = None  # per-request model override (Flow alias like veo-lite, or an API model id)
    ref_mode: Literal["initial_frame", "r2v"] | None = None
    # Flow image extras (Nano Banana): thinking level, an existing Flow project (continuity across a series)
    # and saved Flow character entity ids. Ignored by every other path.
    thinking: Literal["low", "medium", "high"] | None = None
    project: str | None = None
    characters: tuple[str, ...] = ()
    transparent: bool = False  # Nano Banana 3 true transparency (RGBA PNG), checked after generation

    def validate(self) -> None:
        if not self.prompt.strip():
            raise ValueError("프롬프트가 비어 있음")
        if not 1 <= self.count <= 8:  # 5~8 only the Gemini agent can draw (one message)
            raise ValueError("count는 1~8")
        if self.duration is not None and not 3 <= self.duration <= 15:
            raise ValueError("duration은 3~15초")
        if self.ref_mode == "r2v" and self.kind != "video":
            raise ValueError("ref_mode=r2v는 video에서만 지원")
        allowed = {"image": {"9:16", "16:9", "1:1", "4:3", "3:4"}, "video": {"9:16", "16:9"}}
        if self.aspect and self.kind in allowed and self.aspect not in allowed[self.kind]:
            raise ValueError(f"{self.kind} 비율 미지원: {self.aspect} (가능: {', '.join(sorted(allowed[self.kind]))})")
        if self.aspect and self.kind == "music":
            raise ValueError("음악에는 aspect 없음")
        if (self.thinking or self.characters or self.transparent) and self.kind != "image":
            raise ValueError("thinking/characters/transparent는 image에서만 지원")
        if self.project and self.kind == "music":
            raise ValueError("음악에는 project 없음")

    def to_json(self) -> str:
        d = asdict(self)
        d["refs"] = list(self.refs)
        d["characters"] = list(self.characters)
        # keep the digest of requests that do not use the Flow image extras identical to older releases
        for k in ("thinking", "project"):
            if d[k] is None:
                del d[k]
        if not d["characters"]:
            del d["characters"]
        if not d["transparent"]:
            del d["transparent"]
        return json.dumps(d, sort_keys=True, ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> GenRequest:
        d = json.loads(s)
        d["refs"] = tuple(d.get("refs") or ())
        d.setdefault("model", None)
        d.setdefault("ref_mode", None)
        d.setdefault("thinking", None)
        d.setdefault("project", None)
        d.setdefault("transparent", False)
        d["characters"] = tuple(d.get("characters") or ())
        return cls(**d)

    def digest(self) -> str:
        h = hashlib.sha256(self.to_json().encode())
        for ref in self.refs:
            p = Path(ref)
            if p.is_file():
                h.update(hashlib.sha256(p.read_bytes()).digest())
        return h.hexdigest()


@dataclass(frozen=True)
class Route:
    provider: str
    account: str | None = None

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.account}" if self.account else self.provider


@dataclass(frozen=True)
class Estimate:
    usd_low: float
    usd_high: float
    model: str
    note: str = ""
    known: bool = True

    def label(self) -> str:
        if not self.known:
            return "알 수 없음 (가격 정보 없음)"
        if abs(self.usd_high - self.usd_low) < 1e-9:
            return f"${self.usd_high:.2f}"
        return f"${self.usd_low:.2f}~{self.usd_high:.2f}"


# ---- outcomes -------------------------------------------------------------


@dataclass
class Success:
    files: list[Path]
    text: str | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class QuotaExhausted:
    detail: str = ""
    reset_at: datetime | None = None


@dataclass
class Unsupported:
    reason: str


@dataclass
class Blocked:
    reason: str


@dataclass
class AuthRequired:
    detail: str = ""


@dataclass
class UiDrift:
    detail: str


@dataclass
class ContentRefused:
    reason: str


@dataclass
class Transient:
    detail: str
    retryable: bool = True


Outcome = (
    Success
    | QuotaExhausted
    | Unsupported
    | Blocked
    | AuthRequired
    | UiDrift
    | ContentRefused
    | Transient
)


class Provider(Protocol):
    name: str
    billing: Literal["subscription", "metered"]

    def unsupported_reason(self, req: GenRequest) -> str | None: ...

    def estimate(self, req: GenRequest) -> Estimate | None: ...

    def generate(self, req: GenRequest, account: str | None, out_dir: Path) -> Outcome: ...


def is_plain_batch(req: GenRequest) -> bool:
    """Several pictures with no direct-only option (model, pro, thinking): the job the Flow agent can take."""
    return req.kind == "image" and req.count > 1 and not (req.model or req.pro or req.thinking)
