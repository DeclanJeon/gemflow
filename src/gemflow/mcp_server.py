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


def _service_obj():
    return _service()


def _studio():
    from gemflow.config import Settings
    from gemflow.notebook import Studio

    return Studio(Settings.load())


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


@server.tool(description="이미지 생성 (Flow의 Nano Banana 3 → 소진 시 승인 후 Nano Banana API). refs는 로컬 파일 또는 Flow 미디어 "
             "UUID(최대 14장), thinking은 low/medium/high, project는 같은 Flow 프로젝트에서 이어 만들 때, "
             "characters는 저장된 Flow 캐릭터 ID, transparent=true면 투명 배경 RGBA PNG(알파 검사). 프롬프트에 @이름으로 저장 캐릭터를 부를 수 있다. " + APPROVAL_RULE)
async def gemflow_image(prompt: str, refs: list[str] | None = None, aspect: str | None = None, count: int = 1,
                        pro: bool = False, model: str | None = None, thinking: Literal["low", "medium", "high"] | None = None,
                        project: str | None = None, characters: list[str] | None = None,
                        transparent: bool = False, via: Via = None, account: str | None = None) -> str:
    return await _submit(GenRequest(kind="image", prompt=prompt, refs=tuple(refs or ()), aspect=aspect,
                                    count=count, pro=pro, model=model, thinking=thinking, project=project,
                                    characters=tuple(characters or ()), transparent=transparent), via, account)


@server.tool(description="Flow가 만든 이미지를 2K/4K로 업스케일. media_id는 gemflow_image 결과 파일 옆 .json의 meta.media_ids. "
             "4k는 Flow Ultra 요금제만.")
async def gemflow_image_upscale(media_id: str, scale: Literal["2k", "4k"] = "2k", account: str | None = None,
                                project: str | None = None) -> str:
    res = await asyncio.to_thread(_service().upscale, media_id, scale, account, project)
    return json.dumps(res, ensure_ascii=False)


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


@server.tool(description="한도 소진된 경로.")
async def gemflow_quota() -> str:
    return json.dumps(_service().quota(), ensure_ascii=False)


@server.tool(description="최근 N일 사용량: 경로별 생성 수, Flow 크레딧, API 비용.")
async def gemflow_usage(days: int = 7) -> str:
    return json.dumps(_service().usage(max(1, min(days, 365))), ensure_ascii=False)


@server.tool(description="이번 달 AI Studio API 지출.")
async def gemflow_spend() -> str:
    return json.dumps(_service().spend(), ensure_ascii=False)


STUDIO_RULE = ("NotebookLM 작업은 몇 분 걸린다. status=running이면 gemflow_studio_job(id)을 잠시 뒤 다시 호출해 "
               "생성 완료와 다운로드까지 진행시켜라. 완료되면 files에 경로가 있다.")


def _studio_out(job: dict) -> str:
    if job["status"] == "running":
        job = {**job, "instruction": STUDIO_RULE}
    return json.dumps(job, ensure_ascii=False)


@server.tool(description="NotebookLM으로 만들기. request에 \"이 소재로 흑백만화 만들어줘\", \"팟캐스트 만들어줘\" 같은 문장을 그대로 "
             "넣는다(만화·팟캐스트·영상 개요·슬라이드·인포그래픽·보고서·퀴즈·플래시카드·마인드맵·데이터 표). 소재는 texts/urls/"
             "youtube/files 또는 기존 notebook_id. kind로 종류를 직접 지정할 수 있다. " + STUDIO_RULE)
async def gemflow_make(request: str, texts: list[str] | None = None, urls: list[str] | None = None,
                       youtube: list[str] | None = None, files: list[str] | None = None,
                       notebook_id: str | None = None, kind: str | None = None, title: str = "",
                       language: str | None = None) -> str:
    from gemflow import notebook as nbk

    try:
        req, note = nbk.request_from_text(request, kind=kind, texts=texts or (), urls=urls or (), youtube=youtube or (),
                                          files=files or (), notebook_id=notebook_id, title=title, language=language)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)

    def go() -> dict:
        studio = _studio()
        job = studio.start(req)
        while job["status"] == "running" and job["phase"] != "generating":
            job = studio.advance(job["id"])
        if note:
            job["note"] = note
        return job

    return _studio_out(await asyncio.to_thread(go))


