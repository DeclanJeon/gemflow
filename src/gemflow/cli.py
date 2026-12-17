"""gemflow CLI."""

from __future__ import annotations

import json
import re
import subprocess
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


def _flow_ops():
    from gemflow.config import Settings
    from gemflow.flow_ops import FlowOps

    return FlowOps(Settings.load())


def _emit_flow_op(res: dict, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
    elif res.get("status") == "succeeded":
        click.echo(json.dumps(res.get("data", res), ensure_ascii=False, indent=2))
    else:
        click.echo("실패: " + str(res.get("detail") or res), err=True)
    if res.get("status") != "succeeded":
        raise SystemExit(1)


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
    """A ref is an existing local file or the media UUID of an image already in Flow."""
    for r in refs:
        if not (Path(r).is_file() or _UUID.match(r)):
            raise click.UsageError(f"참조를 찾을 수 없음 (파일 경로 또는 Flow 미디어 UUID): {r}")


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
@click.option("--ref", "refs", multiple=True,
              help="참조 이미지: 로컬 파일 경로 또는 이미 올라간 Flow 미디어 ID(UUID). Nano Banana 3은 최대 14장")
@click.option("--aspect", default=None)
@click.option("-n", "--count", default=1, type=click.IntRange(1, 4))
@click.option("--pro", is_flag=True, help="Nano Banana Pro (사용하면 Flow로 라우팅)")
@click.option("--model", default=None, help="모델 직접 지정 (Flow: nano3/nano-pro/nano2 …; 사용하면 Flow로 라우팅, 기본은 Nano Banana 3)")
@click.option("--thinking", type=click.Choice(["low", "medium", "high"]), default=None,
              help="Nano Banana 생각 수준 (Flow 설정창 값; 사용하면 Flow로 라우팅)")
@click.option("--transparent", is_flag=True, help="투명 배경 PNG(RGBA)로 생성하고 알파를 검사")
@click.option("--project", default=None, help="이 Flow 프로젝트 안에서 생성 (시리즈 일관성)")
@click.option("--character", "characters", multiple=True, help="저장된 Flow 캐릭터 엔티티 ID (--project 필요, 반복 가능)")
@common
def image(prompt, refs, aspect, count, pro, model, thinking, transparent, project, characters, via, account, as_json):
    """이미지 생성 (Gemini 웹 우선, Flow Nano Banana 폴백). @이름으로 저장된 Flow 캐릭터를 부를 수 있음."""
    _check_refs(refs)
    _run(GenRequest(kind="image", prompt=prompt, refs=tuple(refs), aspect=aspect, count=count, pro=pro,
                    model=model, thinking=thinking, project=project, characters=tuple(characters),
                    transparent=transparent),
         via, account, as_json)


@main.command()
@click.argument("image")
@click.option("--layers", type=click.IntRange(2, 8), default=None, help="레이어 수(배경 포함). 생략하면 Flow가 정함")
@click.option("--prompt", default=None, help='나눌 방식 지시. 예: "하늘, 산, 집, 사람으로 나눠줘"')
@click.option("--account", default=None)
@click.option("--out", "out_dir", type=click.Path(file_okay=False), default=None, help="저장 폴더 (기본: 출력폴더/extract/날짜)")
@click.option("--json", "as_json", is_flag=True)
def extract(image, layers, prompt, account, out_dir, as_json):
    """이미지 레이어 분리 (Flow 도구 'Image Extract', Nano Banana 3): 배경판 + 투명 레이어 PNG.

    IMAGE는 로컬 이미지 파일 또는 Flow 미디어 UUID. 결과 폴더에 00_background.png, 01_layer.png…, preview.png,
    layers.json이 생긴다. Flow 화면이 잠깐 열린다(gflow 프로필의 Chrome).
    """
    try:
        res = _service().extract(image, prompt=prompt, layers=layers, account=account, out_dir=out_dir)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
    elif res["status"] == "succeeded":
        click.echo(f"레이어 {len(res['files'])}장 → {res.get('folder', Path(res['files'][0]).parent)}")
        for f in res["files"]:
            click.echo(f"  {f}")
        click.echo(f"  미리보기: {res['preview']}")
    else:
        click.echo("실패: " + res["detail"], err=True)
    if res["status"] != "succeeded":
        raise SystemExit(1)


@main.command()
@click.argument("media_id")
@click.option("--scale", type=click.Choice(["2k", "4k"]), default="2k", help="4k는 Flow Ultra 요금제만")
@click.option("--account", default=None)
@click.option("--project", default=None, help="gflow가 기록하지 않은 이미지(웹 UI에서 만든 것)일 때만")
@click.option("--json", "as_json", is_flag=True)
def upscale(media_id, scale, account, project, as_json):
    """Flow가 만든 이미지를 2K/4K로 업스케일 (media_id는 결과 파일 옆 .json의 meta.media_ids)."""
    try:
        res = _service().upscale(media_id, scale, account, project)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        click.echo(("완료: " + ", ".join(res["files"])) if res["status"] == "succeeded" else "실패: " + res["detail"])
    if res["status"] != "succeeded":
        raise SystemExit(1)


@main.command("image-svg")
@click.argument("prompt")
@click.option("--image", default=None, help="기준 이미지 경로 또는 Flow 미디어 UUID")
@click.option("--ref", "refs", multiple=True, help="추가 참조 이미지 경로 또는 Flow 미디어 UUID (반복 가능)")
@click.option("--aspect", type=click.Choice(["1:1", "9:16", "16:9", "3:4", "4:3"]), default=None)
@click.option("--embed/--no-embed", default=False, help="래스터 레이어를 SVG 안에 base64로 내장")
@click.option("--project", default=None)
@click.option("--out-dir", type=click.Path(file_okay=False), default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def image_svg(prompt, image, refs, aspect, embed, project, out_dir, account, as_json):
    """Flow 레이어드 SVG 생성 (벡터 텍스트/그룹 + RGBA 레이어, Veo 크레딧 0)."""
    _emit_flow_op(
        _flow_ops().image_svg(
            prompt, image=image, refs=refs, aspect=aspect, embed=embed,
            project=project, account=account, out_dir=out_dir,
        ),
        as_json,
    )


@main.command("image-layers")
@click.argument("source")
@click.option("--prompt", default=None, help="분리할 레이어 설명 (생략 시 자동 분리)")
@click.option("--project", default=None)
@click.option("--out-dir", type=click.Path(file_okay=False), default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def image_layers(source, prompt, project, out_dir, account, as_json):
    """Flow 이미지 레이어 분리 (gflow image layers, Nano Banana 3, Veo 크레딧 0)."""
    _emit_flow_op(
        _flow_ops().image_layers(source, prompt=prompt, project=project, account=account, out_dir=out_dir),
        as_json,
    )


@main.command("image-upload")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--project", default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def image_upload(path, project, account, as_json):
    """로컬 이미지를 Flow 프로젝트에 업로드하고 media_id를 반환."""
    _emit_flow_op(_flow_ops().image_upload(path, project=project, account=account), as_json)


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


@main.command("video-edit")
@click.argument("source")
@click.argument("prompt")
@click.option("--ref", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--model", type=click.Choice(["omni-1.2", "omni-1.2-flash", "omni-flash"]), default="omni-1.2")
@click.option("--aspect", type=click.Choice(["9:16", "16:9"]), default=None)
@click.option("--resolution", type=click.Choice(["360p", "720p"]), default=None)
@click.option("-n", "--count", type=click.IntRange(1, 4), default=1)
@click.option("--max-credits", type=click.IntRange(0, None), default=None)
@click.option("--project", default=None)
@click.option("--out-dir", type=click.Path(file_okay=False), default=None)
@click.option("--out-file", type=click.Path(dir_okay=False), default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def video_edit(source, prompt, refs, model, aspect, resolution, count, max_credits, project, out_dir, out_file,
               account, as_json):
    """Flow 영상 편집 (V2V, 로컬 mp4 또는 Flow 클립 UUID + 프롬프트 + 참조 이미지)."""
    _emit_flow_op(
        _flow_ops().video_edit(
            source, prompt, refs=refs, model=model, aspect=aspect, resolution=resolution, count=count,
            max_credits=max_credits, project=project, account=account, out_dir=out_dir, out_file=out_file,
        ),
        as_json,
    )


@main.command("video-extend")
@click.argument("source")
@click.argument("prompt")
@click.option("--duration", type=click.IntRange(3, 10), default=None)
@click.option("--aspect", type=click.Choice(["9:16", "16:9"]), default=None)
@click.option("--ref", "refs", multiple=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--max-credits", type=click.IntRange(0, None), default=None)
@click.option("--project", default=None)
@click.option("--out-file", type=click.Path(dir_okay=False), default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def video_extend(source, prompt, duration, aspect, refs, max_credits, project, out_file, account, as_json):
    """Flow 클립 이어서 연장 (로컬 mp4 또는 Flow 미디어 UUID)."""
    _emit_flow_op(
        _flow_ops().video_extend(
            source, prompt, duration=duration, aspect=aspect, refs=refs, max_credits=max_credits,
            project=project, out_file=out_file, account=account,
        ),
        as_json,
    )


@main.command("video-upscale")
@click.argument("media_id")
@click.option("--scale", type=click.Choice(["4k", "1080p", "720p", "270p"]), default=None,
              help="4k(Ultra 크레딧 소모) | 1080p | 720p | 270p(GIF)")
@click.option("--project", default=None)
@click.option("--out-dir", type=click.Path(file_okay=False), default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def video_upscale(media_id, scale, project, out_dir, account, as_json):
    """Flow 영상 업스케일 (4K/1080p/720p) 또는 270p GIF 내보내기."""
    _emit_flow_op(
        _flow_ops().video_upscale(media_id, scale=scale, project=project, account=account, out_dir=out_dir),
        as_json,
    )


@main.group()
def character():
    """Flow 캐릭터(@Character) 엔티티 관리."""


@character.command("create")
@click.option("--project", required=True)
@click.option("--name", required=True)
@click.option("--face-prompt", default=None)
@click.option("--image", type=click.Path(exists=True, dir_okay=False), default=None)
@click.option("--body-image", type=click.Path(exists=True, dir_okay=False), default=None)
@click.option("--body-prompt", default=None)
@click.option("--voice", default=None)
@click.option("--personality", default=None)
@click.option("--model", type=click.Choice(["nano2", "nanopro"]), default="nano2")
@click.option("--format-prompt", is_flag=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def character_create(project, name, face_prompt, image, body_image, body_prompt, voice, personality,
                     model, format_prompt, account, as_json):
    """Flow 프로젝트에 캐릭터 생성."""
    _emit_flow_op(
        _flow_ops().character_create(
            project, name, face_prompt=face_prompt, image=image, body_image=body_image, body_prompt=body_prompt,
            voice=voice, personality=personality, model=model, format_prompt=format_prompt, account=account,
        ),
        as_json,
    )


@character.command("list")
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def character_list(project, account, as_json):
    """프로젝트의 캐릭터 목록 조회."""
    _emit_flow_op(_flow_ops().character_list(project, account=account), as_json)


@character.command("show")
@click.option("--project", required=True)
@click.option("--id", "char_id", default=None)
@click.option("--name", default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def character_show(project, char_id, name, account, as_json):
    """캐릭터 상세 조회."""
    _emit_flow_op(_flow_ops().character_show(project, char_id=char_id, name=name, account=account), as_json)


@character.command("rm")
@click.option("--project", required=True)
@click.option("--id", "char_id", default=None)
@click.option("--name", default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def character_rm(project, char_id, name, account, as_json):
    """캐릭터 삭제(휴지통 이동)."""
    _emit_flow_op(_flow_ops().character_rm(project, char_id=char_id, name=name, account=account), as_json)


@character.command("voices")
@click.option("--json", "as_json", is_flag=True)
def character_voices(as_json):
    """캐릭터 TTS 프리셋 음성 목록 조회."""
    _emit_flow_op(_flow_ops().character_voices(), as_json)


@main.command("voice-tts")
@click.argument("text")
@click.option("--out-file", required=True, type=click.Path(dir_okay=False))
@click.option("--provider", type=click.Choice(["edge", "gemini"]), default="edge")
@click.option("--voice", default=None)
@click.option("--rate", default="+0%")
@click.option("--pitch", default="+0Hz")
@click.option("--json", "as_json", is_flag=True)
def voice_tts(text, out_file, provider, voice, rate, pitch, as_json):
    """텍스트를 음성 파일로 합성 (Flow 크레딧 0)."""
    _emit_flow_op(
        _flow_ops().voice_tts(text, out_file, provider=provider, voice=voice, rate=rate, pitch=pitch),
        as_json,
    )


@main.group()
def scene():
    """Flow Scene 클립 조합 및 서버 측 무과금 렌더링."""


@scene.command("create")
@click.argument("clip_refs", nargs=-1, required=True)
@click.option("--project", required=True)
@click.option("--out-file", type=click.Path(dir_okay=False), default=None)
@click.option("--force", is_flag=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def scene_create(clip_refs, project, out_file, force, account, as_json):
    """클립 참조(workflowId[:start-end])로 Flow Scene 생성."""
    _emit_flow_op(
        _flow_ops().scene_create(project, clip_refs, out_file=out_file, force=force, account=account),
        as_json,
    )


@scene.command("show")
@click.option("--project", required=True)
@click.option("--scene", "scene_id", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def scene_show(project, scene_id, account, as_json):
    """Flow Scene 클립 구성 조회."""
    _emit_flow_op(_flow_ops().scene_show(project, scene_id, account=account), as_json)


@main.group()
def instructions():
    """Flow 프로젝트 Agent-Mode 지침 카드 관리 (크레딧 0)."""


@instructions.command("list")
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def instructions_list(project, account, as_json):
    """프로젝트 지침 카드 목록 조회."""
    _emit_flow_op(_flow_ops().instructions_list(project, account=account), as_json)


@instructions.command("add")
@click.argument("title")
@click.option("--text", required=True)
@click.option("--ref", "refs", multiple=True)
@click.option("--disabled", is_flag=True)
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def instructions_add(title, text, refs, disabled, project, account, as_json):
    """프로젝트 지침 카드 추가."""
    _emit_flow_op(
        _flow_ops().instructions_add(project, title, text, refs=refs, disabled=disabled, account=account),
        as_json,
    )


@instructions.command("enable")
@click.argument("title", required=False)
@click.option("--id", "card_id", default=None)
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def instructions_enable(title, card_id, project, account, as_json):
    """지침 카드 활성화."""
    _emit_flow_op(_flow_ops().instructions_enable(project, title=title, card_id=card_id, account=account), as_json)


@instructions.command("disable")
@click.argument("title", required=False)
@click.option("--id", "card_id", default=None)
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def instructions_disable(title, card_id, project, account, as_json):
    """지침 카드 비활성화."""
    _emit_flow_op(_flow_ops().instructions_disable(project, title=title, card_id=card_id, account=account), as_json)


@instructions.command("rm")
@click.argument("title", required=False)
@click.option("--id", "card_id", default=None)
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def instructions_rm(title, card_id, project, account, as_json):
    """지침 카드 삭제."""
    _emit_flow_op(_flow_ops().instructions_rm(project, title=title, card_id=card_id, account=account), as_json)


@instructions.command("toggle-mode")
@click.option("--on/--off", "on", required=True)
@click.option("--project", required=True)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def instructions_toggle_mode(on, project, account, as_json):
    """프로젝트 Agent-Mode 지침 마스터 스위치 전환."""
    _emit_flow_op(_flow_ops().instructions_toggle_mode(project, on=on, account=account), as_json)


@main.command("credits")
@click.option("--account", default=None, help="특정 계정만 조회 (생략 시 전체 프로필)")
@click.option("--refresh", is_flag=True, help="세션 만료 시 헤드리스 갱신 후 재조회")
@click.option("--json", "as_json", is_flag=True)
def credits_cmd(account, refresh, as_json):
    """Google Flow Veo 크레딧 잔액 조회 (크레딧 소모 없음)."""
    _emit_flow_op(_flow_ops().credits(account=account, refresh=refresh), as_json)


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
@click.option("--transport", type=click.Choice(["stdio", "http"]), default="stdio",
              help="stdio(세션마다 1개, 기본) | http(시스템에 1개만 띄우고 모든 에이전트가 URL로 접속)")
@click.option("--host", default="127.0.0.1", help="http 바인딩 주소 (루프백만 허용)")
@click.option("--port", default=18792, type=int, help="http 포트")
@click.option("--with-gflow/--no-gflow", default=True,
              help="http에서 gflow MCP 프로세스 1개를 모든 세션이 공유하도록 /gflow/mcp로 제공")
def mcp(transport, host, port, with_gflow):
    """MCP 서버. 중앙 1개 운영: `gemflow mcp --transport http` (systemd 사용자 서비스 권장)."""
    from gemflow import mcp_server

    if transport == "http" and host not in ("127.0.0.1", "localhost", "::1"):
        raise click.UsageError("http는 루프백 주소(127.0.0.1/localhost/::1)에만 바인딩합니다")
    if with_gflow:
        mcp_server.run(transport, host, port)
    else:
        mcp_server.run(transport, host, port, with_gflow=False)


def _updater():
    from gemflow import paths
    from gemflow.config import Settings
    from gemflow.store import Store
    from gemflow.updater import Updater

    return Updater(Settings.load(), Store(paths.db_path()))


@main.command("update")
@click.option("--check", "check_only", is_flag=True, help="업데이트 가능 여부만 확인 (변경 없음)")
@click.option("--with-gflow/--no-gflow", default=True, show_default=True,
              help="내부 gflow-cli도 함께 최신 릴리스로 업데이트")
@click.option("--restart/--no-restart", "restart_mcp", default=True, show_default=True,
              help="업데이트가 적용되면 실행 중인 mcp-gemflow.service를 재시작")
@click.option("--ref", default=None, help="특정 GitHub 브랜치·태그 지정 (기본: 최신 릴리스 또는 main)")
@click.option("--json", "as_json", is_flag=True)
def update_self(check_only, with_gflow, restart_mcp, ref, as_json):
    """GitHub(DeclanJeon/gemflow)에서 gemflow를 최신 버전으로 업데이트."""
    from gemflow import paths
    from gemflow.config import Settings
    from gemflow.self_update import SelfUpdater
    from gemflow.store import Store

    r = SelfUpdater(Settings.load(), Store(paths.db_path())).run(
        check_only=check_only,
        with_gflow=with_gflow,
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
        if "gflow" in r:
            g = r["gflow"]
            click.echo(f"  gflow: {g.get('result')} ({g.get('version') or g.get('installed') or '?'})")
        if r.get("mcp_restarted"):
            click.echo("  mcp-gemflow.service 재시작 완료")
    bad = r.get("result") in ("dirty-worktree", "failed")
    sys.exit(1 if bad else 0)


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
    import shutil as _sh

    click.echo(("OK   " if _sh.which("nlm") else "INFO ") + "nlm(NotebookLM) " + ("있음" if _sh.which("nlm") else
               "없음 — `gemflow make`를 쓰려면: uv tool install notebooklm-mcp-cli && nlm login"))
    click.echo(("OK   " if _sh.which("pdftoppm") else "INFO ") + "pdftoppm " + ("있음" if _sh.which("pdftoppm") else
               "없음 — 흑백 만화 PDF 변환에 필요: sudo apt install poppler-utils"))
    click.echo(f"INFO 출력 폴더: {s.output_dir}")
    click.echo(f"INFO DB: {paths.db_path()}")
    click.echo("INFO gflow: " + json.dumps(_updater().status(), ensure_ascii=False))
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
    """스크롤 연동 2.5D 패럴랙스 사이트 (Flow Nano Banana 3 투명 레이어)."""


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
    """spec.json → 장면 배경 → 투명 레이어(알파 검사) → WebP → index.html. Flow 전용, API 비용 없음."""
    from gemflow import parallax as pxm

    try:
        spec = pxm.Spec.from_dict(json.loads(Path(spec_file).read_text()))
    except (ValueError, OSError) as e:
        raise click.UsageError(f"스펙 오류: {e}") from None
    gen = None if dry_run else pxm.service_generator(_service(), account)
    try:
        report = pxm.build(spec, Path(out), gen, retries=retries, dry_run=dry_run)
    except pxm.ParallaxBlocked as e:
        click.echo(f"Flow가 거절함: {e}\n수십 분 뒤 같은 명령을 다시 실행하면 만든 레이어는 건너뛰고 이어서 진행합니다.", err=True)
        raise SystemExit(10) from None
    except pxm.ParallaxError as e:
        click.echo(f"실패: {e}", err=True)
        raise SystemExit(1) from None
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif dry_run:
        click.echo(f"계획: Flow 생성 {report['total']}회")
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


@main.group("flow-tool")
def flow_tool():
    """flow.google.com Flow Tools(애플릿) 목록·실행 (flow-sdk 직접 구동)."""


@flow_tool.command("list")
@click.option("--json", "as_json", is_flag=True)
def flow_tool_list(as_json):
    """내장된 Flow Tools 카탈로그 출력."""
    from gemflow.flow_tools import FLOW_TOOLS

    rows = [{"slug": t.slug, "tool_id": t.tool_id, "name": t.name, "description": t.description}
            for t in FLOW_TOOLS.values()]
    if as_json:
        click.echo(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            click.echo(f"{r['slug']:<18} {r['name']:<18} {r['description']}")


@flow_tool.command("run")
@click.argument("tool")
@click.option("--project", required=True, help="도구가 추가된 Flow 프로젝트 id")
@click.option("--op", default="image", show_default=True,
              help="flow-sdk 작업: image|image_layers|svg_layers|video|video_experimental|text")
@click.option("--prompt", default=None, help="프롬프트")
@click.option("--args", "args_json", default=None, help="flow-sdk 옵션 JSON (예: '{\"aspectRatio\":\"16:9\"}')")
@click.option("--upload", "uploads", multiple=True, type=click.Path(exists=True, dir_okay=False),
              help="파일을 업로드하고 media id를 결과에 기록 (반복 가능)")
@click.option("--source", default=None, help="기본 입력 (로컬 파일 또는 Flow 미디어 UUID)")
@click.option("--ref", "refs", multiple=True, help="참조 입력 (로컬 파일 또는 Flow 미디어 UUID; 반복 가능)")
@click.option("--out-dir", type=click.Path(file_okay=False), default=None)
@click.option("--account", default=None)
@click.option("--json", "as_json", is_flag=True)
def flow_tool_run(tool, project, op, prompt, args_json, uploads, source, refs, out_dir, account, as_json):
    """Flow Tools 애플릿을 열어 flow-sdk generate 작업을 실행하고 결과를 저장."""
    from gemflow import paths as gpaths
    from gemflow.config import Settings
    from gemflow.flow_tools import FlowToolError, FlowToolSession, resolve_op, resolve_tool, run_generate
    from gemflow.gate import GateBusy, job_gate
    from gemflow.providers.flow import flow_pace
    from gemflow.service import NO_ACCOUNTS_HINT

    settings = Settings.load()
    try:
        ft = resolve_tool(tool)
        resolve_op(op)
        args = json.loads(args_json) if args_json else None
        if args is not None and not isinstance(args, dict):
            raise click.UsageError("--args는 JSON 객체여야 합니다")
    except (FlowToolError, ValueError) as e:
        raise click.UsageError(str(e)) from None

    acct = account or (settings.accounts[0] if settings.accounts else None)
    if acct is None:
        raise click.UsageError(NO_ACCOUNTS_HINT)

    folder = Path(out_dir).expanduser() if out_dir else gpaths.ensure(settings.output_dir / "flow-tools")

    try:
        with job_gate(settings.gate_wait_s):
            flow_pace(acct, *settings.flow_submit_gap_s)
            with FlowToolSession(settings, acct, project, ft) as applet:
                res = run_generate(
                    applet, ft, op, prompt=prompt, args=args, uploads=uploads,
                    source=source, refs=refs, out_dir=folder,
                )
    except (FlowToolError, GateBusy) as e:
        res = {"status": "failed", "detail": str(e)}

    res["route"] = f"flow:{acct}"
    if as_json:
        click.echo(json.dumps(res, ensure_ascii=False, indent=2))
    elif res.get("status") == "succeeded":
        click.echo(f"[succeeded] {ft.slug} op={res['op']}")
        for f in res.get("files", []):
            click.echo(f"  {f}")
        if res.get("result", {}).get("text") and not res.get("files"):
            click.echo(res["result"]["text"])
    else:
        click.echo("실패: " + str(res.get("detail")), err=True)
    if res.get("status") != "succeeded":
        raise SystemExit(1)



if __name__ == "__main__":
    main()
