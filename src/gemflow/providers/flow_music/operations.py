"""Contract-gated Flow Music advanced operations."""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from gemflow.artifacts import sidecar_path
from gemflow.domain import Success, Transient, UiDrift
from gemflow.providers.flow_music import browser
from gemflow.providers.flow_music.auth import _signed_in
from gemflow.providers.flow_music.state import classify, config

STEM_TRACKS = ("drums", "bass", "other", "vocals")
STEM_EXTS = {".wav", ".mp3", ".m4a", ".zip"}


UUID_RE = re.compile(r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")


def target_song_url(target: str) -> str | None:
    """Normalize a direct Flow Music song URL or UUID; titles intentionally remain unresolved."""
    value = target.strip()
    match = re.search(r"/song/([0-9a-fA-F-]{36})", value)
    if value.startswith("https://www.flowmusic.app/song/") and match:
        return f"https://www.flowmusic.app/song/{match.group(1)}"
    if UUID_RE.match(value):
        return f"https://www.flowmusic.app/song/{value}"
    return None


def write_operation_sidecars(files: list[Path], meta: dict) -> None:
    """Write the same media.json provenance shape used by normal gemflow generation outputs."""
    for path in files:
        payload = {**meta, "provider": "flow_music", "file": path.name,
                   "created_at": datetime.now(UTC).isoformat()}
        sidecar_path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8")


def select_more_options_label(labels: list[str], target: str) -> str:
    """Choose one ``More options for ...`` label by exact title first, then unique substring."""
    needle = target.strip().lower()
    if not needle:
        raise ValueError("target이 비어 있음")
    pairs = [(label, label.removeprefix("More options for ").strip().lower()) for label in labels]
    exact = [label for label, title in pairs if title == needle]
    if len(exact) == 1:
        return exact[0]
    matches = [label for label, title in pairs if needle in title]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError("여러 곡이 target과 일치함 — 더 구체적인 곡 제목 필요: " + ", ".join(matches[:4]))
    raise ValueError("Flow Music에서 target 곡을 찾지 못함 — 곡 제목 일부를 정확히 입력")


def _more_option_labels(page) -> list[str]:
    try:
        values = page.locator('button[aria-label^="More options for"]').evaluate_all(
            "(els) => els.map(e => e.getAttribute('aria-label')).filter(Boolean)")
    except Exception:  # noqa: BLE001 - navigation timing means no song contract yet
        return []
    return [str(x) for x in values]


def wait_for_more_options_label(page, target: str, timeout_s: float = 15.0) -> str:
    """Wait through Flow Music's virtualized song list and select one stable More-options label."""
    deadline = time.monotonic() + timeout_s
    last_error: ValueError | None = None
    while time.monotonic() < deadline:
        labels = _more_option_labels(page)
        try:
            return select_more_options_label(labels, target)
        except ValueError as e:
            last_error = e
            try:
                page.mouse.wheel(0, 700)
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.8)
    raise last_error or ValueError("Flow Music에서 target 곡을 찾지 못함")


VIDEO_TEMPLATES = ("Simple", "Modern", "Player", "Social video", "Music video")
VIDEO_EXTS = {".mp4", ".mov", ".webm"}


def select_video_template(instruction: str) -> str:
    """Map the CLI instruction to one visible template; never silently ignore creative intent."""
    text = instruction.strip().lower()
    exact = [t for t in VIDEO_TEMPLATES if t.lower() == text]
    if exact:
        return exact[0]
    matches = [t for t in VIDEO_TEMPLATES if t.lower() in text]
    if len(matches) == 1:
        return matches[0]
    raise ValueError("music_video instruction은 현재 template 이름이어야 함: " + ", ".join(VIDEO_TEMPLATES))


def _normalized_card_text(text: str) -> str:
    return " ".join((text or "").split())


def template_card_matches(text: str, template: str) -> bool:
    """Match Flow Music template cards without clicking decorative badge/promo text as part of the name."""
    normalized = _normalized_card_text(text)
    if normalized == template:
        return True
    if template == "Music video":
        return normalized in {"Music video", "NEW Music video"}
    if template == "Social video":
        return normalized.endswith("Social video")
    return False