@server.tool(description="NotebookLM 작업을 한 단계 진행(생성 상태 확인 → 완료되면 다운로드). " + STUDIO_RULE)
async def gemflow_studio_job(job_id: str) -> str:
    try:
        job = await asyncio.to_thread(lambda: _studio().advance(job_id))
    except KeyError as e:
        return json.dumps({"status": "error", "detail": str(e.args[0])}, ensure_ascii=False)
    return _studio_out(job)


@server.tool(description="최근 NotebookLM 작업 목록.")
async def gemflow_studio_list() -> str:
    return json.dumps(_studio().list_jobs(), ensure_ascii=False)


@server.tool(description="패럴랙스 사이트 장면 스펙 초안(JSON)을 브리프에서 만든다. 생성 전에 문구·프롬프트를 다듬어 "
             "gemflow_parallax_build에 넘겨라. 비용·승인 없음(Flow 구독).")
async def gemflow_parallax_plan(brief: str, scenes: int = 5, style: str = "") -> str:
    from gemflow import parallax as pxm

    spec = pxm.plan(brief, scenes=scenes, style=style)
    return json.dumps({"spec": spec.to_dict(), "generations": spec.total_generations()}, ensure_ascii=False)


_PX_THREADS: dict[str, object] = {}


@server.tool(description="패럴랙스 사이트 빌드를 백그라운드로 시작(Flow Nano Banana 3 투명 레이어, 층마다 30~60초 간격). "
             "spec은 gemflow_parallax_plan 결과의 spec. 진행은 gemflow_parallax_status(out_dir). 같은 out_dir로 다시 "
             "부르면 만든 레이어를 건너뛰고 이어서 진행한다. dry_run=true면 호출 계획만 돌려준다.")
async def gemflow_parallax_build(spec: dict, out_dir: str, retries: int = 2, dry_run: bool = False) -> str:
    from pathlib import Path

    from gemflow import parallax as pxm

    try:
        s = pxm.Spec.from_dict(spec)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    if dry_run:
        return json.dumps(pxm.build(s, Path(out_dir), None, dry_run=True), ensure_ascii=False)
    t = _PX_THREADS.get(out_dir)
    if t is not None and t.is_alive():
        return json.dumps({"status": "running", "detail": "이미 진행 중 — gemflow_parallax_status로 확인"}, ensure_ascii=False)
    gen = pxm.service_generator(_service_obj())
    _PX_THREADS[out_dir] = pxm.start_background(s, Path(out_dir), gen, retries=retries)
    return json.dumps({"status": "started", "out_dir": out_dir, "total": s.total_generations(),
                       "instruction": "gemflow_parallax_status(out_dir)로 진행을 확인하라. 완료되면 index.html이 생긴다."},
                      ensure_ascii=False)


@server.tool(description="패럴랙스 빌드 진행 상태(progress.json): state=running|done|failed, done/total, detail.")
async def gemflow_parallax_status(out_dir: str) -> str:
    from pathlib import Path

    f = Path(out_dir) / "progress.json"
    if not f.is_file():
        return json.dumps({"status": "error", "detail": "진행 기록 없음 — 빌드를 시작하지 않았거나 경로가 다름"}, ensure_ascii=False)
    data = json.loads(f.read_text())
    if data.get("state") == "done":
        data["entry"] = str(Path(out_dir) / "index.html")
    return json.dumps(data, ensure_ascii=False)


def run(transport: str = "stdio", host: str = "127.0.0.1", port: int = 18792) -> None:
    if transport == "stdio":
        server.run("stdio")
        return
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = [f"{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                         allowed_origins=[f"http://{h}" for h in hosts])
    # One process for every agent session: jobs, parallax threads and the Flow pace state are shared.
    server.run("streamable-http", host=host, port=port, transport_security=security, session_idle_timeout=3600)
