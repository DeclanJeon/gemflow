"""MCP server exposing gemflow to agents (stdio per session, or one shared streamable-HTTP server).

In HTTP mode the same process also owns ONE upstream `gflow mcp run` (stdio-only) and re-exports its `gflow_*` tools on
`/gflow/mcp`, so agents keep a server named "gflow" with the same tools while only one gflow process exists.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Literal

import anyio
from mcp.server.mcpserver import MCPServer

from gemflow.domain import GenRequest
from gemflow.mcp_bridge import BridgeError, StdioBridge


class BridgedServer(MCPServer):
    """An MCPServer that also lists and forwards the tools of an upstream stdio MCP server (``bridge``)."""

    def __init__(self, *args, own_tools: bool = True, bridge: StdioBridge | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.own_tools = own_tools
        self.bridge = bridge

    def _is_own(self, name: str) -> bool:
        return self.own_tools and self._tool_manager.get_tool(name) is not None

    async def list_tools(self):
        tools = await super().list_tools() if self.own_tools else []
        if self.bridge is not None:
            own = {t.name for t in tools}
            try:
                upstream = await anyio.to_thread.run_sync(self.bridge.list_tools)
            except (BridgeError, Exception) as e:  # noqa: BLE001 - gemflow's own tools must stay usable
                import logging

                logging.getLogger("gemflow.mcp").warning("gflow 도구 목록을 가져오지 못함: %s", e)
                upstream = []
            tools += [t for t in upstream if t.name not in own]
        return tools

    def _tool_input_schema(self, name: str):
        if self._is_own(name):
            return super()._tool_input_schema(name)
        if self.bridge is not None and (schema := self.bridge.schema(name)) is not None:
            return schema
        return super()._tool_input_schema(name) if self.own_tools else None

    async def call_tool(self, name, arguments, context=None):
        if not self._is_own(name) and self.bridge is not None:
            if name not in await anyio.to_thread.run_sync(self.bridge.names):
                from mcp.server.mcpserver.exceptions import ToolError

                raise ToolError(f"Unknown tool: {name}")
            return await anyio.to_thread.run_sync(lambda: self.bridge.call_tool(name, arguments))
        return await super().call_tool(name, arguments, context)


def gflow_only_server(bridge: StdioBridge) -> BridgedServer:
    return BridgedServer(name="gflow", own_tools=False, bridge=bridge,
                         instructions="Google Flow(gflow) 도구. 시스템 공용 gemflow 서버가 gflow 프로세스 하나를 모든 세션에 공유한다.")


def gflow_bridge() -> StdioBridge:
    from gemflow import gflow_bin
    from gemflow.config import Settings

    exe = gflow_bin.resolve(Settings.load())
    return StdioBridge(exe, ["mcp", "run"], env={"GFLOW_CLI_UPDATE_CHECK": "0"},
                       watch=lambda: _gflow_watch_path(exe))  # re-resolved: the dist-info name changes per version


def _gflow_watch_path(exe: str) -> str | None:
    """The installed gflow-cli dist-info RECORD next to that gflow's interpreter: rewritten on every (re)install."""
    import glob
    import shutil
    from pathlib import Path

    path = Path(shutil.which(exe) or exe).resolve()
    hits = sorted(glob.glob(str(path.parent.parent / "lib" / "python3*" / "site-packages" / "gflow_cli-*.dist-info" / "RECORD")))
    return hits[-1] if hits else None

APPROVAL_RULE = (
    "status가 needs_approval이면 구독 한도가 소진되어 유료 AI Studio API가 필요하다는 뜻이다. "
    "approval의 모델·예상 비용·사유를 사용자에게 그대로 보여 주고, 사용자가 명시적으로 동의한 경우에만 "
    "gemflow_approve를 호출하라. 사용자에게 묻지 않고 승인하지 마라."
)

