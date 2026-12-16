"""Generic Google Flow Tools (applet) runner driven through the in-applet ``flow-sdk``.

Flow Tools are browser applets hosted on flow.google.com. Each applet runs inside a sandboxed
``blob:https://*.usercontent.goog`` frame that exposes the ``flow-sdk`` ES module
(``Flow.upload``, ``Flow.generate.image/imageLayers/svgLayers/video/videoExperimental/text``,
``Flow.media.getUrl/getBase64/getLayeredSvg`` ...). ``gflow-cli`` drives the main Flow generator
but not these applets, so gemflow opens the applet in the gflow Chrome profile (held under gflow's
own profile lease) and calls the SDK from inside the applet frame.
"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

FLOW = "https://flow.google.com"
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_VIDEO_EXT = {".mp4", ".mov", ".m4v", ".3gp", ".avi", ".webm", ".mkv"}


@dataclass(frozen=True)
class FlowTool:
    slug: str
    tool_id: str
    name: str
    description: str


#: Flow Tools catalog on flow.google.com (``/about#tools`` + existing Image Extract).
FLOW_TOOLS: dict[str, FlowTool] = {
    "text-overlay": FlowTool("text-overlay", "075ead65-520a-4f5e-88bd-f150caa24dc4",
                             "텍스트 오버레이", "동영상에 애니메이션 텍스트 추가"),
    "video-resizer": FlowTool("video-resizer", "b78766c3-4cd7-4c1e-b597-769d4cfcf37a",
                              "Video Resizer", "동영상 가로세로 비율 조절"),
    "image-editor": FlowTool("image-editor", "1b12bbd4-51d7-4c76-8b62-24ac2473e07e",
                             "Image Editor", "레이어 기반 편집기로 객체 변환·텍스트 추가·크기 조절"),
    "storyboard-studio": FlowTool("storyboard-studio", "79c9d2e6-4ad6-4636-ad05-22022f8a5a74",
                                  "Storyboard Studio", "스크립트 작성·출연진 생성·스토리보드 시각화"),
    "shader-effects": FlowTool("shader-effects", "63ca3af5-0058-4c7f-b104-dfc417db2e22",
                               "Shader Effects", "동영상·이미지에 커스텀 시각 필터 적용"),
    "mockup": FlowTool("mockup", "611fa902-797c-457d-92de-71a3dc714894",
                       "Mockup", "다양한 환경에 이미지 합성"),
    "ribbit": FlowTool("ribbit", "46270263-54a1-46fb-a68c-dae111f650fb",
                       "Ribbit", "비트에 맞춰 재생되는 라이브 동영상 연출"),
    "converge": FlowTool("converge", "f260ed2b-2a14-4ece-a8d3-88b8cf6e660f",
                         "Converge", "스케치 렌더링"),
    "character-xray": FlowTool("character-xray", "32f2b8f8-a1a9-43ed-899f-c0fbff2e9599",
                               "캐릭터 엑스레이", "캐릭터와 배경 스토리 개발"),
    "pixel-bento": FlowTool("pixel-bento", "44b73cc0-ad82-49a6-b118-86c31ec49a71",
                            "pixelBento", "로파이·글리치 등 후처리 효과"),
    "grid-architect": FlowTool("grid-architect", "52da09f1-1da1-4a40-96c6-41d36b3b2392",
                               "Grid Architect", "이미지 그리드 생성·개별 이미지 추출"),
    "scout360": FlowTool("scout360", "2102cb9f-a06e-4590-8a53-aa34bdcb0dff",
                         "Scout360", "이미지에서 360도 환경 캡처"),
    "image-extract": FlowTool("image-extract", "619edd60-ed09-4302-a567-2acbd7a59006",
                              "Image Extract", "이미지를 배경판 + 투명 레이어로 분리 (Nano Banana 3)"),
}

OP_ALIASES: dict[str, str] = {
    "image": "image",
    "image_layers": "imageLayers", "layers": "imageLayers", "imageLayers": "imageLayers",
    "svg_layers": "svgLayers", "svg": "svgLayers", "svgLayers": "svgLayers",
    "video": "video",
    "video_experimental": "videoExperimental", "videoExperimental": "videoExperimental",
    "text": "text",
}


class FlowToolError(RuntimeError):
    pass


def resolve_tool(key: str) -> FlowTool:
    k = (key or "").strip()
    if k in FLOW_TOOLS:
        return FLOW_TOOLS[k]
    for tool in FLOW_TOOLS.values():
        if tool.tool_id == k or tool.name.lower() == k.lower():
            return tool
    raise FlowToolError(f"알 수 없는 Flow 도구: {key} — `gemflow flow-tool list`로 확인")


def resolve_op(op: str) -> str:
    if op in OP_ALIASES:
        return OP_ALIASES[op]
    raise FlowToolError(f"알 수 없는 flow-sdk 작업: {op} — 사용 가능: {', '.join(sorted(set(OP_ALIASES.values())))}")


def tool_url(project_id: str, tool_id: str) -> str:
    return f"{FLOW}/project/{project_id}/tool/{tool_id}"


class ToolApplet(Protocol):
    def upload(self, b64: str, mime: str, name: str) -> str: ...
    def generate(self, op: str, options: dict) -> dict: ...
    def media_url(self, media_id: str) -> str: ...
    def media_base64(self, media_id: str) -> dict: ...
    def evaluate(self, script: str, arg: Any = None) -> Any: ...


def _is_video(path: str) -> bool:
    return Path(path).suffix.lower() in _VIDEO_EXT


def build_options(
    op: str,
    *,
    prompt: str | None = None,
    args: dict | None = None,
    source_media_id: str | None = None,
    source_is_video: bool = False,
    ref_media_ids: Sequence[str] = (),
) -> dict:
    """Build the flow-sdk options object for ``op``. Explicit ``args`` override mapped values."""
    sdk_op = resolve_op(op)
    opts: dict[str, Any] = {}
    if prompt is not None:
        opts["prompt"] = prompt

    if sdk_op == "imageLayers":
        if source_media_id:
            opts["mediaId"] = source_media_id
    elif sdk_op == "svgLayers":
        if source_media_id:
            opts["baseImageMediaId"] = source_media_id
        if ref_media_ids:
            opts["referenceImageMediaIds"] = list(ref_media_ids)
    elif sdk_op == "image":
        refs = ([source_media_id] if source_media_id else []) + list(ref_media_ids)
        if refs:
            opts["referenceImageMediaIds"] = refs
    elif sdk_op in ("video", "videoExperimental"):
        if source_media_id:
            if source_is_video:
                opts["sourceVideoMediaId"] = source_media_id
            else:
                opts["firstFrameImageMediaId"] = source_media_id
        if ref_media_ids:
            opts["referenceImageMediaIds"] = list(ref_media_ids)
    elif sdk_op == "text":
        if source_media_id or ref_media_ids:
            raise FlowToolError("text 작업에는 source/ref 이미지를 매핑할 수 없음 — --args의 images/videos/audios 사용")

    if args:
        opts.update(args)
    return opts


def _fetch(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r:  # signed flow-content URLs need no cookies
        dest.write_bytes(r.read())
    return dest


def _ext_for(mime: str | None, default: str) -> str:
    if mime:
        ext = mimetypes.guess_extension(mime.split(";")[0].strip())
        if ext:
            return ext
    return default


def _save_media(
    applet: ToolApplet,
    item: dict,
    dest_stem: Path,
    *,
    fetch: Callable[[str, Path], Path] = _fetch,
    default_ext: str = ".bin",
) -> tuple[list[Path], dict]:
    """Download one media item (``{mediaId, base64?, mimeType?}`` or data-URI ``imageUri``)."""
    files: list[Path] = []
    reports: dict[str, Any] = {}
    mime = item.get("mimeType")
    ext = _ext_for(mime, default_ext)
    uid = item.get("mediaId")

    if item.get("base64"):
        dest = dest_stem.with_suffix(ext)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(item["base64"]))
        files.append(dest)
        reports["file"] = str(dest)
    elif item.get("imageUri", "").startswith("data:"):
        header, _, b64 = item["imageUri"].partition(",")
        ext = _ext_for(header[5:].split(";")[0], ext)
        dest = dest_stem.with_suffix(ext)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(b64))
        files.append(dest)
        reports["file"] = str(dest)
    elif uid:
        data = applet.media_base64(uid)
        ext = _ext_for(data.get("mimeType") or mime, ext)
        dest = dest_stem.with_suffix(ext)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(data["base64"]))
        files.append(dest)
        reports["file"] = str(dest)
    elif item.get("url") or item.get("imageUri"):
        url = item.get("url") or item.get("imageUri")
        dest = dest_stem.with_suffix(ext)
        fetch(url, dest)
        files.append(dest)
        reports["file"] = str(dest)

    if uid:
        reports["media_id"] = uid
    if mime:
        reports["mime"] = mime
    return files, reports


def save_outputs(
    applet: ToolApplet,
    result: dict,
    out_dir: Path,
    *,
    stem: str = "output",
    fetch: Callable[[str, Path], Path] = _fetch,
) -> dict:
    """Persist media/text/SVG outputs from a flow-sdk generate result into ``out_dir``."""
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    extra: dict[str, Any] = {}

    if isinstance(result, dict) and result.get("svgCode"):
        svg = folder / f"{stem}.svg"
        svg.write_text(result["svgCode"], encoding="utf-8")
        files.append(svg)
    if isinstance(result, dict) and result.get("text"):
        txt = folder / f"{stem}.txt"
        txt.write_text(result["text"], encoding="utf-8")
        files.append(txt)

    if isinstance(result, dict) and result.get("mediaId"):
        got, rep = _save_media(applet, result, folder / stem, fetch=fetch, default_ext=".bin")
        files += got
        extra.update(rep)
    elif isinstance(result, dict) and (result.get("imageUri") or result.get("url")) and not result.get("layers"):
        got, rep = _save_media(applet, result, folder / stem, fetch=fetch, default_ext=".png")
        files += got
        extra.update(rep)
    if isinstance(result, dict) and isinstance(result.get("layers"), list):
        layer_reports = []
        for i, layer in enumerate(result["layers"]):
            if not isinstance(layer, dict):
                continue
            got, rep = _save_media(applet, layer, folder / f"{stem}_{i:02d}", fetch=fetch,
                                   default_ext=".png")
            files += got
            rep["display_name"] = layer.get("displayName")
            layer_reports.append(rep)
        extra["layers"] = layer_reports

    return {"files": [str(f) for f in files], **extra}


def run_generate(
    applet: ToolApplet,
    tool: FlowTool,
    op: str,
    *,
    prompt: str | None = None,
    args: dict | None = None,
    uploads: Sequence[str] = (),
    source: str | None = None,
    refs: Sequence[str] = (),
    out_dir: str | Path | None = None,
    fetch: Callable[[str, Path], Path] = _fetch,
) -> dict:
    """Upload local inputs, call ``Flow.generate.<op>`` in the applet, and persist outputs."""
    sdk_op = resolve_op(op)

    def _to_media_id(value: str) -> tuple[str, str]:
        if _UUID.match(value):
            return value, ("video/mp4" if _is_video(value) else "image/png")
        p = Path(value).expanduser()
        if not p.is_file():
            raise FlowToolError(f"입력 파일을 찾을 수 없음: {value}")
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        return applet.upload(base64.b64encode(p.read_bytes()).decode(), mime, p.name), mime

    uploaded: list[dict] = []
    for up in uploads:
        if not Path(up).expanduser().is_file():
            raise FlowToolError(f"업로드 파일을 찾을 수 없음: {up}")
        p = Path(up).expanduser()
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        mid = applet.upload(base64.b64encode(p.read_bytes()).decode(), mime, p.name)
        uploaded.append({"file": str(p), "media_id": mid, "mime": mime})

    source_id = None
    source_is_video = False
    if source:
        source_id, source_mime = _to_media_id(source)
        source_is_video = source_mime.startswith("video/")

    ref_ids: list[str] = []
    for r in refs:
        mid, _ = _to_media_id(r)
        ref_ids.append(mid)

    options = build_options(
        op, prompt=prompt, args=args, source_media_id=source_id,
        source_is_video=source_is_video, ref_media_ids=ref_ids,
    )
    result = applet.generate(sdk_op, options)
    out: dict[str, Any] = {
        "status": "succeeded",
        "tool": tool.slug,
        "tool_id": tool.tool_id,
        "op": sdk_op,
        "options": options,
        "result": result,
    }
    if uploaded:
        out["uploads"] = uploaded
    if out_dir is not None:
        stem = f"{tool.slug}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        out.update(save_outputs(applet, result, Path(out_dir), stem=stem, fetch=fetch))
    return out


# ---- real applet session (Playwright, logged-in gflow Chrome profile) ------------------------------------------
_SDK_PROBE = ("async () => { try { const m = await import('flow-sdk'); "
              "return !!(m.Flow && m.Flow.generate) } catch (e) { return false } }")
_UPLOAD = """async ([b64, mime, name]) => { const { Flow } = await import('flow-sdk');
  const r = await Flow.upload({ base64: b64, mimeType: mime, name, isHidden: true }); return r.mediaId }"""
_GENERATE = """async ([op, options]) => { const { Flow } = await import('flow-sdk');
  const fn = Flow.generate && Flow.generate[op];
  if (typeof fn !== 'function') throw new Error('Unknown flow-sdk generate op: ' + op);
  return await fn(options) }"""
_MEDIA_URL = """async (mediaId) => { const { Flow } = await import('flow-sdk');
  const r = await Flow.media.getUrl({ mediaId });
  return typeof r === 'string' ? r : r.url }"""
_MEDIA_B64 = """async (mediaId) => { const { Flow } = await import('flow-sdk');
  const r = await Flow.media.getBase64({ mediaId });
  return { base64: r.base64, mimeType: r.mimeType } }"""


def gflow_profile_dir(profile: str) -> Path:
    """The gflow-cli Chrome profile for ``profile`` (gflow's own path rules)."""
    from gflow_cli import paths as gpaths

    return gpaths.profile_subdir(gpaths.default_home(), profile)


class PlaywrightToolApplet:
    def __init__(self, frame) -> None:
        self.frame = frame

    def evaluate(self, script: str, arg: Any = None) -> Any:
        try:
            return self.frame.evaluate(script, arg)
        except Exception as e:  # noqa: BLE001 - surface Flow's own message
            raise FlowToolError(f"Flow 도구 호출 실패: {str(e).splitlines()[0][:300]}") from e

    def upload(self, b64: str, mime: str, name: str) -> str:
        return self.evaluate(_UPLOAD, [b64, mime, name])

    def generate(self, op: str, options: dict) -> dict:
        return self.evaluate(_GENERATE, [op, options])

    def media_url(self, media_id: str) -> str:
        return self.evaluate(_MEDIA_URL, media_id)

    def media_base64(self, media_id: str) -> dict:
        return self.evaluate(_MEDIA_B64, media_id)


class FlowToolSession:
    """Context manager: open a Flow Tool applet in the gflow Chrome profile and return a ToolApplet."""

    def __init__(self, settings, account: str, project: str, tool: FlowTool, timeout_s: float = 90) -> None:
        self.settings, self.account, self.project, self.tool = settings, account, project, tool
        self.timeout_s = timeout_s
        self._pw = self._ctx = None
        self._lock = None

    def __enter__(self) -> ToolApplet:
        from playwright.sync_api import sync_playwright

        try:
            from gflow_cli.errors import ProfileLockedError
            from gflow_cli.profile_lease import ProfileLease
        except ImportError as e:  # pragma: no cover - gflow-cli is a gemflow dependency
            raise FlowToolError(f"gflow-cli를 불러오지 못함: {e}") from e
        pdir = gflow_profile_dir(self.settings.gflow_profile(self.account))
        if not (pdir / "Default").exists():
            raise FlowToolError(
                f"gflow 프로필 없음: {pdir} — `gemflow auth flow --account {self.account}`로 Flow 로그인")
        self._lock = ProfileLease(pdir)
        try:
            self._lock.__enter__()
        except ProfileLockedError as e:
            self._lock = None
            raise FlowToolError("gflow가 같은 프로필을 사용 중 — 진행 중인 Flow 작업이 끝난 뒤 다시 시도") from e
        try:
            self._pw = sync_playwright().start()
            from gemflow import paths

            self._ctx = self._pw.chromium.launch_persistent_context(
                str(pdir), channel="chrome", headless=False, viewport={"width": 1440, "height": 960},
                accept_downloads=True, ignore_default_args=["--enable-automation"],
                env={**__import__("os").environ, "TMPDIR": str(paths.ensure(paths.data_dir() / "tmp"))},
                args=["--disable-blink-features=AutomationControlled", "--password-store=basic",
                      "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check"])
            self._ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
            page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
            page.goto(tool_url(self.project, self.tool.tool_id), wait_until="domcontentloaded")
            return PlaywrightToolApplet(self._frame(page))
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _frame(self, page):
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            if "accounts.google.com" in page.url:
                raise FlowToolError(f"Flow 로그인 필요 — `gemflow auth login --account {self.account}`")
            try:
                body = page.inner_text("body")
                if "앱을 찾을 수 없음" in body or "App not found" in body:
                    raise FlowToolError(
                        f"'{self.tool.name}' 도구가 프로젝트 {self.project}에 없음 — Flow 웹에서 "
                        f"https://flow.google.com/shared/tool/{self.tool.tool_id} → '프로젝트에서 사용해 보기'로 "
                        "한 번 추가한 뒤 다시 시도하세요")
            except FlowToolError:
                raise
            except Exception:  # noqa: BLE001 - page may still be loading
                pass
            for fr in page.frames:
                if fr.url.startswith("blob:") and "usercontent.goog" in fr.url:
                    try:
                        if fr.evaluate(_SDK_PROBE):
                            return fr
                    except Exception:  # noqa: BLE001 - the applet frame is still booting
                        pass
            page.wait_for_timeout(1000)
        raise FlowToolError(
            f"'{self.tool.name}' 도구 화면을 열지 못함 — 프로젝트 {self.project}에 도구가 설치되어 있는지, "
            "Flow 화면이 바뀌지 않았는지 확인하세요")

    def __exit__(self, *exc) -> bool:
        for closer in (lambda: self._ctx and self._ctx.close(), lambda: self._pw and self._pw.stop()):
            try:
                closer()
            except Exception:  # noqa: BLE001
                pass
        if self._lock is not None:
            try:
                self._lock.__exit__(None, None, None)
            finally:
                self._lock = None
        return False
