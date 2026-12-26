"""Gemini web (gemini.google.com) generation through a headed system-Chrome session.

Default surface = the Gemini Agent (``/agent``, ``settings.gemini_web_surface == "agent"``): one persistent thread,
optional uploads via "+", the request is written in plain language, and the new media card is downloaded.
Legacy surface = ``"chat"``: new chat -> pick tool (음악/이미지/동영상 만들기) -> optional uploads -> type prompt ->
submit -> wait for the new model-response to carry a download button or a state message -> download the original
file(s) -> keep the response text (lyrics etc.).
"""

from __future__ import annotations

import hashlib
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
            unsupported = [n for n, on in (("--transparent", req.transparent), ("--project", req.project),
                                           ("--character", req.characters), ("--thinking", req.thinking),
                                           ("--pro", req.pro), ("--model", req.model)) if on]
            if unsupported:
                return f"Gemini 웹 이미지는 이 옵션을 지원하지 않음: {', '.join(unsupported)}"
            if missing := [r for r in req.refs if not Path(r).is_file()]:
                return f"Gemini 웹 이미지 참조는 로컬 파일만 가능: {missing[0]}"
        if req.kind == "video" and req.model:
            return "Gemini 웹은 영상 모델 직접 선택을 지원하지 않음"
        if req.kind == "video" and req.project:
            return "Gemini 웹 영상은 --project 격리를 지원하지 않음"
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
        if self.settings.gemini_web_surface == "agent":
            return self._run_agent(req, account, out_dir)
        return self._run_chat(req, account, out_dir)

    # ---- agent surface (default) ---------------------------------------------------------------------------
    def _run_agent(self, req: GenRequest, account: str, out_dir: Path) -> Outcome:
        from playwright.sync_api import sync_playwright

        ag = config()["agent"]
        out_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw, browser.watchdog(account, hard_limit_s(req.kind, req.count)):
            ctx = browser.launch(pw, account, headless=self.headless)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(ag["url"], wait_until="domcontentloaded", timeout=60_000)
                editor = page.locator(ag["prompt_input"]).first
                try:
                    editor.wait_for(state="visible", timeout=45_000)
                except Exception:  # noqa: BLE001
                    body = page.locator("body")
                    txt = body.first.inner_text()[:3000] if body.count() else ""
                    st = classify(txt, page.url, _now())
                    return st or UiDrift("Gemini 에이전트 입력창을 찾지 못함 (/agent 접근 불가 또는 UI 변경)")
                time.sleep(browser.jitter(2500))  # the long thread renders after the composer
                for ref in req.refs:
                    self._agent_upload(page, ag, Path(ref))
                before = _AgentCounts.read(page, ag)
                if req.kind == "image":
                    before.seen = frozenset(_image_srcs(page.locator(ag["image"]), range(before.images)))
                editor.click()
                time.sleep(browser.jitter(400))
                editor.fill(_agent_prompt(req))
                time.sleep(browser.jitter(800))
                if not self._agent_submit(page, ag, editor):
                    return UiDrift("에이전트 입력창에서 메시지가 전송되지 않음 (전송 버튼/Enter 모두 실패)")
                browser.mark_submit(account)
                return self._agent_await(page, req, ag, before, out_dir, wait_limit_s(req.kind, req.count))
            finally:
                ctx.close()

    @staticmethod
    def _agent_submit(page, ag: dict, editor) -> bool:
        """Send the typed message: Enter first, then the send button. The agent keeps unsent text as a draft, so a
        silent non-send would leave the thread waiting forever; success = the composer got emptied."""
        def sent(wait_s: float) -> bool:
            end = time.monotonic() + wait_s
            while time.monotonic() < end:
                try:
                    if not editor.inner_text().strip():
                        return True
                except Exception:  # noqa: BLE001 - composer re-rendered after the send
                    return True
                time.sleep(0.5)
            return False

        page.keyboard.press("Enter")
        if sent(6):
            return True
        send = page.get_by_role("button", name=ag["send_button"]).first
        if send.count() and send.is_enabled():
            send.click()
            return sent(8)
        return False

    def _agent_upload(self, page, ag: dict, path: Path) -> None:
        """Attach a local file: paste it into the composer (copy/paste), file chooser only as a fallback."""
        tiles = page.locator(ag["attachment"])
        n = tiles.count()
        if browser.paste_files(page, ag["prompt_input"], [path]) and self._wait_count(tiles, n + 1, 25):
            time.sleep(browser.jitter(1500))
            return
        page.get_by_role("button", name=ag["plus_button"]).first.click()
        time.sleep(browser.jitter(700))
        with page.expect_file_chooser(timeout=15_000) as fc:
            page.get_by_role("menuitem", name=ag["upload_item"]).first.click()
        fc.value.set_files(str(path))
        if not self._wait_count(tiles, n + 1, 25):
            raise RuntimeError(f"파일 첨부 실패: {path.name}")
        time.sleep(browser.jitter(1500))

    @staticmethod
    def _wait_count(locator, want: int, timeout_s: float) -> bool:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            if locator.count() >= want:
                return True
            time.sleep(0.5)
        return False

    def _agent_await(self, page, req: GenRequest, ag: dict, before: "_AgentCounts", out_dir: Path,
                     timeout_s: int) -> Outcome:
        deadline = time.monotonic() + timeout_s
        last_drawn = 0
        last_text, last_change = "", time.monotonic()
        while time.monotonic() < deadline:
            time.sleep(4)
            if "accounts.google.com" in page.url:
                return AuthRequired("세션 만료")
            now = _AgentCounts.read(page, ag)
            if now.ready(req.kind, before, req.count):
                time.sleep(browser.jitter(2500))  # let a multi-image answer finish rendering
                return self._agent_collect(page, req, ag, before, _AgentCounts.read(page, ag), out_dir)
            # an agent that stops short of the requested count: keep what it drew once nothing moves any more
            drawn = now.images - before.images if req.kind == "image" else 0
            if drawn != last_drawn:
                last_drawn, last_change = drawn, time.monotonic()
            elif drawn > 0 and time.monotonic() - last_change > ag["settle_s"]:
                return self._agent_collect(page, req, ag, before, now, out_dir)
            text = _agent_new_text(page, ag, before)
            if text != last_text:
                last_text, last_change = text, time.monotonic()
                if st := classify(text, page.url, _now()):
                    if not isinstance(st, Transient):  # transient phrases may precede a retry inside the agent
                        return st
            elif time.monotonic() - last_change > ag["settle_s"] and text.strip():
                st = classify(text, page.url, _now()) or self._overlay_state(page)
                return st or UiDrift(f"에이전트가 결과 없이 응답을 끝냄: {_trim(text)}")
            elif (st := self._overlay_state(page)):
                return st
        return timeout_outcome(timeout_s)

    def _agent_collect(self, page, req: GenRequest, ag: dict, before: "_AgentCounts", now: "_AgentCounts",
                       out_dir: Path) -> Outcome:
        text = _agent_text(page, ag, before)  # read first: saving images reloads the thread
        files = self._agent_download(page, req, ag, before, now, out_dir)
        if not files:
            return UiDrift("에이전트 결과 카드는 있으나 파일을 받지 못함")
        return Success(files=files, text=text, meta={"model": f"gemini-agent:{req.kind}"})

    def _reload_thread(self, page, images, drawn: int, seen: frozenset, timeout_s: float = 60) -> int:
        """Reload and wait until the last ``drawn`` pictures are ones that were not there before the request.

        In the session that drew them, pictures open an inline sketch viewer; after a reload they open the viewer
        with the per-picture download menu. A reloaded thread only holds its latest turns, so it can show fewer
        pictures than before: new ones are told apart by address, never by the total."""
        page.reload(wait_until="domcontentloaded", timeout=60_000)
        end, previous = time.monotonic() + timeout_s, -1
        while time.monotonic() < end:
            time.sleep(browser.jitter(2500))  # a long thread renders in steps
            total = images.count()
            if total == previous and total >= drawn:
                srcs = _image_srcs(images, range(total - drawn, total))
                if all(srcs) and not seen.intersection(srcs):
                    return total
            previous = total
        raise RuntimeError(f"새로고침한 에이전트 스레드에서 새 이미지 {drawn}장을 확인하지 못함")

    def _agent_download(self, page, req: GenRequest, ag: dict, before: "_AgentCounts", now: "_AgentCounts",
                        out_dir: Path) -> list[Path]:
        files: list[Path] = []
        if req.kind == "image":
            # The card's own "옵션 더보기" menu downloads the first picture whichever card it sits on, so each
            # picture is opened in the viewer and saved from there.
            images = page.locator(ag["image"])
            viewer = page.locator(ag["viewer"])
            drawn = now.images - before.images
            total = self._reload_thread(page, images, drawn, before.seen)
            for k in range(drawn):
                for attempt in (1, 2, 3):
                    box = images.nth(total - drawn + k)
                    box.scroll_into_view_if_needed()
                    box.click()
                    try:
                        viewer.locator(ag["viewer_more"]).first.wait_for(state="visible", timeout=20_000)
                        break
                    except Exception:  # the viewer sometimes does not open: start again from a fresh thread
                        if attempt == 3:
                            raise
                        total = self._reload_thread(page, images, drawn, before.seen)
                time.sleep(browser.jitter(700))
                with page.expect_download(timeout=180_000) as di:
                    viewer.locator(ag["viewer_more"]).first.click()
                    page.get_by_role("menuitem", name=ag["image_download_item"]).locator("visible=true").first.click()
                files.append(self._save(di.value, req.kind, out_dir, len(files)))
                time.sleep(browser.jitter(700))
                viewer.locator(ag["viewer_close"]).first.click()
                time.sleep(browser.jitter(1200))
            if len({hashlib.sha256(f.read_bytes()).digest() for f in files}) < len(files):
                raise RuntimeError("서로 다른 결과에서 같은 이미지가 저장됨 (Gemini 다운로드 UI 변경?)")
            return files
        label = ag["video_download"] if req.kind == "video" else ag["music_download"]
        card = page.locator(ag["card"]).filter(has=page.get_by_role("button", name=label)).last
        card.scroll_into_view_if_needed()
        box = card.bounding_box()
        if box:  # the player overlay swallows a plain hover; moving over the card makes the buttons clickable
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            time.sleep(browser.jitter(700))
        with page.expect_download(timeout=180_000) as di:
            card.get_by_role("button", name=label).first.click()
            if req.kind == "music":
                time.sleep(browser.jitter(1200))
                page.get_by_role("menuitem", name=ag["music_menu_item"]).first.click()
        files.append(self._save(di.value, req.kind, out_dir, 0))
        return files

    @staticmethod
    def _save(download, kind: str, out_dir: Path, i: int) -> Path:
        if bad := check_download(kind, download.suggested_filename):
            raise RuntimeError(bad)
        dest = out_dir / f"gemini_{i}_{download.suggested_filename}"
        download.save_as(dest)
        return dest

    # ---- chat surface (legacy) -----------------------------------------------------------------------------
    def _run_chat(self, req: GenRequest, account: str, out_dir: Path) -> Outcome:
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
        """Attach a local file by pasting it into the prompt box; file chooser only as a fallback."""
        if browser.paste_files(page, ui["prompt_input"], [path]):
            time.sleep(browser.jitter(3000))
            return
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