server = BridgedServer(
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


def _flow_ops():
    from gemflow.config import Settings
    from gemflow.flow_ops import FlowOps

    return FlowOps(Settings.load())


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


@server.tool(description="이미지 생성 (Gemini 웹 gemini.google.com 우선 → 실패/미지원 시 Flow의 Nano Banana 3 → 소진 시 승인 후 Nano Banana API). refs는 로컬 파일 또는 Flow 미디어 "
             "UUID(최대 14장), thinking은 low/medium/high, project는 같은 Flow 프로젝트에서 이어 만들 때, "
             "characters는 저장된 Flow 캐릭터 ID, transparent=true면 투명 배경 RGBA PNG(알파 검사). model/pro/thinking/project/characters/transparent/UUID refs는 Flow로 바로 라우팅된다. 프롬프트에 @이름으로 저장 캐릭터를 부를 수 있다. " + APPROVAL_RULE)
async def gemflow_image(prompt: str, refs: list[str] | None = None, aspect: str | None = None, count: int = 1,
                        pro: bool = False, model: str | None = None, thinking: Literal["low", "medium", "high"] | None = None,
                        project: str | None = None, characters: list[str] | None = None,
                        transparent: bool = False, via: Via = None, account: str | None = None) -> str:
    return await _submit(GenRequest(kind="image", prompt=prompt, refs=tuple(refs or ()), aspect=aspect,
                                    count=count, pro=pro, model=model, thinking=thinking, project=project,
                                    characters=tuple(characters or ()), transparent=transparent), via, account)


@server.tool(description="이미지 레이어 분리(Flow 도구 'Image Extract', Nano Banana 3). image는 로컬 이미지 경로 또는 Flow 미디어 "
             "UUID. 결과: 배경판(00_background.png, 불투명) + 투명 레이어 PNG(뒤→앞, 같은 캔버스 크기), preview.png, layers.json. "
             "layers(2~8)로 개수를, prompt로 나눌 요소를 지정할 수 있다. 1~2분 걸린다.")
async def gemflow_image_extract(image: str, layers: int | None = None, prompt: str | None = None,
                                account: str | None = None) -> str:
    try:
        res = await asyncio.to_thread(_service().extract, image, prompt, layers, account)
    except ValueError as e:
        res = {"status": "error", "detail": str(e)}
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow가 만든 이미지를 2K/4K로 업스케일. media_id는 gemflow_image 결과 파일 옆 .json의 meta.media_ids. "
             "4k는 Flow Ultra 요금제만.")
async def gemflow_image_upscale(media_id: str, scale: Literal["2k", "4k"] = "2k", account: str | None = None,
                                project: str | None = None) -> str:
    res = await asyncio.to_thread(_service().upscale, media_id, scale, account, project)
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="영상 생성 (flow.google.com/Flow를 gflow 로직으로 우선 사용 → 소진 시 승인 후 Omni API). " + APPROVAL_RULE)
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


