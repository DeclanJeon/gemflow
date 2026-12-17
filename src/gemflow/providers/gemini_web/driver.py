"""Gemini web (gemini.google.com) generation through a headed system-Chrome session.

Flow per request: new chat -> pick tool (음악/이미지/동영상 만들기) -> optional uploads ->
type prompt -> submit -> wait for the new model-response to carry a download button or a
state message -> download the original file(s) -> keep the response text (lyrics etc.).
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path

from gemflow.config import Settings
from gemflow.domain import (
    AuthRequired,
    GenRequest,
    Outcome,
    Success,
    Transient,
    UiDrift,
    Unsupported,
)
from gemflow.providers.gemini_web import browser
from gemflow.providers.gemini_web.state import classify, config

def _prompt_text(req: GenRequest) -> str:
    extra = []
    if req.kind == "image" and req.aspect:
        extra.append(f"화면 비율 {req.aspect}")  # video aspect/duration are set via the tool's chips
    if req.kind == "music" and req.clip:
        extra.append("30초 길이의 짧은 클립")
    if req.kind == "image" and req.count > 1:
        extra.append(f"{req.count}장")
    return req.prompt + (f"\n\n({', '.join(extra)})" if extra else "")


class GeminiWebProvider:
    name = "gemini_web"
    billing = "subscription"

    def __init__(self, settings: Settings, headless: bool = False) -> None:
        self.settings = settings
        self.headless = headless

    def unsupported_reason(self, req: GenRequest) -> str | None:
        if req.kind == "image":
            flow_only = [n for n, on in (("--transparent", req.transparent), ("--project", req.project),
                                         ("--character", req.characters), ("--thinking", req.thinking),
                                         ("--pro", req.pro), ("--model", req.model)) if on]
            if flow_only:
                return f"Gemini 웹 이미지는 Flow 전용 옵션을 지원하지 않음: {', '.join(flow_only)}"
            if any(re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", r)
                   and not Path(r).is_file() for r in req.refs):
                return "Gemini 웹 이미지는 Flow 미디어 UUID 참조를 지원하지 않음"
        if req.kind == "music" and req.model:
            return "Gemini 웹은 음악 모델 직접 선택을 지원하지 않음"
        if req.kind == "video" and req.duration is not None and str(req.duration) not in config()["video_ui"]["durations"]:
            return f"Gemini 웹 영상 길이는 {', '.join(config()['video_ui']['durations'])}초만 선택 가능"
        return None

    def estimate(self, req: GenRequest):
        return None

    def generate(self, req: GenRequest, account: str | None, out_dir: Path) -> Outcome:
        account = account or (self.settings.accounts[0] if self.settings.accounts else None)
        if not account:
            return Unsupported("계정이 없습니다 — gemflow auth import|login --account NAME")
        if not (browser.profile_dir(account) / "Default").exists():
            return AuthRequired(f"Gemini 웹 프로필 없음 — `gemflow auth login --account {account}` "
                                f"또는 `gemflow auth import --account {account}`")
        try:
            with browser.profile_lock(account, wait_s=600):
                self._pace(account)
                return self._run(req, account, out_dir)
        except browser.ProfileBusy as e:
            return Unsupported(str(e))
        except Exception as e:  # noqa: BLE001 - browser failures classify as drift (stop, don't fall through)
            return UiDrift(f"Gemini 웹 자동화 실패: {type(e).__name__}: {str(e)[:300]}")

    # ------------------------------------------------------------------
    def _pace(self, account: str) -> None:
        lo, hi = self.settings.submit_jitter_s
        browser.pace(account, lo, hi)

    def _run(self, req: GenRequest, account: str, out_dir: Path) -> Outcome:
        from playwright.sync_api import sync_playwright

        ui = config()["ui"]
        out_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw, browser.watchdog(account, hard_limit_s(req.kind)):
            ctx = browser.launch(pw, account, headless=self.headless)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(ui["url"], wait_until="domcontentloaded", timeout=60_000)
                editor = page.locator(ui["prompt_input"]).first
                try:
                    editor.wait_for(state="visible", timeout=30_000)
                except Exception:  # noqa: BLE001
                    main = page.locator("main")
                    txt = main.first.inner_text()[:3000] if main.count() else ""
                    st = classify(txt, page.url, _now())
                    return st or UiDrift("Gemini 입력창을 찾지 못함")
                time.sleep(browser.jitter(1500))
                prev_mode = self._set_mode(page, self.settings.gemini_web_mode)
                try:
                    return self._generate_in_page(page, editor, req, account, out_dir)
                finally:
                    if prev_mode:
                        self._restore_mode(page, prev_mode)
            finally:
                ctx.close()

    def _generate_in_page(self, page, editor, req: GenRequest, account: str, out_dir: Path) -> Outcome:
        cfg = config()
        ui, tools, dl = cfg["ui"], cfg["tools"], cfg["download"]
        self._choose_tool(page, ui["tools_button"], tools[req.kind])
        self._dismiss_onboarding(page, req.kind)
        if req.kind == "video":
            self._video_options(page, req)
        for ref in req.refs:
            self._upload(page, ui, Path(ref))
        editor.click()
        time.sleep(browser.jitter(400))
        editor.fill(_prompt_text(req))
        time.sleep(browser.jitter(800))
        before = page.locator(ui["response"]).count()
        page.keyboard.press("Enter")
        browser.mark_submit(account)
        return self._await_result(page, req, ui, dl, before, out_dir, cfg["timeouts_s"][req.kind])

    def _set_mode(self, page, wanted: str) -> str | None:
        """Select ``wanted`` in the model-mode menu. Returns the previous mode's keyword (for restoring) or None."""
        if not wanted:
            return None
        m = config()["mode"]
        btn = page.locator(m["button"]).first
        current = btn.inner_text().strip()
        if current.startswith(wanted) or wanted in current:
            return None
        previous = current.split()[0] if current else None
        btn.click()
        page.get_by_role(m["item_role"], name=re.compile(re.escape(wanted))).first.click()
        time.sleep(browser.jitter(900))
        return previous

    def _restore_mode(self, page, previous: str) -> None:
        try:
            m = config()["mode"]
            page.locator(m["button"]).first.click()
            page.get_by_role(m["item_role"], name=re.compile(re.escape(previous))).first.click()
            time.sleep(browser.jitter(600))
        except Exception:  # noqa: BLE001 - best effort: never turn a finished generation into a failure
            pass

    def _choose_tool(self, page, tools_button: str, item: str) -> None:
        page.get_by_role("button", name=tools_button).first.click()
        # the menu renders asynchronously: wait for the entry (either role) instead of counting once
        entry = page.get_by_role("menuitemcheckbox", name=item).or_(page.get_by_role("menuitem", name=item)).first
        entry.wait_for(state="visible", timeout=15_000)
        time.sleep(browser.jitter(600))
        entry.click()
        time.sleep(browser.jitter(900))

    def _dismiss_onboarding(self, page, kind: str) -> None:
        if kind != "video":  # only the video tool shows this dialog; elsewhere the label could be an unrelated promo
            return
        btn = page.locator("[role='dialog']").get_by_role("button", name=config()["video_ui"]["onboarding_button"])
        try:
            btn.first.wait_for(state="visible", timeout=3_000)
        except Exception:  # noqa: BLE001 - no dialog this time
            return
        btn.first.click()
        time.sleep(browser.jitter(1200))

    def _video_options(self, page, req: GenRequest) -> None:
        v = config()["video_ui"]
        for chip, items, key in ((v["duration_chip"], v["durations"], str(req.duration) if req.duration else None),
                                 (v["aspect_chip"], v["aspects"], req.aspect)):
            if key is None:
                continue
            page.get_by_role("button", name=re.compile(chip)).first.click()
            entry = page.get_by_role("menuitemradio", name=items[key]).first
            entry.wait_for(state="visible", timeout=10_000)
            time.sleep(browser.jitter(500))
            entry.click()
            time.sleep(browser.jitter(700))

    def _upload(self, page, ui: dict, path: Path) -> None:
        page.get_by_role("button", name=ui["tools_button"]).first.click()
        time.sleep(browser.jitter(700))
        with page.expect_file_chooser(timeout=15_000) as fc:
            page.get_by_role("menuitem", name=ui["upload_item"]).first.click()
        fc.value.set_files(str(path))
        time.sleep(browser.jitter(3000))

    def _await_result(self, page, req, ui, dl, before: int, out_dir: Path, timeout_s: int) -> Outcome:
        deadline = time.monotonic() + timeout_s
        responses = page.locator(ui["response"])
        while time.monotonic() < deadline:
            time.sleep(3)
            if "accounts.google.com" in page.url:
                return AuthRequired("세션 만료")
            if responses.count() <= before:
                st = self._overlay_state(page)
                if st:
                    return st
                continue
            resp = responses.last
            button = _download_button(resp, req.kind, dl)
            if button.count() > 0:
                time.sleep(browser.jitter(2000))
                files = self._download(page, resp, req, dl, out_dir)
                if not files:
                    return UiDrift("다운로드 버튼은 있으나 파일을 받지 못함")
                return Success(files=files, text=_clean(resp.inner_text()), meta={"model": f"gemini-web:{req.kind}"})
            text = resp.inner_text()
            if _done(resp) and (st := classify(text, page.url, _now()) or self._overlay_state(page)):
                return st
            if _done(resp) and text.strip() and not _generating(text):
                # finished with text only: Gemini declined or answered without generating
                st = classify(text, page.url, _now())
                return st or UiDrift(f"생성 결과 없이 응답이 끝남: {text.strip()[:200]}")
        return timeout_outcome(timeout_s)

    def _overlay_state(self, page) -> Outcome | None:
        try:
            txt = page.evaluate(
                "() => [...document.querySelectorAll('.cdk-overlay-container, mat-snack-bar-container,"
                " [role=alert], [role=dialog]')].map(e=>e.innerText).join('\\n')")
        except Exception:  # noqa: BLE001
            return None
        return classify(txt, page.url, _now()) if txt.strip() else None

    def _download(self, page, resp, req, dl, out_dir: Path) -> list[Path]:
        files: list[Path] = []
        buttons = _download_button(resp, req.kind, dl)
        n = buttons.count() if req.kind == "image" else 1
        for i in range(n):
            with page.expect_download(timeout=180_000) as di:
                buttons.nth(i).click()
                if req.kind == "music":
                    time.sleep(browser.jitter(1200))
                    page.get_by_role("menuitem", name=dl["music_menu_item"]).first.click()
            d = di.value
            if bad := check_download(req.kind, d.suggested_filename):
                raise RuntimeError(bad)
            dest = out_dir / f"gemini_{i}_{d.suggested_filename}"
            d.save_as(dest)
            files.append(dest)
            time.sleep(browser.jitter(1200))
        return files