def _open_target_more_menu(page, target: str):
    """Open the target song's More-options menu and return the matched accessible label."""
    direct_url = target_song_url(target)
    page.goto(direct_url or "https://www.flowmusic.app/library/songs", wait_until="domcontentloaded", timeout=60_000)
    time.sleep(5)
    labels = _more_option_labels(page)
    if direct_url:
        if len(labels) != 1:
            if not _signed_in(page):
                from gemflow.domain import AuthRequired

                return None, AuthRequired("Flow Music 로그인 필요")
            return None, UiDrift("직접 곡 페이지에서 More options 계약을 찾지 못함")
        label = labels[0]
    else:
        if not labels and not _signed_in(page):
            from gemflow.domain import AuthRequired

            return None, AuthRequired("Flow Music 로그인 필요")
        try:
            label = wait_for_more_options_label(page, target)
        except ValueError as e:
            return None, UiDrift(str(e))
    page.get_by_role("button", name=label).first.click()
    time.sleep(0.6)
    return label, None


def _visible_stem_tracks(page) -> list[str]:
    tracks = []
    for track in STEM_TRACKS:
        try:
            if page.get_by_role("button", name=re.compile(f"Options for {track} track", re.I)).count() > 0:
                tracks.append(track)
        except Exception:  # noqa: BLE001
            pass
    return tracks


def _download_one_stem(page, track: str, out_dir: Path, index: int) -> Path:
    option_name = re.compile(f"Options for {track} track", re.I)
    with page.expect_download(timeout=120_000) as download_info:
        page.get_by_role("button", name=option_name).first.click()
        time.sleep(0.4)
        page.get_by_role("menuitem", name=re.compile("^Download stem$", re.I)).first.click()
    download = download_info.value
    suffix = Path(download.suggested_filename).suffix.lower() or ".wav"
    if suffix not in STEM_EXTS:
        raise RuntimeError(f"stem 대신 다른 파일이 받아짐: {download.suggested_filename}")
    dest = out_dir / f"flowmusic_stems_{index:02d}_{track}{suffix}"
    download.save_as(dest)
    page.keyboard.press("Escape")
    time.sleep(0.5)
    return dest


