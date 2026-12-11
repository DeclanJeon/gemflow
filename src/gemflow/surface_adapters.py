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


def pomelli_adapter() -> UnsupportedSurfaceAdapter:
    return UnsupportedSurfaceAdapter(
        "pomelli", "Pomelli",
        "공식 API가 확인되지 않아 브랜드 DNA·캠페인 생성을 직접 자동화하지 않음",
    )


def stitch_adapter() -> UnsupportedSurfaceAdapter:
    return UnsupportedSurfaceAdapter(
        "stitch", "Stitch",
        "공식 API가 확인되지 않아 UI 캔버스 생성을 직접 자동화하지 않음",
    )


def available_adapters() -> dict[str, UnsupportedSurfaceAdapter]:
    return {"pomelli": pomelli_adapter(), "stitch": stitch_adapter()}