@server.tool(description="Flow 레이어드 SVG 생성 (벡터 텍스트/그룹 + RGBA PNG 레이어, Veo 크레딧 0).")
async def gemflow_image_svg(
    prompt: str,
    image: str | None = None,
    refs: list[str] | None = None,
    aspect: Literal["1:1", "9:16", "16:9", "3:4", "4:3"] | None = None,
    embed: bool = False,
    project: str | None = None,
    out_dir: str | None = None,
    account: str | None = None,
) -> str:
    res = await anyio.to_thread.run_sync(
        lambda: _flow_ops().image_svg(
            prompt, image=image, refs=refs or (), aspect=aspect, embed=embed,
            project=project, account=account, out_dir=out_dir,
        )
    )
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow 이미지 레이어 분리 (gflow image layers, Nano Banana 3, Veo 크레딧 0).")
async def gemflow_image_layers(
    source: str,
    prompt: str | None = None,
    project: str | None = None,
    out_dir: str | None = None,
    account: str | None = None,
) -> str:
    res = await anyio.to_thread.run_sync(
        lambda: _flow_ops().image_layers(source, prompt=prompt, project=project, account=account, out_dir=out_dir)
    )
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="로컬 이미지를 Flow 프로젝트에 업로드하고 media_id를 반환한다.")
async def gemflow_image_upload(path: str, project: str | None = None, account: str | None = None) -> str:
    res = await anyio.to_thread.run_sync(lambda: _flow_ops().image_upload(path, project=project, account=account))
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow 영상 편집 (V2V: 로컬 mp4 또는 Flow 클립 UUID + 프롬프트 + 참조 이미지 최대 5장).")
async def gemflow_video_edit(
    source: str,
    prompt: str,
    refs: list[str] | None = None,
    model: Literal["omni-1.2", "omni-1.2-flash", "omni-flash"] = "omni-1.2",
    aspect: Literal["9:16", "16:9"] | None = None,
    resolution: Literal["360p", "720p"] | None = None,
    count: int = 1,
    max_credits: int | None = None,
    project: str | None = None,
    out_dir: str | None = None,
    out_file: str | None = None,
    account: str | None = None,
) -> str:
    res = await anyio.to_thread.run_sync(
        lambda: _flow_ops().video_edit(
            source, prompt, refs=refs or (), model=model, aspect=aspect, resolution=resolution, count=count,
            max_credits=max_credits, project=project, account=account, out_dir=out_dir, out_file=out_file,
        )
    )
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow 클립 이어서 연장 (로컬 mp4 또는 Flow 미디어 UUID, duration 3~10초).")
async def gemflow_video_extend(
    source: str,
    prompt: str,
    duration: int | None = None,
    aspect: Literal["9:16", "16:9"] | None = None,
    refs: list[str] | None = None,
    max_credits: int | None = None,
    project: str | None = None,
    out_file: str | None = None,
    account: str | None = None,
) -> str:
    res = await anyio.to_thread.run_sync(
        lambda: _flow_ops().video_extend(
            source, prompt, duration=duration, aspect=aspect, refs=refs or (), max_credits=max_credits,
            project=project, out_file=out_file, account=account,
        )
    )
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow 영상 업스케일 (4k/1080p/720p) 또는 270p GIF 내보내기.")
async def gemflow_video_upscale(
    media_id: str,
    scale: Literal["4k", "1080p", "720p", "270p"] | None = None,
    project: str | None = None,
    out_dir: str | None = None,
    account: str | None = None,
) -> str:
    res = await anyio.to_thread.run_sync(
        lambda: _flow_ops().video_upscale(media_id, scale=scale, project=project, account=account, out_dir=out_dir)
    )
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow 캐릭터(@Character) 관리: action=create|list|show|rm|voices.")
async def gemflow_character(
    action: Literal["create", "list", "show", "rm", "voices"],
    project: str | None = None,
    name: str | None = None,
    char_id: str | None = None,
    face_prompt: str | None = None,
    image: str | None = None,
    body_image: str | None = None,
    body_prompt: str | None = None,
    voice: str | None = None,
    personality: str | None = None,
    model: Literal["nano2", "nanopro"] = "nano2",
    format_prompt: bool = False,
    account: str | None = None,
) -> str:
    ops = _flow_ops()
    if action == "voices":
        res = await anyio.to_thread.run_sync(ops.character_voices)
    elif not project:
        res = {"status": "failed", "detail": "project가 필요합니다."}
    elif action == "list":
        res = await anyio.to_thread.run_sync(lambda: ops.character_list(project, account=account))
    elif action == "show":
        res = await anyio.to_thread.run_sync(lambda: ops.character_show(project, char_id=char_id, name=name, account=account))
    elif action == "rm":
        res = await anyio.to_thread.run_sync(lambda: ops.character_rm(project, char_id=char_id, name=name, account=account))
    elif action == "create":
        if not name:
            res = {"status": "failed", "detail": "name이 필요합니다."}
        else:
            res = await anyio.to_thread.run_sync(
                lambda: ops.character_create(
                    project, name, face_prompt=face_prompt, image=image, body_image=body_image,
                    body_prompt=body_prompt, voice=voice, personality=personality, model=model,
                    format_prompt=format_prompt, account=account,
                )
            )
    else:
        res = {"status": "failed", "detail": f"알 수 없는 action: {action}"}
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="텍스트를 로컬 음성 파일로 합성 (edge 또는 gemini TTS, Flow 크레딧 0).")
async def gemflow_voice_tts(
    text: str,
    out_file: str,
    provider: Literal["edge", "gemini"] = "edge",
    voice: str | None = None,
    rate: str = "+0%",
    pitch: str = "+0Hz",
) -> str:
    res = await anyio.to_thread.run_sync(
        lambda: _flow_ops().voice_tts(text, out_file, provider=provider, voice=voice, rate=rate, pitch=pitch)
    )
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow Scene 클립 조합 및 서버 측 무과금 렌더링: action=create|show.")
async def gemflow_scene(
    action: Literal["create", "show"],
    project: str,
    clip_refs: list[str] | None = None,
    scene_id: str | None = None,
    out_file: str | None = None,
    force: bool = False,
    account: str | None = None,
) -> str:
    ops = _flow_ops()
    if action == "create":
        res = await anyio.to_thread.run_sync(
            lambda: ops.scene_create(project, clip_refs or (), out_file=out_file, force=force, account=account)
        )
    elif action == "show":
        if not scene_id:
            res = {"status": "failed", "detail": "scene_id가 필요합니다."}
        else:
            res = await anyio.to_thread.run_sync(lambda: ops.scene_show(project, scene_id, account=account))
    else:
        res = {"status": "failed", "detail": f"알 수 없는 action: {action}"}
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Flow 프로젝트 Agent-Mode 지침 카드 관리 (크레딧 0): action=list|add|enable|disable|rm|toggle_mode.")
async def gemflow_instructions(
    action: Literal["list", "add", "enable", "disable", "rm", "toggle_mode"],
    project: str,
    title: str | None = None,
    text: str | None = None,
    refs: list[str] | None = None,
    card_id: str | None = None,
    disabled: bool = False,
    on: bool | None = None,
    account: str | None = None,
) -> str:
    ops = _flow_ops()
    if action == "list":
        res = await anyio.to_thread.run_sync(lambda: ops.instructions_list(project, account=account))
    elif action == "add":
        if not title or not text:
            res = {"status": "failed", "detail": "title과 text가 필요합니다."}
        else:
            res = await anyio.to_thread.run_sync(
                lambda: ops.instructions_add(project, title, text, refs=refs or (), disabled=disabled, account=account)
            )
    elif action == "enable":
        res = await anyio.to_thread.run_sync(
            lambda: ops.instructions_enable(project, title=title, card_id=card_id, account=account)
        )
    elif action == "disable":
        res = await anyio.to_thread.run_sync(
            lambda: ops.instructions_disable(project, title=title, card_id=card_id, account=account)
        )
    elif action == "rm":
        res = await anyio.to_thread.run_sync(
            lambda: ops.instructions_rm(project, title=title, card_id=card_id, account=account)
        )
    elif action == "toggle_mode":
        if on is None:
            res = {"status": "failed", "detail": "on (true/false)이 필요합니다."}
        else:
            res = await anyio.to_thread.run_sync(lambda: ops.instructions_toggle_mode(project, on=on, account=account))
    else:
        res = {"status": "failed", "detail": f"알 수 없는 action: {action}"}
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="Google Flow Veo 크레딧 잔액 조회 (크레딧 소모 없음).")
async def gemflow_credits(account: str | None = None, refresh: bool = False) -> str:
    res = await anyio.to_thread.run_sync(lambda: _flow_ops().credits(account=account, refresh=refresh))
    return json.dumps(res, ensure_ascii=False)


