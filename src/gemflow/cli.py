"""gemflow CLI."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import click

from gemflow.domain import GenRequest
from gemflow.router import JobResult


def _service():
    from gemflow.service import Service

    return Service.default()


def _studio():
    from gemflow.config import Settings
    from gemflow.notebook import Studio

    return Studio(Settings.load())


def _tty_approver(info: dict) -> bool:
    click.echo(f"\n구독 한도 소진: {info['reason']}", err=True)
    click.echo(f"AI Studio {info['model']}로 생성 — 예상 {info['estimate_label']} ({info['estimate_note']})", err=True)
    return click.confirm("진행할까요?", default=False, err=True)


def _emit(res: JobResult, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        click.echo(f"[{res.status}] job {res.job_id[:8]}" + (f" via {res.route}" if res.route else ""))
        for f in res.files:
            click.echo(f"  {f}")
        if res.text:
            click.echo("\n" + res.text.strip()[:2000])
        if res.approval:
            a = res.approval
            click.echo(f"\n승인 필요: {a['model']} 예상 {a['estimate_label']} — {a['reason']}")
            click.echo(f"진행하려면: gemflow approve {a['approval_id']}  (만료 {a['expires_at']})")
        if res.detail:
            click.echo(f"  {res.detail}", err=True)
    sys.exit(res.exit_code)


def _run(req: GenRequest, via, account, as_json) -> None:
    try:
        req.validate()
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    svc = _service()
    approver = _tty_approver if (sys.stdin.isatty() and not as_json) else None
    try:
        res = svc.submit(req, via=via, account=account, approver=approver)
    except ValueError as e:  # includes NoAccountsError
        raise click.UsageError(str(e)) from None
    _emit(res, as_json)


_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def _check_refs(refs) -> None:
    """A ref is an existing local file."""
    for r in refs:
        if not Path(r).is_file():
            raise click.UsageError(f"참조 파일을 찾을 수 없음: {r}")


_common = [
    click.option("--via", type=click.Choice(["flow", "flow_music", "gemini_web", "api"]), default=None,
                 help="경로 고정: flow(flow.google.com, 영상 기본·이미지 보조) | gemini_web(에이전트, 이미지 기본) | flow_music(음악) | api (api여도 승인은 받음)"),
    click.option("--account", default=None, help="이 계정만 사용 (gemflow accounts list 참고)"),
    click.option("--json", "as_json", is_flag=True, help="JSON 출력, 승인 질문 없음"),
]


def common(f):
    for opt in reversed(_common):
        f = opt(f)
    return f


@click.group()
@click.version_option(package_name="gemflow")
def main() -> None:
    """이미지는 gemini.google.com 에이전트를 우선 사용하고(소진 시 승인 후 API), 영상은 flow.google.com만 사용."""


@main.command()
@click.argument("prompt")
@click.option("--clip", is_flag=True, help="짧은 곡/클립 길이로 요청 (정확한 길이 보장 아님)")
@click.option("--image", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--model", default=None, help="모델 직접 지정 (Flow Music은 미지원, Gemini/API 계약용)")
@common
def music(prompt, clip, refs, model, via, account, as_json):
    """음악 생성."""
    if via == "flow":
        raise click.UsageError("Google Flow는 음악을 만들지 않음 — 음악은 gemini_web 또는 flow_music 사용")
    if via == "api":
        raise click.UsageError("음악 API fallback은 없음 — gemini_web 또는 flow_music을 사용")
    _run(GenRequest(kind="music", prompt=prompt, clip=clip, refs=tuple(refs), model=model),
         via, account, as_json)


def _emit_music_op(out, as_json: bool) -> None:
    from gemflow.music_ops import outcome_dict

    d = outcome_dict(out)
    if as_json:
        click.echo(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        click.echo(f"[{d['status']}] {d.get('detail') or '완료'}")
        for f in d.get("files") or []:
            click.echo(f"  {f}")
    sys.exit(0 if d["status"] == "succeeded" else 1)


def _music_op(operation: str, target: str, instruction: str = "", style=None, part=None, account=None, as_json=False,
              execute: bool = False, out_dir=None):
    from gemflow.config import Settings
    from gemflow.music_ops import MusicOpRequest
    from gemflow.providers.flow_music.driver import FlowMusicProvider

    try:
        req = MusicOpRequest.from_values(operation, target, instruction=instruction, style=style, part=part, execute=execute)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    out = FlowMusicProvider(Settings.load()).operation(req, account, Path(out_dir) if out_dir else None)
    _emit_music_op(out, as_json)


@main.command("music-edit")
@click.argument("target")
@click.argument("instruction")
@click.option("--account", default=None)
@click.option("--execute", is_flag=True, help="실제 Flow Music 작업을 시작 (지원 operation만)")
@click.option("--out", "out_dir", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def music_edit(target, instruction, account, execute, out_dir, as_json):
    """Flow Music 곡 편집 명령 표면 (recon 전까지 fail-closed)."""
    _music_op("edit", target, instruction=instruction, account=account, execute=execute, out_dir=out_dir, as_json=as_json)


@main.command("music-cover")
@click.argument("target")
@click.option("--style", required=True)
@click.option("--account", default=None)
@click.option("--execute", is_flag=True, help="실제 Flow Music 작업을 시작 (지원 operation만)")
@click.option("--out", "out_dir", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def music_cover(target, style, account, execute, out_dir, as_json):
    """Flow Music 커버 명령 표면 (recon 전까지 fail-closed)."""
    _music_op("cover", target, style=style, account=account, execute=execute, out_dir=out_dir, as_json=as_json)


@main.command("music-extend")
@click.argument("target")
@click.option("--part", default="outro", show_default=True)
@click.option("--account", default=None)
@click.option("--execute", is_flag=True, help="실제 Flow Music 작업을 시작 (지원 operation만)")
@click.option("--out", "out_dir", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def music_extend(target, part, account, execute, out_dir, as_json):
    """Flow Music 연장 명령 표면 (recon 전까지 fail-closed)."""
    _music_op("extend", target, part=part, account=account, execute=execute, out_dir=out_dir, as_json=as_json)


@main.command("music-stems")
@click.argument("target")
@click.option("--account", default=None)
@click.option("--execute", is_flag=True, help="실제 stem split을 시작 (서버 처리/크레딧 가능)")
@click.option("--out", "out_dir", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def music_stems(target, account, execute, out_dir, as_json):
    """Flow Music 스템 분리. --execute일 때만 Split stems를 누른다."""
    _music_op("stems", target, account=account, execute=execute, out_dir=out_dir, as_json=as_json)


@main.command("music-video")
@click.argument("target")
@click.argument("instruction")
@click.option("--account", default=None)
@click.option("--execute", is_flag=True, help="실제 Flow Music 작업을 시작 (지원 operation만)")
@click.option("--out", "out_dir", type=click.Path(file_okay=False), default=None)
@click.option("--json", "as_json", is_flag=True)
def music_video(target, instruction, account, execute, out_dir, as_json):
    """Flow Music template music video 생성. --execute일 때만 template 클릭."""
    _music_op("music_video", target, instruction=instruction, account=account, execute=execute, out_dir=out_dir, as_json=as_json)


@main.command()
@click.argument("prompt")
@click.option("--ref", "refs", multiple=True, help="참조 이미지 로컬 파일 경로 (반복 가능)")
@click.option("--aspect", default=None)
@click.option("-n", "--count", default=1, type=click.IntRange(1, 8), help="장수 (5~8은 Gemini 에이전트 전용)")
@click.option("--pro", is_flag=True, help="Nano Banana Pro (Flow/API 경로)")
@click.option("--model", default=None, help="모델 지정: Flow nano3|nano-pro|nano2|nano2-lite (Gemini 웹은 미지원)")
@click.option("--thinking", type=click.Choice(["low", "medium", "high"]), default=None, help="Nano Banana 생각 수준 (Flow)")
@click.option("--project", default=None, help="Flow 프로젝트 키 또는 UUID (다른 프로젝트와 격리)")
@common
def image(prompt, refs, aspect, count, pro, model, thinking, project, via, account, as_json):
    """이미지 생성 (gemini.google.com 에이전트 → 필요 시 Flow 보조)."""
    _check_refs(refs)
    _run(GenRequest(kind="image", prompt=prompt, refs=tuple(refs), aspect=aspect, count=count, pro=pro,
                    model=model, thinking=thinking, project=project),
         via, account, as_json)


@main.command()
@click.argument("prompt")
@click.option("--initial-frame", "frame", type=click.Path(exists=True, dir_okay=False), default=None)
@click.option("--end-frame", "--last-frame", "end_frame", type=click.Path(exists=True, dir_okay=False), default=None,
              help="마지막 프레임 이미지 (--initial-frame 과 함께 Flow /animate 에 전달)")
@click.option("--ref", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False),
              help="참조 이미지 (r2v, 모델별 최대 3~7장; --initial-frame과 동시 사용 불가)")
@click.option("--aspect", type=click.Choice(["9:16", "16:9"]), default=None)
@click.option("--duration", type=click.IntRange(3, 15), default=None)
@click.option("--model", default=None, help="모델 지정: Flow omni|veo-lite (Gemini 웹은 미지원)")
@click.option("--project", default=None, help="Flow 프로젝트 키 또는 UUID (미지정 시 cwd의 .flow-project.json 또는 default)")
@common
def video(prompt, frame, end_frame, refs, aspect, duration, model, project, via, account, as_json):
    """영상 생성."""
    if frame and refs:
        raise click.UsageError("--initial-frame 과 --ref 는 동시에 사용할 수 없음")
    if end_frame and refs:
        raise click.UsageError("--end-frame 과 --ref 는 동시에 사용할 수 없음")
    if end_frame and not frame:
        raise click.UsageError("--end-frame 은 --initial-frame 과 함께 사용해야 함")
    if not project:
        from gemflow import flow_projects

        key, _ap, _ad = flow_projects.resolve_project(None)
        if key != flow_projects.DEFAULT_KEY:
            project = key
    if refs:
        req = GenRequest(kind="video", prompt=prompt, refs=tuple(refs), aspect=aspect, duration=duration,
                         model=model, ref_mode="r2v", project=project)
    elif frame:
        frame_refs = (frame, end_frame) if end_frame else (frame,)
        req = GenRequest(kind="video", prompt=prompt, refs=frame_refs, aspect=aspect, duration=duration,
                         model=model, ref_mode="initial_frame", project=project)
    else:
        req = GenRequest(kind="video", prompt=prompt, refs=(), aspect=aspect, duration=duration,
                         model=model, project=project)
    _run(req, via, account, as_json)


@main.command()
@click.option("--json", "as_json", is_flag=True)
def routes(as_json):
    """지금 설정으로 각 종류가 어떤 순서로 시도되는지 보여준다 (생성·과금 없음)."""
    from gemflow.domain import KINDS

    svc = _service()
    out: dict[str, list[dict]] = {}
    for kind in KINDS:
        rows = []
        for route in svc.router.plan(GenRequest(kind=kind, prompt="preview"), None, None):
            prov = svc.router.providers.get(route.provider)
            rows.append({"route": route.key, "billing": getattr(prov, "billing", "?"),
                         "unavailable": prov.unsupported_reason(GenRequest(kind=kind, prompt="preview"))
                         if prov else "공급자 없음"})
        out[kind] = rows
    if as_json:
        click.echo(json.dumps(out, ensure_ascii=False, indent=2))
        return
    for kind, rows in out.items():
        click.echo(f"{kind:<6} " + " → ".join(r["route"] for r in rows) or f"{kind:<6} (경로 없음)")
        for r in rows:
            tag = f"  [과금]" if r["billing"] == "metered" else ""
            if r["unavailable"]:
                tag += f"  (지금 불가: {r['unavailable']})"
            if tag:
                click.echo(f"         {r['route']}{tag}")


@main.command()
@click.argument("approval_id")
@click.option("--json", "as_json", is_flag=True)
def approve(approval_id, as_json):
    """승인 대기 중인 API 생성을 실행 (1회)."""
    _emit(_service().approve(approval_id, "cli-approve"), as_json)


@main.command()
@click.argument("job_id")
@click.option("--json", "as_json", is_flag=True)
def retry(job_id, as_json):
    """보류/실패 작업을 구독 경로부터 다시 시도."""
    approver = _tty_approver if (sys.stdin.isatty() and not as_json) else None
    _emit(_service().retry(job_id, approver), as_json)


@main.command()
@click.argument("job_id")
@click.option("--json", "as_json", is_flag=True)
def show(job_id, as_json):
    """작업 상세."""
    res = _service().job(job_id)
    if as_json:
        click.echo(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        _emit(res, False)


@main.command()
@click.option("-n", "--limit", default=20)
def jobs(limit):
    """최근 작업 목록."""
    for j in _service().jobs(limit):
        click.echo(f"{j['id'][:8]}  {j['created_at'][:19]}  {j['kind']:<5}  {j['status']:<14} {j['route'] or '-'}")


@main.command()
@click.option("--json", "as_json", is_flag=True)
def quota(as_json):
    """한도 소진된 경로."""
    q = _service().quota()
    if as_json:
        click.echo(json.dumps(q, ensure_ascii=False, indent=2))
        return
    for r in q["exhausted_routes"]:
        click.echo(f"소진  {r['route']:<22} 회복 예상 {r['until'][:16]}  {r['detail'] or ''}")
    if not q["exhausted_routes"]:
        click.echo("모든 경로 사용 가능")


@main.command()
@click.option("--json", "as_json", is_flag=True)
def spend(as_json):
    """이번 달 API 지출."""
    s = _service().spend()
    if as_json:
        click.echo(json.dumps(s, ensure_ascii=False, indent=2))
        return
    click.echo(f"이번 달 합계: ${s['month_total_usd']:.2f}")
    for r in s["recent"]:
        click.echo(f"  {r['at'][:16]} {r['model']:<24} ${r['usd']:.3f} ({r['status']})")


@main.command()
@click.option("--days", default=7, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def usage(days, as_json):
    """최근 N일 사용량: 경로별 생성 수, API 비용."""
    u = _service().usage(days)
    if as_json:
        click.echo(json.dumps(u, ensure_ascii=False, indent=2))
        return
    click.echo(f"최근 {days}일")
    for r in u["by_route"]:
        kinds = ", ".join(f"{k} {n}" for k, n in r["kinds"].items())
        extra = f"  API ${r['usd']:.2f}" if r["usd"] else ""
        click.echo(f"  {r['route']:<22} {r['runs']:>3}건 ({kinds}){extra}")
    t = u["totals"]
    click.echo(f"합계 {t['runs']}건 성공, {t['failed']}건 실패/보류, API ${t['usd']:.2f}")


@main.group(name="eval")
def eval_group():
    """생성 품질 회귀 평가 (deterministic + opt-in LLM judge)."""


def _eval_suite(path: str):
    from gemflow import evaluate as ev

    try:
        return ev.load_suite(Path(path))
    except ValueError as e:
        raise click.UsageError(str(e)) from None


@eval_group.command("validate")
@click.argument("suite_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--json", "as_json", is_flag=True)
def eval_validate(suite_file, as_json):
    """suite.json의 스키마·요청 조합을 검사 (생성 없음)."""
    suite = _eval_suite(suite_file)
    out = {"valid": True, "name": suite.name, "cases": len(suite.cases), "variants": len(suite.variants)}
    click.echo(json.dumps(out, ensure_ascii=False, indent=2) if as_json else
               f"OK: {suite.name} — case {len(suite.cases)}개 × variant {len(suite.variants)}개")


@eval_group.command("plan")
@click.argument("suite_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--json", "as_json", is_flag=True)
def eval_plan(suite_file, as_json):
    """case × variant 실행 계획만 출력 (생성 없음)."""
    from gemflow import evaluate as ev

    suite = _eval_suite(suite_file)
    rows = ev.plan_matrix(suite)
    out = {"state": "plan", "total": len(rows), "rows": rows}
    if as_json:
        click.echo(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        click.echo(f"계획: {len(rows)}건")
        for row in rows:
            click.echo(f"  {row['case_id']} / {row['variant']} / {row['kind']}")


@eval_group.command("run")
@click.argument("suite_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_dir", type=click.Path(file_okay=False), required=True)
@click.option("--execute", is_flag=True, help="실제로 생성 실행 (명시하지 않으면 dry-run)")
@click.option("--artifacts", type=click.Path(file_okay=False, exists=True), default=None,
              help="새로 만들지 않고 artifacts/case/variant 아래 파일만 재채점")
@click.option("--account", default=None)
@click.option("--judge", "use_judge", is_flag=True, help="metered Gemini multimodal judge를 켬 (명시적 opt-in)")
@click.option("--judge-model", default=None, help="judge 모델 ID (기본: suite 또는 gemini-3.8-flash)")
@click.option("--json", "as_json", is_flag=True)
def eval_run(suite_file, out_dir, execute, artifacts, account, use_judge, judge_model, as_json):
    """eval 실행. 기본은 dry-run, --execute 또는 --artifacts를 명시해야 채점한다."""
    from gemflow import evaluate as ev

    if execute and artifacts:
        raise click.UsageError("--execute와 --artifacts는 동시에 사용할 수 없음")
    suite = _eval_suite(suite_file)
    submitter = ev.service_submitter(_service(), account) if execute else None
    judge = ev.configured_judge(suite, enabled=use_judge, model=judge_model)
    report = ev.run_suite(suite, Path(out_dir), submitter=submitter, execute=execute,
                          artifacts=Path(artifacts) if artifacts else None, judge=judge)
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        click.echo(f"[{report['state']}] {out_dir}/report.md — " +
                   ", ".join(f"{k}={v}" for k, v in sorted(report["summary"].items()) if v))


def _stitch_client():
    from gemflow.stitch import StitchClient

    return StitchClient.from_env()


def _stitch_or_error():
    from gemflow.stitch import StitchConfigError, StitchToolError

    try:
        return _stitch_client()
    except (StitchConfigError, StitchToolError, ValueError) as e:
        raise click.UsageError(str(e)) from None


@main.group()
def stitch():
    """Google Stitch 공식 MCP/API로 UI 화면 생성."""


@stitch.command("list-projects")
@click.option("--json", "as_json", is_flag=True)
def stitch_list_projects(as_json):
    """Stitch 프로젝트 목록을 조회."""
    from gemflow.stitch import StitchConfigError, StitchToolError

    try:
        result = _stitch_client().list_projects()
    except (StitchConfigError, StitchToolError, ValueError) as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        projects = result.get("projects") if isinstance(result, dict) else result
        for project in projects or []:
            click.echo(f"{project.get('name', '?')}\t{project.get('title', '')}")


@stitch.command("create-project")
@click.option("--title", required=True)
@click.option("--json", "as_json", is_flag=True)
def stitch_create_project(title, as_json):
    """Stitch 프로젝트 생성. UI 화면은 아직 생성하지 않는다."""
    from gemflow.stitch import StitchConfigError, StitchToolError

    try:
        result = _stitch_client().create_project(title)
    except (StitchConfigError, StitchToolError, ValueError) as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo(result.get("name") if isinstance(result, dict) else result)


@stitch.command("generate")
@click.option("--project-id", required=True)
@click.option("--prompt", required=True)
@click.option("--out", "out_dir", type=click.Path(file_okay=False), required=True)
@click.option("--device-type", default="DESKTOP", type=click.Choice(["MOBILE", "DESKTOP", "TABLET", "AGNOSTIC"]))
@click.option("--model-id", default=None)
@click.option("--design-system", default=None)
@click.option("--json", "as_json", is_flag=True)
def stitch_generate(project_id, prompt, out_dir, device_type, model_id, design_system, as_json):
    """Stitch 화면을 생성하고 HTML/screenshot/provenance를 저장. 생성 시간이 길 수 있고 자동 재시도하지 않는다."""
    from gemflow.stitch import StitchConfigError, StitchToolError, artifact_summary, save_screen_artifacts

    try:
        payload = _stitch_client().generate_screen(project_id, prompt, device_type=device_type,
                                                   model_id=model_id, design_system=design_system)
        files = save_screen_artifacts(payload, Path(out_dir))
        result = artifact_summary(payload, files)
    except (StitchConfigError, StitchToolError, ValueError, OSError) as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo(f"{result.get('screen_name') or 'screen'} — {out_dir}/screen.html")


@stitch.command("get-screen")
@click.option("--screen-name", required=True)
@click.option("--out", "out_dir", type=click.Path(file_okay=False), required=True)
@click.option("--json", "as_json", is_flag=True)
def stitch_get_screen(screen_name, out_dir, as_json):
    """기존 Stitch screen을 조회해 artifact를 저장."""
    from gemflow.stitch import StitchConfigError, StitchToolError, artifact_summary, save_screen_artifacts

    try:
        payload = _stitch_client().get_screen(screen_name)
        files = save_screen_artifacts(payload, Path(out_dir))
        result = artifact_summary(payload, files)
    except (StitchConfigError, StitchToolError, ValueError, OSError) as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo(f"{result.get('screen_name') or screen_name} — {out_dir}")


def _pomelli_runner():
    from gemflow.pomelli import playwright_campaign_runner

    return playwright_campaign_runner


@main.group()
def pomelli():
    """Pomelli 브라우저 campaign 표면 (공식 API 없음, 계약 기반)."""


@pomelli.command("campaign")
@click.argument("brief")
@click.option("--aspect", type=click.Choice(["1:1", "4:5", "9:16"]), default=None)
@click.option("--account", default=None)
@click.option("--out", "out_dir", type=click.Path(file_okay=False), required=True)
@click.option("--execute", is_flag=True, help="실제 Pomelli 계정에 campaign brief 생성을 시작")
@click.option("--json", "as_json", is_flag=True)
def pomelli_campaign(brief, aspect, account, out_dir, execute, as_json):
    """Pomelli campaign brief 생성. 기본은 dry-run이고 --execute만 브라우저를 실행한다."""
    from gemflow.pomelli import PomelliCampaignRequest, run_campaign

    try:
        req = PomelliCampaignRequest(brief, aspect=aspect, account=account, execute=execute)
        result = run_campaign(req, Path(out_dir), runner=_pomelli_runner() if execute else None)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["status"] == "dry-run":
        click.echo("dry-run: --execute를 붙여야 Pomelli에 campaign brief를 생성합니다")
    else:
        click.echo(f"{result['status']}: {Path(out_dir) / 'pomelli-report.json'}")
    if result["status"] not in {"dry-run", "succeeded"}:
        sys.exit(1)


@main.group()
def campaign():
    """마케팅 캠페인 에셋 묶음 생성 pipeline."""


@campaign.command("plan")
@click.argument("brief")
@click.option("--channel", "channels", multiple=True, help="채널 힌트 (반복 가능)")
@click.option("--out", type=click.Path(dir_okay=False), default=None, help="spec.json 저장 경로")
def campaign_plan(brief, channels, out):
    """브리프로 campaign spec 초안 생성 (생성 없음)."""
    from gemflow import campaign as cp

    try:
        spec = cp.plan_campaign(brief, list(channels) or None)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    text = json.dumps(spec.to_dict(), ensure_ascii=False, indent=2)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
        click.echo(f"{out} 저장 — asset {len(spec.assets)}개. 생성 전에 문구·프롬프트를 검토하세요.")
    else:
        click.echo(text)


@campaign.command("build")
@click.argument("spec_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_dir", type=click.Path(file_okay=False), required=True)
@click.option("--account", default=None)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def campaign_build(spec_file, out_dir, account, dry_run, as_json):
    """campaign spec 실행. --dry-run이면 생성하지 않는다."""
    from gemflow import campaign as cp

    try:
        spec = cp.CampaignSpec.from_dict(json.loads(Path(spec_file).read_text(encoding="utf-8")))
    except (ValueError, OSError, json.JSONDecodeError) as e:
        raise click.UsageError(f"스펙 오류: {e}") from None
    gen = None if dry_run else cp.service_generator(_service(), account)
    try:
        report = cp.build_campaign(spec, Path(out_dir), gen, dry_run=dry_run)
    except cp.CampaignHeld as e:
        click.echo(f"보류: {e}", err=True)
        raise SystemExit(20) from None
    except cp.CampaignError as e:
        click.echo(f"실패: {e}", err=True)
        raise SystemExit(1) from None
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif dry_run:
        click.echo(f"계획: asset {report['total']}개")
    else:
        click.echo(f"완료: {Path(out_dir) / 'index.html'} (생성 {report['generated']}회, 건너뜀 {report['skipped']}회)")


@main.group()
def site():
    """정적 랜딩페이지 생성 pipeline."""


@site.command("plan")
@click.argument("brief")
@click.option("--sections", default=4, type=click.IntRange(3, 6))
@click.option("--out", type=click.Path(dir_okay=False), default=None, help="spec.json 저장 경로")
def site_plan(brief, sections, out):
    """브리프로 site spec 초안 생성 (생성 없음)."""
    from gemflow import site as st

    try:
        spec = st.plan_site(brief, sections=sections)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    text = json.dumps(spec.to_dict(), ensure_ascii=False, indent=2)
    if out:
        Path(out).write_text(text + "\n", encoding="utf-8")
        click.echo(f"{out} 저장 — section {len(spec.sections)}개. 생성 전에 문구·프롬프트를 검토하세요.")
    else:
        click.echo(text)


@site.command("build")
@click.argument("spec_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_dir", type=click.Path(file_okay=False), required=True)
@click.option("--account", default=None)
@click.option("--dry-run", is_flag=True)
@click.option("--json", "as_json", is_flag=True)
def site_build(spec_file, out_dir, account, dry_run, as_json):
    """site spec 실행. --dry-run이면 생성하지 않는다."""
    from gemflow import site as st

    try:
        spec = st.SiteSpec.from_dict(json.loads(Path(spec_file).read_text(encoding="utf-8")))
    except (ValueError, OSError, json.JSONDecodeError) as e:
        raise click.UsageError(f"스펙 오류: {e}") from None
    gen = None if dry_run else st.service_generator(_service(), account)
    try:
        report = st.build_site(spec, Path(out_dir), gen, dry_run=dry_run)
    except st.SiteHeld as e:
        click.echo(f"보류: {e}", err=True)
        raise SystemExit(20) from None
    except st.SiteError as e:
        click.echo(f"실패: {e}", err=True)
        raise SystemExit(1) from None
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif dry_run:
        click.echo(f"계획: 이미지 {report['total']}회")
    else:
        click.echo(f"완료: {Path(out_dir) / 'index.html'} (생성 {report['generated']}회, 건너뜀 {report['skipped']}회)")


@main.group()
def auth():
    """Gemini 웹 로그인 관리."""


@main.group()
def accounts():
    """계정 등록 관리 (등록 순서 = 우선순위)."""


@accounts.command("list")
@click.option("--json", "as_json", is_flag=True)
def accounts_list(as_json):
    from gemflow.config import Settings

    s = Settings.load()
    rows = [{"name": a, "priority": i + 1} for i, a in enumerate(s.accounts)]
    if as_json:
        click.echo(json.dumps(rows, ensure_ascii=False, indent=2))
    elif not rows:
        click.echo("계정이 없습니다. `gemflow auth login --account NAME` 또는 `gemflow accounts add NAME`")
    else:
        for r in rows:
            click.echo(f"{r['priority']}. {r['name']}")


@accounts.command("add")
@click.argument("name")
def accounts_add(name):
    """계정을 등록만 한다 (로그인 세션은 auth import|login으로 따로 만든다)."""
    from gemflow.config import Settings

    try:
        added = Settings.load().add_account(name)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    click.echo(f"{'등록' if added else '이미 있음'}: {name}")


@accounts.command("remove")
@click.argument("name")
def accounts_remove(name):
    from gemflow.config import Settings

    click.echo(f"제거: {name}" if Settings.load().remove_account(name) else f"없는 계정: {name}")


@auth.command("login")
@click.option("--account", required=True)
@click.option("--surface", type=click.Choice(["gemini_web", "flow_music"]), default="gemini_web")
def auth_login(account, surface):
    """Chrome 창을 열어 직접 로그인."""
    from gemflow.providers.flow_music import auth as fmauth
    from gemflow.providers.gemini_web import auth as wauth

    from gemflow.config import Settings

    ok = (fmauth if surface == "flow_music" else wauth).login(account)
    if ok:
        Settings.load().add_account(account)
    click.echo("로그인 확인됨, 계정 등록" if ok else "로그인 감지 실패")
    sys.exit(0 if ok else 3)


@auth.command("status")
@click.option("--account", default=None)
@click.option("--surface", type=click.Choice(["gemini_web", "flow_music"]), default="gemini_web")
def auth_status(account, surface):
    """로그인 상태·이메일·플랜 (Chrome 창이 잠깐 열림)."""
    from gemflow.config import Settings
    from gemflow.providers.flow_music import auth as fmauth
    from gemflow.providers.gemini_web import auth as wauth

    names = [account] if account else Settings.load().accounts
    if not names:
        click.echo("계정이 없습니다. `gemflow auth login --account NAME`")
    for acct in names:
        click.echo(json.dumps((fmauth if surface == "flow_music" else wauth).status(acct), ensure_ascii=False))


@main.group()
def flowmusic():
    """Flow Music 로그인·UI 계약 점검."""


@flowmusic.command("recon")
@click.option("--account", required=True)
@click.option("--json", "as_json", is_flag=True)
def flowmusic_recon(account, as_json):
    """로그인된 Flow Music UI의 selector/build 계약을 학습 (생성·크레딧 사용 없음)."""
    from gemflow.providers.flow_music.recon import recon_account

    try:
        c = recon_account(account)
    except Exception as e:  # noqa: BLE001
        click.echo(json.dumps({"status": "error", "detail": str(e)}, ensure_ascii=False) if as_json else str(e), err=True)
        sys.exit(1)
    out = {"build_id": c.get("build_id"), "locale": c.get("locale"), "viewport": c.get("viewport"),
           "actions": sorted(c.get("actions", {})), "network_contract": sorted(c.get("network_contract", {}))}
    click.echo(json.dumps(out, ensure_ascii=False, indent=2) if as_json else
               f"Flow Music 계약 저장: build {c.get('build_id')}, actions {', '.join(out['actions'])}")


@flowmusic.command("doctor")
@click.option("--account", required=True)
@click.option("--json", "as_json", is_flag=True)
def flowmusic_doctor(account, as_json):
    """Flow Music 프로필·계약 캐시가 있는지 점검 (브라우저/생성 없음)."""
    from gemflow.providers.flow_music.browser import profile_dir
    from gemflow.providers.flow_music.contract import default_contract_path

    prof = (profile_dir(account) / "Default").exists()
    contract = default_contract_path().is_file()
    out = {"account": account, "profile": prof, "contract": contract,
           "profile_path": str(profile_dir(account)), "contract_path": str(default_contract_path())}
    click.echo(json.dumps(out, ensure_ascii=False, indent=2) if as_json else
               f"profile={'yes' if prof else 'no'} contract={'yes' if contract else 'no'}")
    sys.exit(0 if prof and contract else 1)


@main.command()
@click.option("--transport", type=click.Choice(["stdio", "http"]), default="stdio",
              help="stdio(세션마다 1개, 기본) | http(시스템에 1개만 띄우고 모든 에이전트가 URL로 접속)")
@click.option("--host", default="127.0.0.1", help="http 바인딩 주소 (루프백만 허용)")
@click.option("--port", default=18792, type=int, help="http 포트")
def mcp(transport, host, port):
    """MCP 서버. 중앙 1개 운영: `gemflow mcp --transport http` (systemd 사용자 서비스 권장)."""
    from gemflow import mcp_server

    if transport == "http" and host not in ("127.0.0.1", "localhost", "::1"):
        raise click.UsageError("http는 루프백 주소(127.0.0.1/localhost/::1)에만 바인딩합니다")
    mcp_server.run(transport, host, port)


@main.command("update")
@click.option("--check", "check_only", is_flag=True, help="업데이트 가능 여부만 확인 (변경 없음)")
@click.option("--restart/--no-restart", "restart_mcp", default=True, show_default=True,
              help="업데이트가 적용되면 실행 중인 mcp-gemflow.service를 재시작")
@click.option("--ref", default=None, help="특정 GitHub 브랜치·태그 지정 (기본: 최신 릴리스 또는 main)")
@click.option("--json", "as_json", is_flag=True)
def update_self(check_only, restart_mcp, ref, as_json):
    """GitHub(DeclanJeon/gemflow)에서 gemflow를 최신 버전으로 업데이트."""
    from gemflow import paths
    from gemflow.config import Settings
    from gemflow.self_update import SelfUpdater
    from gemflow.store import Store

    r = SelfUpdater(Settings.load(), Store(paths.db_path())).run(
        check_only=check_only,
        restart_mcp=restart_mcp,
        ref=ref,
    )
    if as_json:
        click.echo(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        click.echo(f"[{r.get('result')}] mode={r.get('mode', '?')}")
        if r.get("detail"):
            click.echo(f"  {r['detail']}", err=True)
        if r.get("dirty_files"):
            for f in r["dirty_files"]:
                click.echo(f"  dirty: {f}", err=True)
        if r.get("previous_commit") and r.get("commit"):
            click.echo(f"  commit: {r['previous_commit']} -> {r['commit']}")
        elif r.get("target"):
            click.echo(f"  target: {r['target']}")
        if r.get("mcp_restarted"):
            click.echo("  mcp-gemflow.service 재시작 완료")
    bad = r.get("result") in ("dirty-worktree", "failed")
    sys.exit(1 if bad else 0)


@main.command()
@click.option("--live", is_flag=True, help="Gemini 웹을 실제로 열어 로그인·플랜 확인 (생성 없음)")
def doctor(live):
    """설치·설정 점검 (한도·비용 사용 없음)."""
    import shutil as _sh

    from gemflow import paths
    from gemflow.config import Settings
    from gemflow.providers.aistudio import load_api_key
    from gemflow.providers.gemini_web.browser import profile_dir

    s = Settings.load()
    ok = True

    def line(good, msg):
        nonlocal ok
        ok = ok and good
        click.echo(("OK   " if good else "FAIL ") + msg)

    line(bool(_sh.which("google-chrome") or _sh.which("google-chrome-stable")), "시스템 Chrome")
    if not s.accounts:
        line(False, "등록된 계정 없음 — gemflow auth login --account NAME (또는 accounts add)")
    for acct in s.accounts:
        line((profile_dir(acct) / "Default").exists(), f"Gemini 웹 프로필 {acct}: {profile_dir(acct)}")
    click.echo(("OK   " if load_api_key() else "INFO ") + "GEMINI_API_KEY " + ("있음" if load_api_key() else
               "없음 — 구독 소진 시 API 대체 불가 (~/.config/gemflow/.env)"))
    import shutil as _sh

    click.echo(("OK   " if _sh.which("nlm") else "INFO ") + "nlm(NotebookLM) " + ("있음" if _sh.which("nlm") else
               "없음 — `gemflow make`를 쓰려면: uv tool install notebooklm-mcp-cli && nlm login"))
    click.echo(("OK   " if _sh.which("pdftoppm") else "INFO ") + "pdftoppm " + ("있음" if _sh.which("pdftoppm") else
               "없음 — 흑백 만화 PDF 변환에 필요: sudo apt install poppler-utils"))
    click.echo(f"INFO 출력 폴더: {s.output_dir}")
    click.echo(f"INFO DB: {paths.db_path()}")
    click.echo(f"INFO Gemini 웹 표면: {s.gemini_web_surface} (agent=gemini.google.com/agent, chat=/app 새 채팅)")
    if live:
        from gemflow.providers.gemini_web import auth as wauth

        for acct in s.accounts:
            st = wauth.status(acct)
            line(st["logged_in"], f"Gemini 웹 {acct}: {st}")
    sys.exit(0 if ok else 1)


@main.command()
@click.argument("request")
@click.option("--text", "-t", "texts", multiple=True, help="소재 텍스트 (반복 가능)")
@click.option("--url", "urls", multiple=True, help="소재 웹 주소 (반복 가능)")
@click.option("--youtube", "youtube", multiple=True, help="소재 유튜브 주소 (반복 가능)")
@click.option("--file", "files", multiple=True, type=click.Path(exists=True, dir_okay=False), help="소재 파일(PDF 등)")
@click.option("--notebook", default=None, help="이미 있는 NotebookLM 노트북 ID (소스 추가 없이 그 소스로 생성)")
@click.option("--kind", type=click.Choice(["comic", "audio", "video", "slides", "infographic", "report", "quiz",
                                           "flashcards", "mindmap", "data-table"]), default=None,
              help="산출물 종류를 직접 지정 (생략하면 요청문에서 판정)")
@click.option("--title", default="", help="노트북 제목")
@click.option("--language", default=None, help="BCP-47 언어 (기본: 요청문이 한글이면 ko)")
@click.option("--no-wait", is_flag=True, help="생성 요청까지만 하고 끝냄 (`gemflow studio resume JOB`으로 이어서)")
@click.option("--json", "as_json", is_flag=True)
def make(request, texts, urls, youtube, files, notebook, kind, title, language, no_wait, as_json):
    """NotebookLM으로 만들기: "이 소재로 흑백만화 만들어줘", "팟캐스트 만들어줘" 등 (만화·팟캐스트·영상 개요·슬라이드·
    인포그래픽·보고서·퀴즈·플래시카드·마인드맵·데이터 표)."""
    from gemflow import notebook as nbk

    try:
        req, note = nbk.request_from_text(request, kind=kind, texts=texts, urls=urls, youtube=youtube, files=files,
                                          notebook_id=notebook, title=title, language=language)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    studio = _studio()
    if note and not as_json:
        click.echo(note, err=True)
    job = studio.start(req)
    if no_wait:
        while job["status"] == "running" and job["phase"] != "generating":
            job = studio.advance(job["id"])
    else:
        if not as_json:
            click.echo(f"{nbk.LABELS[req.kind]} 생성 시작 (job {job['id']}) — 몇 분 걸릴 수 있음", err=True)
        job = studio.run_to_completion(job["id"])
    _emit_studio(job, as_json)


def _emit_studio(job: dict, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(job, ensure_ascii=False, indent=2))
    else:
        click.echo(f"[{job['status']}/{job['phase']}] job {job['id']}" + (f" 노트북 {job['notebook_id']}" if job.get("notebook_id") else ""))
        for f in job.get("files") or []:
            click.echo(f"  {f}")
        if job.get("detail"):
            click.echo(f"  {job['detail']}")
    if job["status"] == "failed":
        raise SystemExit(1)


@main.group()
def parallax():
    """스크롤 연동 2.5D 패럴랙스 사이트 (Gemini 웹 투명 레이어)."""


@parallax.command("plan")
@click.argument("brief")
@click.option("--scenes", default=5, type=click.IntRange(3, 8), help="장면 수 (표지+중간+마무리)")
@click.option("--style", default="", help="스타일 앵커 한 문장 (색·질감·빛)")
@click.option("--out", type=click.Path(dir_okay=False), default=None, help="spec.json 저장 경로 (생략하면 화면 출력)")
def parallax_plan(brief, scenes, style, out):
    """브리프로 장면 스펙 초안을 만든다. 생성 전에 spec.json의 문구·프롬프트를 고칠 것."""
    from gemflow import parallax as pxm

    spec = pxm.plan(brief, scenes=scenes, style=style)
    text = json.dumps(spec.to_dict(), ensure_ascii=False, indent=2)
    if out:
        Path(out).write_text(text)
        click.echo(f"{out} 저장 — 장면 {len(spec.scenes)}개, 생성 {spec.total_generations()}회 예상")
    else:
        click.echo(text)


@parallax.command("build")
@click.argument("spec_file", type=click.Path(exists=True, dir_okay=False))
@click.option("--out", type=click.Path(file_okay=False), required=True, help="사이트 출력 폴더 (이어하기 가능)")
@click.option("--account", default=None)
@click.option("--retries", default=2, type=click.IntRange(0, 5), help="알파 검사 실패·생성 실패 시 재시도 횟수")
@click.option("--dry-run", is_flag=True, help="생성하지 않고 호출 계획만 출력")
@click.option("--json", "as_json", is_flag=True)
def parallax_build(spec_file, out, account, retries, dry_run, as_json):
    """spec.json → 장면 배경 → 투명 레이어(알파 검사) → WebP → index.html. API 비용 없음."""
    from gemflow import parallax as pxm

    try:
        spec = pxm.Spec.from_dict(json.loads(Path(spec_file).read_text()))
    except (ValueError, OSError) as e:
        raise click.UsageError(f"스펙 오류: {e}") from None
    gen = None if dry_run else pxm.service_generator(_service(), account)
    try:
        report = pxm.build(spec, Path(out), gen, retries=retries, dry_run=dry_run)
    except pxm.ParallaxBlocked as e:
        click.echo(f"Gemini가 거절함: {e}\n수십 분 뒤 같은 명령을 다시 실행하면 만든 레이어는 건너뛰고 이어서 진행합니다.", err=True)
        raise SystemExit(10) from None
    except pxm.ParallaxError as e:
        click.echo(f"실패: {e}", err=True)
        raise SystemExit(1) from None
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif dry_run:
        click.echo(f"계획: 생성 {report['total']}회")
        for c in report["calls"]:
            click.echo(f"  {c['scene']}/{c['plane']}{' (투명)' if c['transparent'] else ''}")
    else:
        click.echo(f"완료: {Path(out) / 'index.html'} (생성 {report['generated']}회, 건너뜀 {report['skipped']}회)")
        for w in report["warnings"]:
            click.echo(f"  주의: {w}")


@main.group()
def studio():
    """NotebookLM 작업(`make`가 만든 것) 조회·재개."""


@studio.command("list")
@click.option("--json", "as_json", is_flag=True)
def studio_list(as_json):
    jobs = _studio().list_jobs()
    if as_json:
        click.echo(json.dumps(jobs, ensure_ascii=False, indent=2))
        return
    for j in jobs:
        click.echo(f"{j['id']}  {j['kind']:<11} {j['status']:<9} {j['phase']:<11} {j['updated_at']}")
    if not jobs:
        click.echo("작업 없음")


@studio.command("resume")
@click.argument("job_id")
@click.option("--no-wait", is_flag=True, help="한 단계만 진행하고 끝냄")
@click.option("--json", "as_json", is_flag=True)
def studio_resume(job_id, no_wait, as_json):
    """중단·대기 중인 작업을 이어서 진행(이미 만든 산출물은 다시 만들지 않음)."""
    s = _studio()
    try:
        job = s.advance(job_id) if no_wait else s.run_to_completion(job_id)
    except KeyError as e:
        raise click.UsageError(str(e.args[0])) from None
    _emit_studio(job, as_json)
