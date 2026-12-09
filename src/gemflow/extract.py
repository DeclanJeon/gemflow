"""Flow 'Image Extract' — split one image into stackable layers with Nano Banana 3.

Flow exposes layer decomposition only inside its Tools (applets). The applet talks to Flow through the in-page
``flow-sdk`` module (``Flow.upload``, ``Flow.generate.imageLayers``, ``Flow.media.getUrl``), so gemflow opens the
Image Extract tool in the logged-in Chrome profile and calls that SDK from inside the applet frame — the same calls
the tool's own Extract button makes — instead of clicking through its canvas UI.

Result: ``00_background.png`` (opaque clean plate) + ``NN_layer.png`` (transparent PNGs at the same canvas size,
back to front), a stacked ``preview.png`` and ``layers.json`` (media ids, alpha report).
"""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import time
import urllib.request
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from gemflow import alpha

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
FLOW = "https://flow.google.com"


class ExtractError(RuntimeError):
    pass


class Applet(Protocol):
    def upload(self, b64: str, mime: str, name: str) -> str: ...

    def decompose(self, media_id: str, prompt: str | None) -> dict: ...

    def url(self, media_id: str) -> str: ...


def tool_url(project_id: str, tool_id: str) -> str:
    return f"{FLOW}/project/{project_id}/tool/{tool_id}?fromViewSource=tools"


def decompose_prompt(prompt: str | None, layers: int | None) -> str | None:
    """None lets Flow decide (its tool's default). A layer count becomes the tool's own instruction wording."""
    if layers is not None and not 2 <= layers <= 8:
        raise ValueError("레이어 수는 2~8")
    if prompt and prompt.strip():
        extra = f" Use exactly {layers} layers in total." if layers else ""
        return prompt.strip() + extra
    if layers:
        return (f"Decompose this image into exactly {layers} separate, stackable layers (back to front), starting with "
                "a clean background plate and transparent PNG foreground objects.")
    return None


