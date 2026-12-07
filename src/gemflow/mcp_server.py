"""stdio MCP server exposing gemflow to agents."""

from __future__ import annotations

import asyncio
import json
from typing import Literal

from mcp.server.mcpserver import MCPServer

from gemflow.domain import GenRequest

APPROVAL_RULE = (
    "status가 needs_approval이면 구독 한도가 소진되어 유료 AI Studio API가 필요하다는 뜻이다. "
    "approval의 모델·예상 비용·사유를 사용자에게 그대로 보여 주고, 사용자가 명시적으로 동의한 경우에만 "
    "gemflow_approve를 호출하라. 사용자에게 묻지 않고 승인하지 마라."
)

server = MCPServer(
    name="gemflow",
    instructions=(
        "Gemini 구독 한도(Flow Music·Gemini 웹·Google Flow)로 음악·이미지·영상을 생성한다. "
        "생성 도구는 최대 150초 기다린 뒤 status=running과 job_id를 돌려줄 수 있다; 그러면 gemflow_job으로 확인하라. "
        + APPROVAL_RULE
    ),
)

_svc = None


def _service():
    global _svc
    if _svc is None:
        from gemflow.service import Service

        _svc = Service.default()
    return _svc


def _out(res) -> str:
    d = res.to_dict()
    if d["status"] == "needs_approval":
        d["instruction"] = APPROVAL_RULE
    elif d["status"] == "running":
        d["instruction"] = "아직 생성 중. 잠시 후 gemflow_job(job_id)으로 확인하라."
    return json.dumps(d, ensure_ascii=False)


async def _submit(req: GenRequest, via: str | None, account: str | None) -> str:
    req.validate()  # ValueError -> MCP error result, nothing is spent
    svc = _service()
    res = await asyncio.to_thread(svc.submit_background, req, via, account, svc.settings.mcp_wait_s)
    return _out(res)


Via = Literal["gemini_web", "flow", "flow_music", "api"] | None


@server.tool(description="음악 생성 (Flow Music 구독 → Gemini 웹, 이후 종료). " + APPROVAL_RULE)
async def gemflow_music(prompt: str, clip: bool = False, image_refs: list[str] | None = None,
                        via: Via = None, account: str | None = None) -> str:
    if via == "api":
        return json.dumps({"status": "error", "detail": "음악 API fallback은 없음 — flow_music 또는 gemini_web을 사용"}, ensure_ascii=False)
    return await _submit(GenRequest(kind="music", prompt=prompt, clip=clip, refs=tuple(image_refs or ())),
                         via, account)


@server.tool(description="이미지 생성 (Flow → Gemini 웹 → 승인 후 Nano Banana API). " + APPROVAL_RULE)
async def gemflow_image(prompt: str, refs: list[str] | None = None, aspect: str | None = None, count: int = 1,
                        pro: bool = False, via: Via = None, account: str | None = None) -> str:
    return await _submit(GenRequest(kind="image", prompt=prompt, refs=tuple(refs or ()), aspect=aspect,
                                    count=count, pro=pro), via, account)


@server.tool(description="영상 생성 (Flow → Gemini 웹 → 승인 후 Omni API). " + APPROVAL_RULE)
async def gemflow_video(prompt: str, initial_frame: str | None = None, refs: list[str] | None = None,
                        aspect: str | None = None, duration: int | None = None,
                        via: Via = None, account: str | None = None) -> str:
    if initial_frame and refs:
        return json.dumps({"status": "error", "detail": "initial_frame과 refs는 동시에 사용할 수 없음"}, ensure_ascii=False)
    if refs:
        req = GenRequest(kind="video", prompt=prompt, refs=tuple(refs), aspect=aspect, duration=duration, ref_mode="r2v")
    elif initial_frame:
        req = GenRequest(kind="video", prompt=prompt, refs=(initial_frame,), aspect=aspect, duration=duration,
                         ref_mode="initial_frame")
    else:
        req = GenRequest(kind="video", prompt=prompt, refs=(), aspect=aspect, duration=duration)
    return await _submit(req, via, account)


@server.tool(description="사용자가 비용에 명시적으로 동의한 승인 1건을 실행한다 (API 1회 호출, 과금). "
             "반드시 사용자에게 모델과 예상 비용을 보여 주고 동의를 받은 뒤에만 호출할 것.")
async def gemflow_approve(approval_id: str) -> str:
    return _out(await asyncio.to_thread(_service().approve, approval_id, "mcp"))


@server.tool(description="작업 상태·결과 파일 조회.")
async def gemflow_job(job_id: str) -> str:
    return _out(_service().job(job_id))


@server.tool(description="보류/실패 작업을 구독 경로부터 다시 시도. API가 필요하면 다시 needs_approval을 돌려준다.")
async def gemflow_retry(job_id: str) -> str:
    return _out(await asyncio.to_thread(_service().retry, job_id, None))


@server.tool(description="한도 소진된 경로와 차단된 계정.")
async def gemflow_quota() -> str:
    return json.dumps(_service().quota(), ensure_ascii=False)


@server.tool(description="최근 N일 사용량: 경로별 생성 수, Flow 크레딧, API 비용.")
async def gemflow_usage(days: int = 7) -> str:
    return json.dumps(_service().usage(max(1, min(days, 365))), ensure_ascii=False)


@server.tool(description="이번 달 AI Studio API 지출.")
async def gemflow_spend() -> str:
    return json.dumps(_service().spend(), ensure_ascii=False)


def run() -> None:
    server.run("stdio")