def wait_limit_s(kind: str, count: int = 1) -> int:
    """How long to wait for results. Images are drawn one after another, so a batch above four gets extra time."""
    return int(config()["timeouts_s"][kind]) + (60 * max(0, count - 4) if kind == "image" else 0)


def hard_limit_s(kind: str, count: int = 1) -> int:
    """Absolute cap for one generation: the kind's own wait plus time for setup and download."""
    return wait_limit_s(kind, count) + 300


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


class _AgentCounts:
    """How many turns / media cards the agent thread had at a moment (the thread only ever grows)."""

    def __init__(self, turns: int, cards: int, images: int, videos: int, tracks: int,
                 seen: frozenset = frozenset()) -> None:
        self.turns, self.cards, self.images, self.videos, self.tracks = turns, cards, images, videos, tracks
        self.seen = seen  # image addresses on the page at that moment (only recorded before a request)

    @classmethod
    def read(cls, page, ag: dict) -> "_AgentCounts":
        card = page.locator(ag["card"])
        return cls(page.locator(ag["turn"]).count(), card.count(), page.locator(ag["image"]).count(),
                   page.get_by_role("button", name=ag["video_download"]).count(),
                   page.get_by_role("button", name=ag["music_download"]).count())

    def ready(self, kind: str, before: "_AgentCounts", count: int = 1) -> bool:
        if kind == "image":
            return self.images >= before.images + count
        if kind == "video":
            return self.videos > before.videos
        return self.tracks > before.tracks