def run_stems_operation(provider, req, account: str, out_dir: Path):
    """Split one target song into stems and download the four stem files.

    ``execute=True`` is required before the provider delegates here: clicking Split stems starts the
    server-side split immediately, so this function never retries a timed-out operation.
    """
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    timeout_s = int(config()["timeouts_s"]["music"])
    with sync_playwright() as pw, browser.watchdog(account, timeout_s + 300):
        ctx = browser.launch(pw, account, headless=provider.headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            label, error = _open_target_more_menu(page, req.target)
            if error is not None:
                return error
            split = page.get_by_role("menuitem", name=re.compile("^Split stems$", re.I))
            if split.count() < 1:
                page.keyboard.press("Escape")
                return UiDrift("Flow Music Split stems 메뉴 계약 불일치 — recon 필요")
            split.first.click()
            browser.mark_submit(account)
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                if "accounts.google.com" in page.url:
                    from gemflow.domain import AuthRequired

                    return AuthRequired("Flow Music 세션 만료")
                try:
                    text = page.evaluate(
                        "() => [...document.querySelectorAll('[role=alert],[role=dialog],main')].map(e=>e.innerText).join('\\n')")
                    if state := classify(text, page.url, __import__("datetime").datetime.now().astimezone()):
                        return state
                except Exception:  # noqa: BLE001
                    pass
                if _visible_stem_tracks(page):
                    break
                time.sleep(3)
            tracks = _visible_stem_tracks(page)
            if not tracks:
                return UiDrift(f"{timeout_s}초 안에 stems 준비 상태를 확인하지 못함 — 재시도하면 중복 생성될 수 있음")
            files: list[Path] = []
            errors: list[str] = []
            for index, track in enumerate(STEM_TRACKS):
                if track not in tracks:
                    errors.append(f"{track} stem 없음")
                    continue
                try:
                    files.append(_download_one_stem(page, track, out_dir, index))
                except Exception as e:  # noqa: BLE001 - report partial evidence rather than hiding downloaded files
                    errors.append(f"{track}: {type(e).__name__}: {str(e)[:160]}")
                    try:
                        page.keyboard.press("Escape")
                    except Exception:  # noqa: BLE001
                        pass
            if not files:
                return UiDrift("stems는 준비됐지만 파일을 받지 못함: " + "; ".join(errors))
            meta = {
                "model": "flow-music",
                "operation": "stems",
                "target": req.target,
                "stem_count": len(files),
                "expected_stem_count": len(STEM_TRACKS),
                "partial": len(files) < len(STEM_TRACKS),
                "errors": errors,
            }
            write_operation_sidecars(files, meta)
            return Success(files=files, meta=meta)
        finally:
            ctx.close()


def _save_video_download(download, out_dir: Path) -> Path:
    suffix = Path(download.suggested_filename).suffix.lower() or ".mp4"
    if suffix not in VIDEO_EXTS:
        raise RuntimeError(f"music video 대신 다른 파일이 받아짐: {download.suggested_filename}")
    dest = out_dir / f"flowmusic_music_video{suffix}"
    download.save_as(dest)
    return dest


def run_music_video_operation(provider, req, account: str, out_dir: Path):
    """Create one template-based music video. Template cards are exact-text/click contracts because
    the current Flow Music build does not expose them as buttons or menuitems."""
    import re as _re

    from playwright.sync_api import sync_playwright

    try:
        template = select_video_template(req.instruction)
    except ValueError as e:
        return UiDrift(str(e))
    out_dir.mkdir(parents=True, exist_ok=True)
    timeout_s = int(config()["timeouts_s"]["music"])
    with sync_playwright() as pw, browser.watchdog(account, timeout_s + 300):
        ctx = browser.launch(pw, account, headless=provider.headless)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            files: list[Path] = []
            download_errors: list[str] = []

            def on_download(download) -> None:
                try:
                    files.append(_save_video_download(download, out_dir))
                except Exception as e:  # noqa: BLE001
                    download_errors.append(f"{type(e).__name__}: {str(e)[:160]}")

            page.on("download", on_download)
            label, error = _open_target_more_menu(page, req.target)
            if error is not None:
                return error
            create = page.get_by_role("menuitem", name=_re.compile("^Create video$", _re.I))
            if create.count() < 1:
                page.keyboard.press("Escape")
                return UiDrift("Flow Music Create video 메뉴 계약 불일치 — recon 필요")
            create.first.click()
            time.sleep(1.5)
            cards = page.locator("div.cursor-pointer").filter(has_text=template)
            chosen = None
            for index in range(cards.count()):
                try:
                    if template_card_matches(cards.nth(index).inner_text() or "", template):
                        chosen = cards.nth(index)
                        break
                except Exception:  # noqa: BLE001
                    pass
            if chosen is None:
                page.keyboard.press("Escape")
                return UiDrift(f"Flow Music {template} template 카드 계약 불일치 — 클릭하지 않음")
            chosen.click()
            browser.mark_submit(account)
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                if files:
                    meta = {
                        "model": "flow-music", "operation": "music_video", "target": req.target,
                        "template": template, "download_errors": download_errors,
                    }
                    write_operation_sidecars(files, meta)
                    return Success(files=files, meta=meta)
                try:
                    text = page.evaluate("() => document.body.innerText || ''")
                    if "Failed to generate video" in text:
                        return Transient("Flow Music music video 생성 실패 — 자동 재시도는 중복 생성 가능성이 있어 하지 않음", retryable=False)
                    if state := classify(text, page.url, __import__("datetime").datetime.now().astimezone()):
                        return state
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(5)
            detail = f"{timeout_s}초 안에 music video download/failure 상태를 확인하지 못함 — 재시도하면 중복 생성될 수 있음"
            if download_errors:
                detail += "; " + "; ".join(download_errors)
            return UiDrift(detail)
        finally:
            ctx.close()