def hard_limit_s(kind: str) -> int:
    """Absolute cap for one generation: the kind's own wait plus time for setup and download."""
    return int(config()["timeouts_s"][kind]) + 300


def _now() -> datetime:
    return datetime.now().astimezone()


def _clean(text: str) -> str:
    t = text.strip()
    return t.removeprefix("Gemini의 응답").strip()


_EXT = {"music": {".mp3", ".wav", ".m4a"}, "image": {".png", ".jpg", ".jpeg", ".webp"}, "video": {".mp4", ".mov", ".webm"}}


def check_download(kind: str, filename: str) -> str | None:
    """None if the downloaded file looks like ``kind``; else a reason (wrong button was clicked)."""
    ext = Path(filename).suffix.lower()
    if ext in _EXT[kind]:
        return None
    return f"{kind} 대신 다른 파일이 받아짐: {filename} (기대 확장자: {', '.join(sorted(_EXT[kind]))})"


def timeout_outcome(timeout_s: int) -> Transient:
    # Do not resubmit: the first generation may still be running and would spend quota twice.
    return Transient(f"{timeout_s}초 안에 결과가 나오지 않음 (생성이 계속 진행 중일 수 있어 재시도하지 않음)",
                     retryable=False)


def _download_button(resp, kind: str, dl: dict):
    if kind == "video":
        # a real video response has a <video>; the audio-track and image buttons must not match
        if resp.locator("video").count() == 0 or resp.get_by_role("button", name=dl["music"]).count() > 0:
            return resp.get_by_role("button", name="__none__")
        return resp.get_by_role("button", name=re.compile(dl["video_pattern"], re.I))
    return resp.get_by_role("button", name=dl[kind])


def _done(resp) -> bool:
    # the response footer (copy / more options) appears once streaming has finished
    try:
        return resp.get_by_role("button", name=config()["ui"]["done_marker"]).count() > 0
    except Exception:  # noqa: BLE001
        return False


def _generating(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in ("생성 중", "만드는 중", "generating", "creating"))