@server.tool(description="flow.google.com Flow Tools(애플릿) 목록·실행 (flow-sdk 직접 구동): "
                     "action=list | action=run(tool, project, op, prompt, args, source, refs, uploads, out_dir, account). "
                     "action=run은 실제 크레딧을 소모할 수 있다.")
async def gemflow_flow_tool(
    action: Literal["list", "run"],
    tool: str | None = None,
    project: str | None = None,
    op: str = "image",
    prompt: str | None = None,
    args: dict | None = None,
    uploads: list[str] | None = None,
    source: str | None = None,
    refs: list[str] | None = None,
    out_dir: str | None = None,
    account: str | None = None,
) -> str:
    from gemflow.config import Settings
    from gemflow.flow_tools import (
        FLOW_TOOLS,
        FlowToolError,
        FlowToolSession,
        resolve_op,
        resolve_tool,
        run_generate,
    )
    from gemflow.gate import GateBusy, job_gate
    from gemflow.providers.flow import flow_pace
    from gemflow.service import NO_ACCOUNTS_HINT

    if action == "list":
        rows = [{"slug": t.slug, "tool_id": t.tool_id, "name": t.name, "description": t.description}
                for t in FLOW_TOOLS.values()]
        return json.dumps({"status": "succeeded", "tools": rows}, ensure_ascii=False)
    if not tool or not project:
        return json.dumps({"status": "failed", "detail": "action=run에는 tool과 project가 필요합니다."}, ensure_ascii=False)

    settings = Settings.load()
    acct = account or (settings.accounts[0] if settings.accounts else None)
    if acct is None:
        return json.dumps({"status": "failed", "detail": NO_ACCOUNTS_HINT}, ensure_ascii=False)

    def _run():
        try:
            ft = resolve_tool(tool)
            resolve_op(op)
            folder = Path(out_dir).expanduser() if out_dir else (settings.output_dir / "flow-tools")
            with job_gate(settings.gate_wait_s):
                flow_pace(acct, *settings.flow_submit_gap_s)
                with FlowToolSession(settings, acct, project, ft) as applet:
                    res = run_generate(
                        applet, ft, op, prompt=prompt, args=args, uploads=uploads or (),
                        source=source, refs=refs or (), out_dir=folder,
                    )
            res["route"] = f"flow:{acct}"
            return res
        except (FlowToolError, GateBusy, ValueError) as e:
            return {"status": "failed", "detail": str(e)}

    res = await anyio.to_thread.run_sync(_run)
    return json.dumps(res, ensure_ascii=False)


