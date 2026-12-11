"""Fail-closed adapter contracts for external creative surfaces."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UnsupportedSurfaceAdapter:
    name: str
    label: str
    reason: str

    def capabilities(self) -> dict:
        return {"adapter": self.name, "label": self.label, "automation": "unsupported", "reason": self.reason,
                "execution": "fail-closed"}

    def plan(self, brief: str) -> dict:
        return {"status": "unsupported", "adapter": self.name,
                "detail": self.reason + " — role+accessible-name UI 계약 recon과 별도 실행 승인이 필요",
                "brief": brief}


class PomelliSurfaceAdapter:
    name = "pomelli"
    label = "Pomelli"

    def capabilities(self) -> dict:
        return {"adapter": self.name, "label": self.label, "automation": "browser-contract",
                "reason": "공식 API는 없지만 role/text 계약 기반 campaign brief 표면 구현",
                "execution": "execute 옵션 필요; 공유/게시는 금지"}

    def plan(self, brief: str) -> dict:
        return {"status": "ready", "adapter": self.name,
                "detail": "dry-run 후 execute로 campaign brief 생성 — role/text 계약 불일치 시 fail-closed", "brief": brief}


def pomelli_adapter() -> PomelliSurfaceAdapter:
    return PomelliSurfaceAdapter()


class StitchSurfaceAdapter:
    name = "stitch"
    label = "Stitch"

    def capabilities(self) -> dict:
        return {"adapter": self.name, "label": self.label, "automation": "official-api",
                "reason": "공식 Stitch MCP API 사용 — STITCH_API_KEY 또는 STITCH_ACCESS_TOKEN 필요",
                "execution": "cli/mcp stitch 명령"}

    def plan(self, brief: str) -> dict:
        return {"status": "ready", "adapter": self.name,
                "detail": "gemflow stitch generate --project-id ID --prompt ... --out DIR", "brief": brief}


def stitch_adapter() -> StitchSurfaceAdapter:
    return StitchSurfaceAdapter()


def available_adapters() -> dict[str, UnsupportedSurfaceAdapter]:
    return {"pomelli": pomelli_adapter(), "stitch": stitch_adapter()}