def _image_srcs(images, indexes) -> list[str]:
    return [images.nth(i).locator("img").first.get_attribute("src") or "" for i in indexes]


def _agent_prompt(req: GenRequest) -> str:
    extra = []
    if req.kind == "image" and req.aspect:
        extra.append(f"화면 비율 {req.aspect}")
    if req.kind == "image" and req.count > 1:
        extra.append(f"{req.count}장을 각각 별도의 이미지로 생성, 장면이 번호로 나뉘어 있으면 장면마다 1장")
    if req.kind == "video":
        if req.duration:
            extra.append(f"{req.duration}초 길이")
        if req.aspect:
            extra.append(f"화면 비율 {req.aspect}")
    if req.kind == "music" and req.clip:
        extra.append("30초 길이의 짧은 클립")
    if req.refs:
        extra.append("첨부한 파일을 참조")
    head = config()["agent_prompt"][req.kind]
    return f"{head}\n\n{req.prompt}" + (f"\n\n({', '.join(extra)})" if extra else "")


def _agent_new_text(page, ag: dict, before: "_AgentCounts") -> str:
    """Text of the assistant turns added since submit. The agent also echoes internal sub-agent chatter here."""
    turns = page.locator(ag["turn"])
    n = turns.count()
    return "\n".join(turns.nth(i).inner_text() for i in range(before.turns, n))


def _agent_text(page, ag: dict, before: "_AgentCounts") -> str:
    """The agent's own sentence about the result (first real sentence; icon names, buttons and tags skipped)."""
    return _pick_sentence(_agent_new_text(page, ag, before))


_UI_NOISE = {"reply", "more_horiz", "download", "volume_up", "play_arrow", "pause", "arrow_downward", "수정", "plus", "mic"}


def _pick_sentence(text: str) -> str:
    for line in text.splitlines():
        t = line.strip()
        if len(t) >= 8 and t not in _UI_NOISE and not t.startswith("<") and not re.fullmatch(r"[\d:/ ]+", t):
            return t
    return ""


def _trim(text: str) -> str:
    return text.strip().replace("\n", " ")[:200]