def _security(port: int):
    from mcp.server.transport_security import TransportSecuritySettings

    hosts = [f"{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                     allowed_origins=[f"http://{h}" for h in hosts])


def http_app(port: int, with_gflow: bool = True):
    """One ASGI app: gemflow on /mcp and the shared gflow tools on /gflow/mcp (one gflow process for every session)."""
    import contextlib

    from starlette.applications import Starlette

    security = _security(port)
    kw = dict(transport_security=security, session_idle_timeout=3600)
    bridge = gflow_bridge() if with_gflow else None
    if bridge is not None:
        only = gflow_only_server(bridge)
    main_app = server.streamable_http_app(streamable_http_path="/mcp", **kw)
    apps = [main_app]
    if with_gflow:
        apps.append(only.streamable_http_app(streamable_http_path="/gflow/mcp", **kw))

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with contextlib.AsyncExitStack() as stack:
            for a in apps:
                await stack.enter_async_context(a.router.lifespan_context(a))
            try:
                yield
            finally:
                if bridge is not None:
                    bridge.close()

    routes = [r for a in apps for r in a.routes]
    return Starlette(routes=routes, lifespan=lifespan)


def run(transport: str = "stdio", host: str = "127.0.0.1", port: int = 18792, with_gflow: bool = True) -> None:
    if transport == "stdio":
        server.run("stdio")
        return
    import uvicorn

    # One process for every agent session: jobs, parallax threads, the Flow pace state and one gflow MCP are shared.
    uvicorn.run(http_app(port, with_gflow), host=host, port=port, log_level="warning")
