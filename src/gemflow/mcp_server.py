"""MCP server exposing gemflow to agents (stdio per session, or one shared streamable-HTTP server).

Generation runs on gemini.google.com (the Gemini Agent surface by default); there is no gflow/Flow dependency.
"""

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
        "Gemini 구독 한도(gemini.google.com 에이전트, 음악은 Flow Music 보조)로 음악·이미지·영상을 생성한다. "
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


Via = Literal["flow", "gemini_web", "flow_music", "api"] | None


@server.tool(description="음악 생성 (Gemini 웹 에이전트 → Flow Music, 이후 종료). " + APPROVAL_RULE)
async def gemflow_music(prompt: str, clip: bool = False, image_refs: list[str] | None = None,
                        via: Via = None, account: str | None = None) -> str:
    if via == "api":
        return json.dumps({"status": "error", "detail": "음악 API fallback은 없음 — gemini_web 또는 flow_music을 사용"}, ensure_ascii=False)
    return await _submit(GenRequest(kind="music", prompt=prompt, clip=clip, refs=tuple(image_refs or ())),
                         via, account)


def _run_music_op(operation: str, target: str, instruction: str = "", style: str | None = None,
                  part: str | None = None, account: str | None = None, execute: bool = False,
                  out_dir: str | None = None) -> str:
    from pathlib import Path

    from gemflow.config import Settings
    from gemflow.music_ops import MusicOpRequest, outcome_dict
    from gemflow.providers.flow_music.driver import FlowMusicProvider

    try:
        req = MusicOpRequest.from_values(operation, target, instruction=instruction, style=style, part=part, execute=execute)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    out = FlowMusicProvider(Settings.load()).operation(req, account, Path(out_dir) if out_dir else None)
    return json.dumps(outcome_dict(out), ensure_ascii=False)


@server.tool(description="Flow Music 곡 편집 명령 표면. 현재는 UI 계약만 검증하고 크레딧을 쓰는 클릭은 하지 않는다.")
async def gemflow_music_edit(target: str, instruction: str, account: str | None = None, execute: bool = False,
                             out_dir: str | None = None) -> str:
    return _run_music_op("edit", target, instruction=instruction, account=account, execute=execute, out_dir=out_dir)


@server.tool(description="Flow Music 커버 명령 표면. 현재는 UI 계약만 검증하고 크레딧을 쓰는 클릭은 하지 않는다.")
async def gemflow_music_cover(target: str, style: str, account: str | None = None, execute: bool = False,
                              out_dir: str | None = None) -> str:
    return _run_music_op("cover", target, style=style, account=account, execute=execute, out_dir=out_dir)


@server.tool(description="Flow Music 연장 명령 표면. 현재는 UI 계약만 검증하고 크레딧을 쓰는 클릭은 하지 않는다.")
async def gemflow_music_extend(target: str, part: str = "outro", account: str | None = None, execute: bool = False,
                               out_dir: str | None = None) -> str:
    return _run_music_op("extend", target, part=part, account=account, execute=execute, out_dir=out_dir)


@server.tool(description="Flow Music 스템 명령 표면. 현재는 UI 계약만 검증하고 크레딧을 쓰는 클릭은 하지 않는다.")
async def gemflow_music_stems(target: str, account: str | None = None, execute: bool = False,
                              out_dir: str | None = None) -> str:
    return _run_music_op("stems", target, account=account, execute=execute, out_dir=out_dir)


@server.tool(description="Flow Music 뮤직비디오 명령 표면. 현재는 UI 계약만 검증하고 크레딧을 쓰는 클릭은 하지 않는다.")
async def gemflow_music_video(target: str, instruction: str, account: str | None = None, execute: bool = False,
                              out_dir: str | None = None) -> str:
    return _run_music_op("music_video", target, instruction=instruction, account=account, execute=execute, out_dir=out_dir)


@server.tool(description="이미지 생성 (count 1~8. gemini.google.com 에이전트 우선 → 필요 시 flow.google.com 보조(여러 장은 Gemini 전용) → 소진 시 승인 후 Nano Banana API). refs는 로컬 파일 경로(복사·붙여넣기로 첨부). project 지정 시 해당 Flow 프로젝트로 격리. " + APPROVAL_RULE)
async def gemflow_image(prompt: str, refs: list[str] | None = None, aspect: str | None = None, count: int = 1,
                        pro: bool = False, model: str | None = None,
                        thinking: Literal["low", "medium", "high"] | None = None,
                        project: str | None = None, via: Via = None,
                        account: str | None = None) -> str:
    return await _submit(GenRequest(kind="image", prompt=prompt, refs=tuple(refs or ()), aspect=aspect,
                                    count=count, pro=pro, model=model, thinking=thinking, project=project), via, account)