def _fetch(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r:  # signed flow-content URLs need no cookies
        dest.write_bytes(r.read())
    return dest


def _preview(files: list[Path], dest: Path) -> Path:
    from PIL import Image

    base = None
    for f in files:
        with Image.open(f) as im:
            layer = im.convert("RGBA")
        if base is None:
            base = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        if layer.size != base.size:
            layer = layer.resize(base.size)
        base.alpha_composite(layer)
    assert base is not None
    base.save(dest)
    return dest


def extract(applet: Applet, image: str | Path, out_dir: Path, prompt: str | None = None, layers: int | None = None,
            fetch: Callable[[str, Path], Path] = _fetch) -> dict:
    src = str(image)
    instruction = decompose_prompt(prompt, layers)
    if _UUID.match(src):
        source_id, stem = src, src[:8]
    else:
        p = Path(src).expanduser()
        if not p.is_file():
            raise ExtractError(f"이미지를 찾을 수 없음: {p}")
        if p.suffix.lower() not in _IMAGE_EXT:
            raise ExtractError(f"이미지 파일만 가능(png/jpg/webp): {p.name}")
        mime = mimetypes.guess_type(p.name)[0] or "image/png"
        source_id = applet.upload(base64.b64encode(p.read_bytes()).decode(), mime, p.name)
        stem = re.sub(r"[^\w.-]+", "_", p.stem)[:40] or "image"
    t0 = time.monotonic()
    res = applet.decompose(source_id, instruction)
    ids = list(res.get("layers") or [])
    if not ids:
        raise ExtractError("레이어가 추출되지 않음 — 다시 시도하거나 --prompt로 나눌 요소를 지정하세요")
    folder = Path(out_dir) / f"{stem}_{datetime.now().strftime('%H%M%S')}"
    files: list[Path] = []
    reports: list[dict] = []
    for i, mid in enumerate(ids):
        dest = folder / (f"{i:02d}_background.png" if i == 0 else f"{i:02d}_layer.png")
        fetch(applet.url(mid), dest)
        files.append(dest)
        reports.append({"file": dest.name, "media_id": mid, "alpha": alpha.report(dest)})
    preview = _preview(files, folder / "preview.png")
    sidecar = folder / "layers.json"
    sidecar.write_text(json.dumps({
        "source": src, "source_media_id": source_id, "prompt": instruction, "workflow_id": res.get("workflowId"),
        "collection_id": res.get("collectionId"), "seconds": round(time.monotonic() - t0, 1), "layers": reports,
        "note": "00 = 배경판(불투명), 이후 = 투명 레이어(뒤→앞). 같은 캔버스 크기라 순서대로 겹치면 원본이 됨.",
    }, ensure_ascii=False, indent=2))
    return {"status": "succeeded", "folder": str(folder), "files": [str(f) for f in files], "preview": str(preview),
            "sidecar": str(sidecar), "source_media_id": source_id, "layers": len(files)}


# ---- the real applet session (Playwright, logged-in Chrome profile) -----------------------------------------------
_SDK_PROBE = "async () => { const m = await import('flow-sdk'); return !!(m.Flow && m.Flow.generate && m.Flow.generate.imageLayers) }"
_UPLOAD = """async ([b64, mime, name]) => { const { Flow } = await import('flow-sdk');
  const r = await Flow.upload({ base64: b64, mimeType: mime, name, isHidden: true }); return r.mediaId }"""
_DECOMPOSE = """async ([mediaId, prompt]) => { const { Flow } = await import('flow-sdk');
  const opts = { mediaId }; if (prompt) opts.prompt = prompt;
  const r = await Flow.generate.imageLayers(opts);
  return { layers: (r.layers || []).map(l => l.mediaId), workflowId: r.workflowId || null, collectionId: r.collectionId || null } }"""
_URL = """async (mediaId) => { const { Flow } = await import('flow-sdk'); const u = await Flow.media.getUrl({ mediaId });
  return typeof u === 'string' ? u : u.url }"""


def gflow_profile_dir(profile: str) -> Path:
    """The gflow-cli Chrome profile for ``profile`` (gflow's own path rules)."""
    from gflow_cli import paths as gpaths

    return gpaths.profile_subdir(gpaths.default_home(), profile)


class AppletSession:
    """Context manager: open Flow's Image Extract tool and return an Applet.

    Uses the **gflow** Chrome profile, held under gflow's own profile lease, so it never runs alongside a gflow
    command on the same profile. Measured 2026-12-10: gemflow's Gemini-web profile copy got Flow's
    "비정상적인 활동이 감지되었습니다" refusal from the applet host, while the gflow profile (the one Flow already
    knows from generations) passed with identical launch flags. This is the one place gemflow imports gflow-cli
    internals (profile path + lease); they are part of the bundled dependency.
    """

    def __init__(self, settings, account: str, timeout_s: float = 90) -> None:
        self.settings, self.account, self.timeout_s = settings, account, timeout_s
        self._pw = self._ctx = None
        self._lock = None

    def __enter__(self) -> Applet:
        from playwright.sync_api import sync_playwright

        try:
            from gflow_cli.errors import ProfileLockedError
            from gflow_cli.profile_lease import ProfileLease
        except ImportError as e:  # pragma: no cover - gflow-cli is a gemflow dependency
            raise ExtractError(f"gflow-cli를 불러오지 못함: {e}") from e
        pdir = gflow_profile_dir(self.settings.gflow_profile(self.account))
        if not (pdir / "Default").exists():
            raise ExtractError(f"gflow 프로필 없음: {pdir} — `gemflow auth flow --account {self.account}`로 Flow 로그인")
        self._lock = ProfileLease(pdir)
        try:
            self._lock.__enter__()
        except ProfileLockedError as e:
            self._lock = None
            raise ExtractError("gflow가 같은 프로필을 사용 중 — 진행 중인 Flow 작업이 끝난 뒤 다시 시도") from e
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
            project = self._project_id(page)
            page.goto(tool_url(project, self.settings.flow_image_extract_tool), wait_until="domcontentloaded")
            return _PlaywrightApplet(self._frame(page))
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _project_id(self, page) -> str:
        if self.settings.flow_tools_project:
            return self.settings.flow_tools_project
        page.goto(FLOW + "/", wait_until="domcontentloaded")
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            if "accounts.google.com" in page.url:
                raise ExtractError(f"Flow 로그인 필요 — `gemflow auth login --account {self.account}`")
            href = page.evaluate("() => { const a = document.querySelector('a[href*=\"/project/\"]'); return a && a.getAttribute('href') }")
            if href and (m := re.search(r"/project/([0-9a-f-]{36})", href)):
                return m.group(1)
            page.wait_for_timeout(1000)
        raise ExtractError("Flow 프로젝트를 찾지 못함 — Flow에서 프로젝트를 하나 만들거나 config.toml에 flow_tools_project 지정")

    def _frame(self, page):
        deadline = time.monotonic() + self.timeout_s
        while time.monotonic() < deadline:
            if "accounts.google.com" in page.url:
                raise ExtractError(f"Flow 로그인 필요 — `gemflow auth login --account {self.account}`")
            for fr in page.frames:
                if fr.url.startswith("blob:") and "usercontent.goog" in fr.url:
                    try:
                        if fr.evaluate(_SDK_PROBE):
                            return fr
                    except Exception:  # noqa: BLE001 - the applet frame is still booting
                        pass
            page.wait_for_timeout(1000)
        raise ExtractError("Image Extract 도구를 열지 못함 — 이 계정에 Nano Banana 3 도구가 아직 안 열렸거나 화면이 바뀜 "
                           "(Flow → 도구 → 템플릿 → Image Extract가 보이는지 확인)")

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


class _PlaywrightApplet:
    def __init__(self, frame) -> None:
        self.frame = frame

    def _call(self, script: str, arg):
        try:
            return self.frame.evaluate(script, arg)
        except Exception as e:  # noqa: BLE001 - surface Flow's own message
            raise ExtractError(f"Flow 도구 호출 실패: {str(e).splitlines()[0][:300]}") from e

    def upload(self, b64: str, mime: str, name: str) -> str:
        return self._call(_UPLOAD, [b64, mime, name])

    def decompose(self, media_id: str, prompt: str | None) -> dict:
        return self._call(_DECOMPOSE, [media_id, prompt])

    def url(self, media_id: str) -> str:
        return self._call(_URL, media_id)
