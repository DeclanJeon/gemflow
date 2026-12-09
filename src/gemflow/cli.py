"""gemflow CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import click

from gemflow.domain import GenRequest
from gemflow.router import JobResult


def _service():
    from gemflow.service import Service

    return Service.default()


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


_common = [
    click.option("--via", type=click.Choice(["flow", "flow_music", "gemini_web", "api"]), default=None,
                 help="경로 고정: flow(이미지·영상) | flow_music(음악) | gemini_web | api (api여도 승인은 받음)"),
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
    """Flow Music·Google Flow·Gemini 구독으로 음악·이미지·영상을 만들고, 이미지·영상만 소진 시 승인 후 API로 대체."""


@main.command()
@click.argument("prompt")
@click.option("--clip", is_flag=True, help="짧은 곡/클립 길이로 요청 (정확한 길이 보장 아님)")
@click.option("--image", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--model", default=None, help="모델 직접 지정 (Flow Music은 미지원, Gemini/API 계약용)")
@common
def music(prompt, clip, refs, model, via, account, as_json):
    """음악 생성."""
    if via == "flow":
        raise click.UsageError("Google Flow는 음악을 만들지 않음 — 음악은 flow_music 사용")
    if via == "api":
        raise click.UsageError("음악 API fallback은 없음 — flow_music 또는 gemini_web을 사용")
    _run(GenRequest(kind="music", prompt=prompt, clip=clip, refs=tuple(refs), model=model),
         via, account, as_json)


@main.command()
@click.argument("prompt")
@click.option("--ref", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--aspect", default=None)
@click.option("-n", "--count", default=1, type=click.IntRange(1, 4))
@click.option("--pro", is_flag=True, help="Nano Banana Pro")
@click.option("--model", default=None, help="모델 직접 지정 (Flow: nano2/nano-pro …; 기본은 지원되는 최신 Nano Banana)")
@common
def image(prompt, refs, aspect, count, pro, model, via, account, as_json):
    """이미지 생성."""
    _run(GenRequest(kind="image", prompt=prompt, refs=tuple(refs), aspect=aspect, count=count, pro=pro,
                    model=model), via, account, as_json)


@main.command()
@click.argument("prompt")
@click.option("--initial-frame", "frame", type=click.Path(exists=True, dir_okay=False), default=None)
@click.option("--ref", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False),
              help="참조 이미지 (r2v, 모델별 최대 3~7장; --initial-frame과 동시 사용 불가)")
@click.option("--aspect", type=click.Choice(["9:16", "16:9"]), default=None)
@click.option("--duration", type=click.IntRange(3, 15), default=None)
@click.option("--model", default=None, help="모델 직접 지정 (Flow: veo-lite, veo-fast, omni-1.2-flash …)")
@common
def video(prompt, frame, refs, aspect, duration, model, via, account, as_json):
    """영상 생성."""
    if frame and refs:
        raise click.UsageError("--initial-frame 과 --ref 는 동시에 사용할 수 없음")
    if refs:
        req = GenRequest(kind="video", prompt=prompt, refs=tuple(refs), aspect=aspect, duration=duration,
                         model=model, ref_mode="r2v")
    elif frame:
        req = GenRequest(kind="video", prompt=prompt, refs=(frame,), aspect=aspect, duration=duration,
                         model=model, ref_mode="initial_frame")
    else:
        req = GenRequest(kind="video", prompt=prompt, refs=(), aspect=aspect, duration=duration, model=model)
    _run(req, via, account, as_json)


@main.command()
@click.argument("clips", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--out-file", type=click.Path(dir_okay=False), default=None, help="출력 MP4 (기본: 출력폴더/compose)")
@click.option("--music", type=click.Path(exists=True, dir_okay=False), default=None, help="완성된 음악 파일")
@click.option("--music-prompt", default=None, help="음악을 생성해 넣음 (Flow Music → Gemini 웹)")
@click.option("--music-clip", is_flag=True, help="음악을 짧은 곡/클립 길이로 요청")
@click.option("--voiceover", type=click.Path(exists=True, dir_okay=False), default=None, help="완성된 내레이션 파일")
@click.option("--voiceover-text", type=click.Path(exists=True, dir_okay=False), default=None,
              help="내레이션 텍스트 파일 (gflow audio narrate로 합성)")
@click.option("--voice", default=None, help="내레이션 음성 ID")
@click.option("--music-volume", default=0.3, type=click.FloatRange(0.0, 1.0))
@click.option("--voiceover-volume", default=1.0, type=click.FloatRange(0.0, 1.0))
@click.option("--clip-volume", default=1.0, type=click.FloatRange(0.0, 1.0))
@click.option("--no-duck", is_flag=True, help="보이스오버 아래로 음악을 낮추지 않음")
@common
def compose(clips, out_file, music, music_prompt, music_clip, voiceover, voiceover_text, voice, music_volume,
            voiceover_volume, clip_volume, no_duck, as_json, via, account):
    """Flow 클립 + 생성된 음악 + 내레이션을 하나의 영상으로 합친다 (Flow 크레딧 0)."""
    from gemflow import compose as C

    settings = _service().settings
    out = Path(out_file) if out_file else C.default_out_file(settings)
    try:
        if music and music_prompt:
            raise click.UsageError("--music 과 --music-prompt 중 하나만")
        if voiceover and voiceover_text:
            raise click.UsageError("--voiceover 와 --voiceover-text 중 하나만")
        if music_prompt:
            if via == "flow":
                raise click.UsageError("Google Flow는 음악을 만들지 않음 — 음악은 flow_music 사용")
            if via == "api":
                raise click.UsageError("음악 API fallback은 없음 — flow_music 또는 gemini_web을 사용")
            music = str(C.generate_music(settings, music_prompt, clip=music_clip, via=via, account=account))
        vo = voiceover
        if voiceover_text:
            voice_tmp = out.with_name(out.stem + "-voice.mp3")
            vo = str(C.narrate(settings, Path(voiceover_text).read_text(encoding="utf-8"), voice_tmp, voice=voice))
        path = C.assemble(settings, [Path(c) for c in clips], out, music=Path(music) if music else None,
                          voiceover=Path(vo) if vo else None, music_volume=music_volume,
                          voiceover_volume=voiceover_volume, clip_volume=clip_volume, duck=not no_duck)
    except C.ComposeError as e:
        click.echo(str(e), err=True)
        sys.exit(1)
    if as_json:
        click.echo(json.dumps({"out_file": str(path)}, ensure_ascii=False, indent=2))
    else:
        click.echo(str(path))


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
    """한도 소진 경로와 차단된 계정."""
    q = _service().quota()
    if as_json:
        click.echo(json.dumps(q, ensure_ascii=False, indent=2))
        return
    for r in q["exhausted_routes"]:
        click.echo(f"소진  {r['route']:<22} 회복 예상 {r['until'][:16]}  {r['detail'] or ''}")
    for b in q["blocked_accounts"]:
        click.echo(f"차단  {b['account']:<22} {b['reason']}  (해제: gemflow unblock {b['account']})")
    if not q["exhausted_routes"] and not q["blocked_accounts"]:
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
    """최근 N일 사용량: 경로별 생성 수, Flow 크레딧, API 비용."""
    u = _service().usage(days)
    if as_json:
        click.echo(json.dumps(u, ensure_ascii=False, indent=2))
        return
    click.echo(f"최근 {days}일")
    for r in u["by_route"]:
        kinds = ", ".join(f"{k} {n}" for k, n in r["kinds"].items())
        extra = (f"  Flow 크레딧 {r['flow_credits']:g}" if r["flow_credits"] else "") + \
                (f"  API ${r['usd']:.2f}" if r["usd"] else "")
        click.echo(f"  {r['route']:<22} {r['runs']:>3}건 ({kinds}){extra}")
    t = u["totals"]
    click.echo(f"합계 {t['runs']}건 성공, {t['failed']}건 실패/보류, Flow 크레딧 {t['flow_credits']:g}, API ${t['usd']:.2f}")


@main.command()
@click.argument("account")
def unblock(account):
    """차단 표시 해제 (사람이 확인한 뒤에만)."""
    _service().unblock(account)
    click.echo(f"{account} 차단 해제")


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
    rows = [{"name": a, "gflow_profile": s.gflow_profile(a), "priority": i + 1} for i, a in enumerate(s.accounts)]
    if as_json:
        click.echo(json.dumps(rows, ensure_ascii=False, indent=2))
    elif not rows:
        click.echo("계정이 없습니다. `gemflow auth import --account NAME` 또는 `gemflow accounts add NAME`")
    else:
        for r in rows:
            click.echo(f"{r['priority']}. {r['name']}  (gflow 프로필: {r['gflow_profile']})")


@accounts.command("add")
@click.argument("name")
@click.option("--gflow-profile", default=None, help="gflow 프로필 이름 (기본: 계정 이름과 같음)")
def accounts_add(name, gflow_profile):
    """계정을 등록만 한다 (로그인 세션은 auth import|login으로 따로 만든다)."""
    from gemflow.config import Settings

    try:
        added = Settings.load().add_account(name, gflow_profile)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    click.echo(f"{'등록' if added else '이미 있음'}: {name}")


@accounts.command("remove")
@click.argument("name")
def accounts_remove(name):
    from gemflow.config import Settings

    click.echo(f"제거: {name}" if Settings.load().remove_account(name) else f"없는 계정: {name}")


@auth.command("import")
@click.option("--account", required=True)
@click.option("--gflow-profile", default=None, help="기본: 같은 이름의 gflow 프로필")
@click.option("--surface", type=click.Choice(["gemini_web", "flow_music"]), default="gemini_web")
@click.option("--force", is_flag=True)
def auth_import(account, gflow_profile, force, surface):
    """로그인된 gflow 프로필을 Gemini 웹 프로필로 복사."""
    from gemflow.config import Settings
    from gemflow.providers.flow_music import auth as fmauth
    from gemflow.providers.gemini_web import auth as wauth

    settings = Settings.load()
    try:
        src = gflow_profile or settings.gflow_profile(account)
        target_auth = fmauth if surface == "flow_music" else wauth
        click.echo(f"복사 완료: {target_auth.import_from_gflow(account, src, force=force)}")
        settings.add_account(account, gflow_profile)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    click.echo(f"계정 등록: {account}")


def _run_interactive(argv: list[str]) -> int:
    return subprocess.call(argv)


@auth.command("flow")
@click.option("--account", required=True)
def auth_flow(account):
    """Flow(gflow)에 로그인: gflow의 로그인 창을 연다. 끝나면 `auth import`로 Gemini 웹 프로필에 복사."""
    from gemflow import gflow_bin
    from gemflow.config import Settings

    s = Settings.load()
    try:
        s.add_account(account)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    code = _run_interactive([gflow_bin.resolve(s), "auth", "login", "--profile", s.gflow_profile(account)])
    if code == 0:
        click.echo(f"Flow 로그인 완료. 이어서: gemflow auth import --account {account}")
    sys.exit(code)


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
        click.echo("계정이 없습니다. `gemflow auth import --account NAME`")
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
def mcp():
    """stdio MCP 서버."""
    from gemflow.mcp_server import run

    run()


def _updater():
    from gemflow import paths
    from gemflow.config import Settings
    from gemflow.store import Store
    from gemflow.updater import Updater

    return Updater(Settings.load(), Store(paths.db_path()))


@main.group()
def updater():
    """gflow 자동 업데이트 (GitHub 릴리스 → 점검 → 실패 시 되돌림)."""


@updater.command("run")
def updater_run():
    """지금 한 번 확인·업데이트."""
    r = _updater().run()
    click.echo(json.dumps(r, ensure_ascii=False))
    sys.exit(1 if r["result"] in ("rolled-back", "rollback-failed", "install-failed", "gflow-missing") else 0)


@updater.command("status")
def updater_status():
    click.echo(json.dumps(_updater().status(), ensure_ascii=False, indent=2))


@updater.command("rollback")
def updater_rollback():
    """직전 gflow 버전으로 되돌리고 현재 버전을 차단."""
    click.echo(json.dumps(_updater().rollback(), ensure_ascii=False))


@updater.command("unblock")
@click.argument("version")
def updater_unblock(version):
    _updater().unblock(version)
    click.echo(f"{version} 차단 해제")


@updater.command("install")
def updater_install():
    """30분마다 도는 systemd 사용자 타이머 설치."""
    from gemflow import systemd

    click.echo(f"설치: {systemd.install()}")


@updater.command("uninstall")
def updater_uninstall():
    from gemflow import systemd

    systemd.uninstall()
    click.echo("타이머 제거")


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

    from gemflow import gflow_bin

    exe = gflow_bin.resolve(s)
    kind = "gemflow와 함께 설치된 gflow" if gflow_bin.is_bundled(s) else ("설정한 gflow" if s.gflow_bin else "PATH의 gflow")
    line(bool(_sh.which(exe) or Path(exe).is_file()), f"{kind}: {exe}")
    line(bool(_sh.which("google-chrome") or _sh.which("google-chrome-stable")), "시스템 Chrome")
    if not s.accounts:
        line(False, "등록된 계정 없음 — gemflow auth import --account NAME (또는 auth login / accounts add)")
    for acct in s.accounts:
        line((profile_dir(acct) / "Default").exists(), f"Gemini 웹 프로필 {acct}: {profile_dir(acct)}")
    click.echo(("OK   " if load_api_key() else "INFO ") + "GEMINI_API_KEY " + ("있음" if load_api_key() else
               "없음 — 구독 소진 시 API 대체 불가 (~/.config/gemflow/.env)"))
    click.echo(f"INFO 출력 폴더: {s.output_dir}")
    click.echo(f"INFO DB: {paths.db_path()}")
    click.echo("INFO gflow: " + json.dumps(_updater().status(), ensure_ascii=False))
    if live:
        from gemflow.providers.gemini_web import auth as wauth

        for acct in s.accounts:
            st = wauth.status(acct)
            line(st["logged_in"], f"Gemini 웹 {acct}: {st}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