@server.tool(description="영상 생성 (flow.google.com 전용: Gemini 에이전트·API로 넘어가지 않음). project 지정 시 해당 Flow 프로젝트로 격리. " + APPROVAL_RULE)
async def gemflow_video(prompt: str, initial_frame: str | None = None, end_frame: str | None = None,
                        refs: list[str] | None = None, aspect: str | None = None, duration: int | None = None,
                        project: str | None = None, via: Via = None, account: str | None = None) -> str:
    if initial_frame and refs:
        return json.dumps({"status": "error", "detail": "initial_frame과 refs는 동시에 사용할 수 없음"}, ensure_ascii=False)
    if end_frame and refs:
        return json.dumps({"status": "error", "detail": "end_frame과 refs는 동시에 사용할 수 없음"}, ensure_ascii=False)
    if end_frame and not initial_frame:
        return json.dumps({"status": "error", "detail": "end_frame은 initial_frame과 함께 사용해야 함"}, ensure_ascii=False)
    if refs:
        req = GenRequest(kind="video", prompt=prompt, refs=tuple(refs), aspect=aspect, duration=duration,
                         ref_mode="r2v", project=project)
    elif initial_frame:
        frame_refs = (initial_frame, end_frame) if end_frame else (initial_frame,)
        req = GenRequest(kind="video", prompt=prompt, refs=frame_refs, aspect=aspect, duration=duration,
                         ref_mode="initial_frame", project=project)
    else:
        req = GenRequest(kind="video", prompt=prompt, refs=(), aspect=aspect, duration=duration, project=project)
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


@server.tool(description="최근 N일 사용량: 경로별 생성 수, API 비용.")
async def gemflow_usage(days: int = 7) -> str:
    return json.dumps(_service().usage(max(1, min(days, 365))), ensure_ascii=False)


@server.tool(description="이번 달 AI Studio API 지출.")
async def gemflow_spend() -> str:
    return json.dumps(_service().spend(), ensure_ascii=False)


def _stitch_client():
    from gemflow.stitch import StitchClient

    return StitchClient.from_env()


@server.tool(description="Google Stitch 공식 MCP/API로 프로젝트 목록을 조회한다. STITCH_API_KEY 또는 STITCH_ACCESS_TOKEN이 필요하다.")
async def gemflow_stitch_list_projects() -> str:
    try:
        result = await asyncio.to_thread(_stitch_client().list_projects)
    except Exception as e:  # noqa: BLE001 - return tool-level error JSON
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


@server.tool(description="Google Stitch 프로젝트를 생성한다. 화면 생성은 하지 않는다.")
async def gemflow_stitch_create_project(title: str) -> str:
    try:
        result = await asyncio.to_thread(_stitch_client().create_project, title)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


@server.tool(description="Google Stitch 화면을 생성하고 HTML/screenshot/provenance를 out_dir에 저장한다. 생성에 몇 분 걸릴 수 있으며 자동 재시도하지 않는다.")
async def gemflow_stitch_generate(project_id: str, prompt: str, out_dir: str, device_type: str = "DESKTOP",
                                  model_id: str | None = None, design_system: str | None = None) -> str:
    from pathlib import Path

    from gemflow.stitch import artifact_summary, save_screen_artifacts

    try:
        payload = await asyncio.to_thread(_stitch_client().generate_screen, project_id, prompt, device_type,
                                          model_id, design_system)
        files = await asyncio.to_thread(save_screen_artifacts, payload, Path(out_dir))
        result = artifact_summary(payload, files)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


@server.tool(description="기존 Google Stitch screen을 조회해 HTML/screenshot/provenance를 out_dir에 저장한다.")
async def gemflow_stitch_get_screen(screen_name: str, out_dir: str) -> str:
    from pathlib import Path

    from gemflow.stitch import artifact_summary, save_screen_artifacts

    try:
        payload = await asyncio.to_thread(_stitch_client().get_screen, screen_name)
        files = await asyncio.to_thread(save_screen_artifacts, payload, Path(out_dir))
        result = artifact_summary(payload, files)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


def _pomelli_runner():
    from gemflow.pomelli import playwright_campaign_runner

    return playwright_campaign_runner


@server.tool(description="Pomelli campaign brief를 만든다. 공식 API가 없어 브라우저 계약을 사용하며 execute=true일 때만 실제 계정에서 생성을 시작한다. 공유/게시는 하지 않는다.")
async def gemflow_pomelli_campaign(brief: str, out_dir: str, aspect: str | None = None,
                                   account: str | None = None, execute: bool = False) -> str:
    from pathlib import Path

    from gemflow.pomelli import PomelliCampaignRequest, run_campaign

    try:
        req = PomelliCampaignRequest(brief, aspect=aspect, account=account, execute=execute)
        result = await asyncio.to_thread(run_campaign, req, Path(out_dir), _pomelli_runner() if execute else None)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)


@server.tool(description="생성 품질 회귀 eval suite를 검증한다. 생성·과금 없음.")
async def gemflow_eval_validate(suite: dict) -> str:
    from gemflow import evaluate as ev

    try:
        s = ev.EvalSuite.from_dict(suite)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps({"valid": True, "name": s.name, "cases": len(s.cases), "variants": len(s.variants)}, ensure_ascii=False)


@server.tool(description="생성 품질 회귀 eval의 case×variant 계획만 만든다. 생성·과금 없음.")
async def gemflow_eval_plan(suite: dict) -> str:
    from gemflow import evaluate as ev

    try:
        s = ev.EvalSuite.from_dict(suite)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    rows = ev.plan_matrix(s)
    return json.dumps({"state": "plan", "total": len(rows), "rows": rows}, ensure_ascii=False)


@server.tool(description="생성 품질 회귀 eval을 실행한다. 기본은 dry-run. execute=true일 때만 실제 생성하며 "
             "needs_approval은 자동 승인하지 않고 held로 기록한다. artifacts를 주면 기존 파일만 재채점한다.")
async def gemflow_eval_run(suite: dict, out_dir: str, execute: bool = False, artifacts: str | None = None,
                           account: str | None = None, judge: bool = False, judge_model: str | None = None) -> str:
    from pathlib import Path

    from gemflow import evaluate as ev

    try:
        s = ev.EvalSuite.from_dict(suite)
        if execute and artifacts:
            raise ValueError("execute와 artifacts는 동시에 사용할 수 없음")
        submitter = ev.service_submitter(_service_obj(), account) if execute else None
        judge_obj = ev.configured_judge(s, enabled=judge, model=judge_model)
        report = await asyncio.to_thread(ev.run_suite, s, Path(out_dir), submitter, execute,
                                         Path(artifacts) if artifacts else None, judge_obj)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(report, ensure_ascii=False)


@server.tool(description="마케팅 캠페인 asset spec 초안을 만든다. 생성·과금 없음. 반드시 사람이나 에이전트가 copy/prompt를 검토한 뒤 build에 사용하라.")
async def gemflow_campaign_plan(brief: str, channels: list[str] | None = None) -> str:
    from gemflow import campaign as cp

    try:
        spec = cp.plan_campaign(brief, channels)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps({"spec": spec.to_dict(), "assets": len(spec.assets)}, ensure_ascii=False)


@server.tool(description="마케팅 캠페인 asset을 순서대로 생성한다. dry_run=true면 생성하지 않는다. "
             "실제 실행은 기존 음악·이미지·영상 라우팅과 승인 게이트를 그대로 따르며 needs_approval은 자동 승인하지 않는다.")
async def gemflow_campaign_build(spec: dict, out_dir: str, account: str | None = None, dry_run: bool = False) -> str:
    from pathlib import Path

    from gemflow import campaign as cp

    try:
        s = cp.CampaignSpec.from_dict(spec)
        gen = None if dry_run else cp.service_generator(_service_obj(), account)
        report = await asyncio.to_thread(cp.build_campaign, s, Path(out_dir), gen, dry_run)
    except cp.CampaignHeld as e:
        return json.dumps({"status": "held", "detail": str(e)}, ensure_ascii=False)
    except (ValueError, cp.CampaignError) as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(report, ensure_ascii=False)


@server.tool(description="정적 랜딩페이지 site spec 초안을 만든다. 생성·과금 없음.")
async def gemflow_site_plan(brief: str, sections: int = 4) -> str:
    from gemflow import site as st

    try:
        spec = st.plan_site(brief, sections=sections)
    except ValueError as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps({"spec": spec.to_dict(), "sections": len(spec.sections)}, ensure_ascii=False)


@server.tool(description="정적 랜딩페이지를 만든다. dry_run=true면 생성하지 않는다. "
             "실제 실행은 기존 이미지 라우팅과 승인 게이트를 따르며 needs_approval은 자동 승인하지 않는다.")
async def gemflow_site_build(spec: dict, out_dir: str, account: str | None = None, dry_run: bool = False) -> str:
    from pathlib import Path

    from gemflow import site as st

    try:
        s = st.SiteSpec.from_dict(spec)
        gen = None if dry_run else st.service_generator(_service_obj(), account)
        report = await asyncio.to_thread(st.build_site, s, Path(out_dir), gen, dry_run)
    except st.SiteHeld as e:
        return json.dumps({"status": "held", "detail": str(e)}, ensure_ascii=False)
    except (ValueError, st.SiteError) as e:
        return json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False)
    return json.dumps(report, ensure_ascii=False)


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


@server.tool(description="패럴랙스 사이트 빌드를 백그라운드로 시작(Gemini 웹 투명 레이어). "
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


def _security(port: int):
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = [f"{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                     allowed_origins=[f"http://{h}" for h in hosts])


def http_app(port: int):
    """One ASGI app: gemflow on /mcp, shared by every agent session (jobs and parallax threads live in this process)."""
    return server.streamable_http_app(streamable_http_path="/mcp", transport_security=_security(port),
                                      session_idle_timeout=3600)


def run(transport: str = "stdio", host: str = "127.0.0.1", port: int = 18792) -> None:
    if transport == "stdio":
        server.run("stdio")
        return
    import uvicorn

    uvicorn.run(http_app(port), host=host, port=port, log_level="warning")
