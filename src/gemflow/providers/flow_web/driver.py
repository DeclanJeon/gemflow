"""Google Flow (flow.google.com) image/video generation through a headed system-Chrome session.

Flow per request (all UI steps are paced by :mod:`gemflow.human`):
open the reused project -> type ``/`` and pick the direct command (``/image``, ``/video``, ``/animate``) -> set
aspect / model / length / count in the settings popover -> paste reference files (copy & paste, as a person would)
-> type the prompt -> press the generate arrow -> wait for the new tiles -> download them with the tile button.

When Flow refuses (unusual-activity block, UI drift, login, timeout...) the router continues on the next provider
(the Gemini agent) for images and videos.
"""

from __future__ import annotations

import random
import re
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from gemflow import flow_projects, human, paths
from gemflow.config import Settings
from gemflow.domain import (
    is_plain_batch,
    AuthRequired,
    GenRequest,
    Outcome,
    Success,
    Transient,
    UiDrift,
    Unsupported,
)
from gemflow.providers.flow_web.state import classify, config
from gemflow.providers.gemini_web import browser

_EXT = {"image": {".png", ".jpg", ".jpeg", ".webp"}, "video": {".mp4", ".mov", ".webm"}}
PACE_NAME = "flow-{account}"

# One entry per tile: the media id (images) or thumbnail URL (videos) identifies it; a tile that is still rendering
# has no thumbnail yet, shows a "NN%" label, or does not have its download button yet (a finished video's
# thumbnail can be swapped and its buttons attached a moment after the first poster appears).
_KEY_JS = """(t, media) => {
  const img = t.querySelector('img');
  const id = t.querySelector(media);
  return (id && id.getAttribute('data-media-id')) || (img && img.src ? img.src.split('?')[0] : '');
}"""
_TILES_JS = """(cfg) => [...document.querySelectorAll(cfg.tile)].map(t => {
  const key = (%s)(t, cfg.media);
  return {key, video: !!t.querySelector('flow-video-tile'), label: t.getAttribute('aria-label') || '',
          ready: !!key && !/^\\d+%%$/m.test((t.innerText || '').trim())
                 && [...t.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === cfg.download)};
})""" % _KEY_JS
_TAG_JS = """(cfg) => {
  document.querySelectorAll('[data-gf-target]').forEach(e => e.removeAttribute('data-gf-target'));
  const k = %s;
  for (const t of document.querySelectorAll(cfg.tile)) {
    if (k(t, cfg.media) === cfg.key) { t.setAttribute('data-gf-target', '1'); return true; }
  }
  return false;
}""" % _KEY_JS


def resolve_model(kind: str, req_model: str | None, pro: bool, settings: Settings) -> str | None:
    """Dropdown label for the request, or None when the alias is unknown."""
    cfg = config()
    table = cfg["models"][kind]
    if kind == "image" and pro:
        return table["nano-pro"]
    name = (req_model or (settings.flow_image_model if kind == "image" else settings.flow_video_model) or "").strip()
    if not name:
        return cfg["models"][f"{kind}_default"]
    labels = set(table.values())
    if name in labels:
        return name
    return table.get(name.lower())


def project_file(account: str) -> Path:
    return flow_projects.legacy_project_file(account)


def uses_agent(req: GenRequest, settings: Settings) -> bool:
    """Several pictures go to the Flow agent only when switched on; otherwise ``/image`` draws up to four."""
    return settings.flow_agent_fallback and is_plain_batch(req)


def _agent_request(req: GenRequest) -> str:
    """One line (Enter would send early): how many, which ratio, one picture per numbered scene."""
    ratio = f", 화면 비율 {req.aspect}" if req.aspect else ""
    refs = ", 첨부한 파일을 참조" if req.refs else ""
    return (f"다음 요청대로 이미지를 정확히 {req.count}장, 각각 별도의 이미지로 생성해줘(장면이 번호로 나뉘어 있으면 "
            f"장면마다 1장{ratio}{refs}): " + " ".join(req.prompt.split()))


AGENT_STALL_S = 90  # the agent may draw one after another: this long without a new picture means it stopped


class FlowWebProvider:
    name = "flow"
    billing = "subscription"

    def __init__(self, settings: Settings, headless: bool = False, rng: random.Random | None = None,
                 sleep=time.sleep) -> None:
        self.settings = settings
        self.headless = headless
        self.rng = rng or random.Random()
        self.sleep = sleep

    # ---- capability checks -------------------------------------------------------------------------------
    def unsupported_reason(self, req: GenRequest) -> str | None:
        cfg = config()
        if req.kind not in ("image", "video"):
            return "Flow는 음악을 만들지 않음"
        if (bad := [n for n, on in (("--transparent", req.transparent),
                                    ("--character", req.characters)) if on]):
            return f"Flow 웹 경로는 이 옵션을 지원하지 않음: {', '.join(bad)}"
        if req.kind == "image" and req.count > 4 and not uses_agent(req, self.settings):
            return "Flow /image는 한 번에 4장까지"
        if req.project:
            try:
                flow_projects.normalize_project_key(req.project)
            except ValueError as e:
                return str(e)
        if missing := [r for r in req.refs if not Path(r).is_file()]:
            return f"Flow 참조는 로컬 파일만 가능: {missing[0]}"
        label = resolve_model(req.kind, req.model, req.pro, self.settings)
        if label is None:
            return f"알 수 없는 Flow 모델: {req.model}"
        if req.kind == "image":
            if req.aspect and req.aspect not in cfg["image"]["aspects"]:
                return f"Flow 이미지 비율 미지원: {req.aspect}"
            if req.thinking and ("Lite" in label or "Pro" in label):
                return f"{label}은 생각 수준을 지원하지 않음"
        else:
            if req.aspect and req.aspect not in cfg["video"]["aspects"]:
                return f"Flow 영상 비율 미지원: {req.aspect}"
            if req.duration is not None:
                if label.startswith("Veo"):
                    if req.duration not in cfg["video"]["veo_durations"]:
                        return f"{label} 길이는 {cfg['video']['veo_durations']}초만 가능"
                else:
                    lo, hi = cfg["video"]["omni_durations"]
                    if not lo <= req.duration <= hi:
                        return f"{label} 길이는 {lo}~{hi}초만 가능"
        return None

    def estimate(self, req: GenRequest):
        return None

    # ---- entry point -------------------------------------------------------------------------------------
    def generate(self, req: GenRequest, account: str | None, out_dir: Path) -> Outcome:
        account = account or (self.settings.accounts[0] if self.settings.accounts else None)
        if not account:
            return Unsupported("계정이 없습니다 — gemflow auth login --account NAME")
        if not (browser.profile_dir(account) / "Default").exists():
            return AuthRequired(f"프로필 없음 — `gemflow auth login --account {account}`")
        name = PACE_NAME.format(account=account)
        if human.recent_count(name) >= self.settings.flow_max_per_hour:
            return Unsupported(f"Flow 시간당 자체 제한({self.settings.flow_max_per_hour}건) 도달 — 사람 같은 속도 유지")
        try:
            with browser.profile_lock(account, wait_s=600):
                human.wait_for_slot(name, self.rng, sleep=self.sleep)
                return self._run(req, account, out_dir, name)
        except browser.ProfileBusy as e:
            return Unsupported(str(e))
        except Exception as e:  # noqa: BLE001 - browser failures classify as drift (the router moves on)
            return UiDrift(f"Flow 웹 자동화 실패: {type(e).__name__}: {str(e)[:300]}")

    # ---- the session -------------------------------------------------------------------------------------
    def _run(self, req: GenRequest, account: str, out_dir: Path, pace_name: str) -> Outcome:
        from playwright.sync_api import sync_playwright

        ui = config()["ui"]
        out_dir.mkdir(parents=True, exist_ok=True)
        limit = self._wait_s(req) + 420
        with sync_playwright() as pw, browser.watchdog(account, limit):
            ctx = browser.launch(pw, account, headless=self.headless)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                h = human.Human(page, self.rng, self.sleep)
                if (st := self._open_project(page, h, account, req_project=req.project)) is not None:
                    return st
                return self._generate_in_page(page, h, req, account, out_dir, pace_name, ui)
            finally:
                ctx.close()

    def _open_project(self, page, h: human.Human, account: str, req_project: str | None = None) -> Outcome | None:
        ui = config()["ui"]
        project_key, anchor_path, anchor_data = flow_projects.resolve_project(req_project)
        entry = flow_projects.get_project_entry(account, project_key, anchor_data)
        pid = entry["id"] if entry else ""
        expected_title = ui["project_title"] if project_key == flow_projects.DEFAULT_KEY else (
            (entry or {}).get("title") or project_key
        )
        explicit_uuid = flow_projects.is_uuid(project_key)

        page.goto(ui["project_url"].format(id=pid) if pid else ui["home"], wait_until="domcontentloaded", timeout=60_000)
        h.dwell(2.5, 6.0)  # the page renders, the user looks at it
        if "accounts.google.com" in page.url:
            return AuthRequired("Google 로그인 화면")
        if st := classify(self._body(page), page.url, _now()):
            return st
        self._dismiss_overlays(page, h)
        if pid and f"/project/{pid}" in page.url and self._composer_appears(page, h):
            if not explicit_uuid and project_key != flow_projects.DEFAULT_KEY:
                if err := self._verify_project_title(page, expected_title, project_key):
                    return err
            return None
        if explicit_uuid:
            return UiDrift(f"지정한 Flow 프로젝트 UUID를 열지 못함: {pid}")
        # no reusable project (first run, deleted, or the page did not load it): make one
        if "/project/" not in page.url:
            page.goto(ui["home"], wait_until="domcontentloaded", timeout=60_000)
            h.dwell(2.0, 5.0)
            self._dismiss_overlays(page, h)
        tab = page.get_by_role("tab", name=re.compile(ui["projects_tab"])).locator("visible=true")
        if tab.count():
            h.click(tab.first)
            h.beat()
        newp = page.get_by_role("button", name=ui["new_project"]).locator("visible=true")
        if not newp.count():
            return UiDrift("Flow 새 프로젝트 버튼을 찾지 못함")
        h.click(newp.first)
        try:
            page.wait_for_url(re.compile(r"/project/[0-9a-f-]{20,}"), timeout=30_000)
        except Exception:  # noqa: BLE001
            return UiDrift("Flow 새 프로젝트가 열리지 않음")
        pid = re.search(r"/project/([0-9a-f-]{20,})", page.url).group(1)
        renamed = self._rename_project(page, h, expected_title)
        saved_title = expected_title
        if not renamed:
            observed = self._read_project_title(page)
            if observed:
                saved_title = observed
        flow_projects.record_project(account, project_key, pid, title=saved_title, anchor_path=anchor_path)
        h.dwell(2.0, 4.5)
        page.goto(ui["project_url"].format(id=pid), wait_until="domcontentloaded", timeout=60_000)  # media view
        h.dwell(2.0, 4.5)
        self._dismiss_overlays(page, h)
        if not self._composer(page).count():
            return UiDrift("Flow 프로젝트에서 입력창을 찾지 못함")
        return None

    def _read_project_title(self, page) -> str:
        ui = config()["ui"]
        title_loc = page.locator(ui["project_title_input"]).locator("visible=true")
        if not title_loc.count():
            return ""
        try:
            return (title_loc.first.input_value() or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    def _verify_project_title(self, page, expected_title: str, project_key: str) -> Outcome | None:
        actual = self._read_project_title(page)
        if not actual:
            return None
        allowed = {expected_title.strip().lower(), project_key.strip().lower()}
        if actual.lower() not in allowed:
            return UiDrift(f"Flow 프로젝트 불일치: 기대 '{expected_title}', 실제 '{actual}'")
        return None

    def _rename_project(self, page, h: human.Human, target_title: str | None = None) -> bool:
        ui = config()["ui"]
        title = page.locator(ui["project_title_input"]).locator("visible=true")
        try:
            if title.count():
                h.click(title.first)
                page.keyboard.press("Control+A")
                h.type_text(target_title or ui["project_title"])
                h.press("Enter")
                h.beat()
                return True
        except Exception:  # noqa: BLE001 - a cosmetic step: never fail a generation over the project name
            pass
        return False

    @staticmethod
    def _body(page) -> str:
        body = page.locator("body")
        return body.first.inner_text()[:3000] if body.count() else ""

    @staticmethod
    def _wait_s(req: GenRequest) -> int:
        extra = 60 * max(0, req.count - 4) if req.kind == "image" else 0
        return int(config()["timeouts_s"][req.kind]) + extra

    def _composer_appears(self, page, h: human.Human, timeout_s: int = 30) -> bool:
        """A project holding hundreds of tiles renders its prompt box well after the page has loaded."""
        for _ in range(timeout_s):
            if self._composer(page).count():
                return True
            h.sleep(1.0)
        return False

    @staticmethod
    def _composer(page):
        return page.locator(config()["ui"]["prompt_input"]).locator("visible=true")

    def _dismiss_overlays(self, page, h: human.Human) -> None:
        ui = config()["ui"]
        for label in (ui["cookie_accept"], ui["tour_skip"]):
            btn = page.get_by_role("button", name=label, exact=True).locator("visible=true")
            if btn.count():
                h.beat(0.8)
                h.click(btn.first)

    # ---- generation --------------------------------------------------------------------------------------
    def _generate_in_page(self, page, h: human.Human, req: GenRequest, account: str, out_dir: Path,
                          pace_name: str, ui: dict) -> Outcome:
        if uses_agent(req, self.settings):
            return self._generate_with_agent(page, h, req, out_dir, pace_name)
        cfg = config()
        command = "animate" if (req.kind == "video" and req.ref_mode == "initial_frame") else req.kind
        label = resolve_model(req.kind, req.model, req.pro, self.settings)
        box = self._composer(page).first
        h.click(box)
        h.beat()
        h.type_text("/")
        h.beat(0.8)
        opt = page.get_by_role(ui["slash_menu_option"]).filter(has_text=ui["commands"][command]).locator("visible=true")
        try:
            opt.first.wait_for(state="visible", timeout=10_000)
        except Exception:  # noqa: BLE001
            return UiDrift("Flow 슬래시 명령 메뉴가 열리지 않음 (UI 변경?)")
        h.click(opt.first)
        h.beat()
        cost = self._configure(page, h, req, label)
        if isinstance(cost, Outcome):
            return cost
        if cost is not None and cost > self.settings.flow_max_credits:
            return Unsupported(f"Flow 크레딧 {cost}개가 한도({self.settings.flow_max_credits}) 초과 — "
                               "config.toml flow_max_credits로 조정")
        for ref in req.refs:
            if not self._attach(page, h, Path(ref)):
                return UiDrift(f"Flow 참조 파일 붙여넣기 실패: {Path(ref).name}")
        h.beat()
        self._composer(page).first.click()  # focus lands back in the prompt box (a normal click, no new path)
        h.beat(0.7)
        h.type_text(req.prompt)
        h.dwell(0.8, 2.6)  # re-reads the prompt before sending
        before = self._ready_keys(page, req.kind)
        gen = page.get_by_role("button", name=ui["generate_button"]).locator("visible=true").first
        tiles_before = len(self._tiles(page))
        keys_before = {t["key"] for t in self._tiles(page) if t["key"]}
        h.click(gen)
        if not self._submitted(page, h, gen, tiles_before, keys_before):
            self._debug_shot(page, "no-submit")
            return UiDrift("Flow 생성 요청이 접수되지 않음 (생성 버튼 반응 없음)")
        human.record_submit(pace_name)
        return self._await_and_download(page, h, req, before, out_dir, cfg["timeouts_s"][req.kind], label, cost)

    def _generate_with_agent(self, page, h: human.Human, req: GenRequest, out_dir: Path, pace_name: str) -> Outcome:
        ui = config()["ui"]
        for ref in req.refs:
            if not self._attach(page, h, Path(ref)):
                return UiDrift(f"Flow 참조 파일 붙여넣기 실패: {Path(ref).name}")
        h.click(self._composer(page).first)
        h.beat()
        h.type_text(_agent_request(req))
        h.dwell(0.8, 2.6)
        before = self._ready_keys(page, "image")
        gen = page.get_by_role("button", name=ui["generate_button"]).locator("visible=true").first
        tiles = self._tiles(page)
        h.click(gen)
        if not self._submitted(page, h, gen, len(tiles), {t["key"] for t in tiles if t["key"]}):
            self._debug_shot(page, "no-submit")
            return UiDrift("Flow 에이전트 요청이 접수되지 않음 (생성 버튼 반응 없음)")
        human.record_submit(pace_name)
        return self._await_agent(page, h, req, before, out_dir, self._wait_s(req))

    def _await_agent(self, page, h: human.Human, req: GenRequest, before: set[str], out_dir: Path,
                     timeout_s: int) -> Outcome:
        deadline = time.monotonic() + timeout_s
        drawn, changed, quiet = 0, time.monotonic(), 0
        new: set[str] = set()
        while time.monotonic() < deadline:
            h.sleep(self.rng.uniform(2.0, 4.0))
            if "accounts.google.com" in page.url:
                return AuthRequired("세션 만료")
            if st := self._overlay_state(page):
                return st
            new = self._ready_keys(page, "image") - before
            busy = self._progress(page)
            if len(new) != drawn:
                drawn, changed = len(new), time.monotonic()
            quiet = quiet + 1 if len(new) >= req.count and not busy else 0
            if quiet >= 2 or (new and not busy and time.monotonic() - changed > AGENT_STALL_S):
                break
        if not new:
            self._debug_shot(page, "timeout")
            return Transient(f"{timeout_s}초 안에 Flow 에이전트 결과가 나오지 않음 (생성 전 확인 요청일 수 있음; 재시도하지 않음)",
                             retryable=False)
        h.dwell(1.5, 4.5)
        files = self._download(page, h, replace(req, count=len(new)), before, out_dir)
        if not files:
            return UiDrift("Flow 결과 타일은 있으나 파일을 받지 못함")
        return Success(files=files, text="", meta={"model": "flow-agent:image", "quoted_credits": None})

    def _submitted(self, page, h: human.Human, gen, tiles_before: int, keys_before: set[str] | None = None) -> bool:
        """Evidence that Flow took the request: a placeholder tile / progress label appears or the prompt box empties.
        One more click is allowed if nothing happened (a click can land while the button re-renders)."""
        ui = config()["ui"]
        prev_keys = keys_before or set()

        def accepted(wait_s: float) -> bool:
            end = time.monotonic() + wait_s
            while time.monotonic() < end:
                tiles = self._tiles(page)
                now_keys = {t["key"] for t in tiles if t["key"]}
                if len(tiles) > tiles_before or bool(now_keys - prev_keys) or self._progress(page):
                    return True
                try:
                    if not self._composer(page).first.inner_text().strip():
                        return True
                except Exception:  # noqa: BLE001 - the composer re-rendered after the send
                    return True
                self.sleep(0.7)
            return False

        if accepted(8):
            return True
        if page.get_by_text(ui["needs_prompt_tooltip"]).locator("visible=true").count():
            return False
        h.beat()
        h.click(page.get_by_role("button", name=ui["generate_button"]).locator("visible=true").first)
        return accepted(12)

    @staticmethod
    def _debug_shot(page, tag: str) -> None:
        try:
            d = paths.ensure(paths.state_dir() / "flow-debug")
            page.screenshot(path=str(d / f"{datetime.now():%Y%m%d-%H%M%S}-{tag}.png"))
        except Exception:  # noqa: BLE001
            pass

    def _configure(self, page, h: human.Human, req: GenRequest, label: str) -> int | Outcome | None:
        """Open the settings popover and set model / aspect / length / count. Returns the credit cost shown there."""
        ui, cfg = config()["ui"], config()
        h.click(page.get_by_role("button", name=ui["settings_button"]).locator("visible=true").first)
        h.beat()
        pop = page.locator(".cdk-overlay-container")
        current = pop.inner_text()
        if label not in current:
            h.click(page.get_by_role("button", name=ui["model_button"]).locator("visible=true").first)
            h.beat(0.8)
            item = page.get_by_role("menuitem", name=re.compile(re.escape(label))).locator("visible=true")
            if not item.count():
                return UiDrift(f"Flow 모델 목록에 '{label}' 없음")
            h.click(item.first)
            h.beat()
        if req.kind == "image":
            if req.aspect:
                h.click(page.get_by_role("button", name=ui["aspect_button"]).locator("visible=true").first)
                h.beat(0.8)
                r = page.get_by_role("menuitemradio", name=re.compile("^" + re.escape(req.aspect) + r"\b")).locator("visible=true")
                if not r.count():
                    return UiDrift(f"Flow 이미지 비율 항목 없음: {req.aspect}")
                h.click(r.first)
                h.beat()
            if req.thinking and (name := cfg["image"]["thinking"].get(req.thinking)):
                self._radio(page, h, name)
            if label == "Nano Banana 3":
                res = self.settings.flow_image_resolution
                if res in cfg["image"]["resolutions"]:
                    self._radio(page, h, res)
        else:
            if req.aspect:
                self._radio(page, h, req.aspect, contains=True)
            if label.startswith("Veo"):
                if req.duration:
                    self._radio(page, h, f"{req.duration}초")
            else:
                self._radio(page, h, self.settings.flow_video_resolution, contains=True)
                if req.duration:
                    self._omni_duration(page, h, req.duration)
        if req.count > 1:
            self._radio(page, h, f"x{req.count}")
        h.beat(0.8)
        m = re.search(cfg["ui"]["credit_text"], pop.inner_text())
        cost = int(m.group(1).replace(",", "")) if m else None
        page.keyboard.press("Escape")
        h.beat()
        return cost

    def _radio(self, page, h: human.Human, name: str, contains: bool = False) -> None:
        pat = re.compile(re.escape(name)) if contains else re.compile("^" + re.escape(name) + "$")
        r = page.get_by_role("radio", name=pat).locator("visible=true")
        if r.count():
            h.click(r.first)
            h.beat(0.7)

    def _omni_duration(self, page, h: human.Human, seconds: int) -> None:
        """The Omni length is a range input (3..15 s): focus it and walk with the arrow keys like a slider user."""
        slider = page.locator(config()["ui"]["duration_slider"]).locator("visible=true")
        if not slider.count():
            return
        lo = config()["video"]["omni_durations"][0]
        slider.first.focus()
        h.sleep(self.rng.uniform(0.2, 0.5))
        want = max(0, seconds - lo)
        cur = int(slider.first.input_value() or 0)
        key = "ArrowRight" if want > cur else "ArrowLeft"
        for _ in range(abs(want - cur)):
            h.press(key)
            h.sleep(self.rng.uniform(0.05, 0.2))

    def _attach(self, page, h: human.Human, path: Path) -> bool:
        """Copy the local file and paste it into the prompt box; Flow uploads it and adds it as a reference."""
        ui = config()["ui"]
        h.dwell(0.8, 2.2)  # finds the file, copies it
        before = self._upload_count(page)
        before_keys = {t["key"] for t in self._tiles(page) if t["key"]}
        if not browser.paste_files(page, ui["prompt_input"], [path]):
            return False
        end = time.monotonic() + 120
        h.beat()
        while time.monotonic() < end:
            h.sleep(self.rng.uniform(1.5, 3.0))
            now_keys = {t["key"] for t in self._tiles(page) if t["key"]}
            if (self._upload_count(page) > before or bool(now_keys - before_keys)) and not self._progress(page):
                h.dwell(0.8, 2.0)
                return True
        return False

    @staticmethod
    def _upload_count(page) -> int:
        return page.locator(config()["ui"]["tile"]).count()

    # ---- results -----------------------------------------------------------------------------------------
    @staticmethod
    def _tiles(page) -> list[dict]:
        """Every media tile now in the grid: {key, video, ready, label}. ``key`` is the media id (images) or the
        thumbnail path (videos); a tile still rendering has no thumbnail yet or shows a percentage."""
        ui = config()["ui"]
        return page.evaluate(_TILES_JS, {"tile": ui["tile"], "media": ui["media_id"], "download": ui["tile_download"]})

    @classmethod
    def _ready_keys(cls, page, kind: str) -> set[str]:
        return {t["key"] for t in cls._tiles(page) if t["ready"] and t["video"] == (kind == "video")}

    @staticmethod
    def _progress(page) -> bool:
        return bool(page.evaluate(
            "(re) => [...document.querySelectorAll('*')].some(e => e.children.length === 0 && new RegExp(re).test((e.innerText||'').trim())"
            " && e.getBoundingClientRect().width > 0)", config()["ui"]["progress_text"]))

    def _overlay_state(self, page) -> Outcome | None:
        try:
            txt = page.evaluate("() => [...document.querySelectorAll('.cdk-overlay-container, [role=alert], [role=dialog],"
                                " snack-bar-container, mat-snack-bar-container')].map(e => e.innerText).join('\\n')")
        except Exception:  # noqa: BLE001
            return None
        return classify(txt, page.url, _now()) if txt.strip() else None

    def _await_and_download(self, page, h: human.Human, req: GenRequest, before: set[str], out_dir: Path,
                            timeout_s: int, label: str, cost: int | None) -> Outcome:
        deadline = time.monotonic() + timeout_s
        quiet = 0
        last_wander = time.monotonic()
        while time.monotonic() < deadline:
            h.sleep(self.rng.uniform(2.0, 4.0))
            if "accounts.google.com" in page.url:
                return AuthRequired("세션 만료")
            if st := self._overlay_state(page):
                return st
            new = self._ready_keys(page, req.kind) - before
            busy = self._progress(page)
            if len(new) >= req.count and not busy:
                quiet += 1
                if quiet >= 2:
                    break
            else:
                quiet = 0
            if time.monotonic() - last_wander > self.rng.uniform(18, 40):
                h.wander()
                last_wander = time.monotonic()
        else:
            self._debug_shot(page, "timeout")
            return Transient(f"{timeout_s}초 안에 Flow 결과가 나오지 않음 (생성이 계속 진행 중일 수 있어 재시도하지 않음)",
                             retryable=False)
        h.dwell(1.5, 4.5)  # looks at the result before saving it
        files = self._download(page, h, req, before, out_dir)
        if not files:
            return UiDrift("Flow 결과 타일은 있으나 파일을 받지 못함")
        return Success(files=files, text="", meta={"model": f"flow:{label}", "quoted_credits": cost})

    @staticmethod
    def _tag_tile(page, key: str):
        ui = config()["ui"]
        page.evaluate(_TAG_JS, {"tile": ui["tile"], "media": ui["media_id"], "key": key})
        return page.locator("[data-gf-target='1']").first

    def _download(self, page, h: human.Human, req: GenRequest, before: set[str], out_dir: Path) -> list[Path]:
        """Save the new tiles. New results are inserted at the top of the grid, so the first ``count`` tiles are
        ours; thumbnails can be re-signed after completion, so the position (not a remembered URL) picks the tile."""
        ui = config()["ui"]
        is_video = req.kind == "video"
        tiles = self._tiles(page)
        top = tiles[:req.count]
        if len(top) == req.count and all(t["ready"] and t["video"] == is_video and t["key"] not in before for t in top):
            targets = [page.locator(ui["tile"]).nth(i) for i in range(req.count)]
        else:  # the grid reordered: fall back to the keys that are new right now
            targets = [self._tag_tile(page, k) for k in sorted(self._ready_keys(page, req.kind) - before)]
        files: list[Path] = []
        for i, tile in enumerate(targets):
            media = tile.locator("flow-video-tile, img")
            (media.first if media.count() else tile).hover()
            h.beat(0.7)
            btn = tile.get_by_role("button", name=ui["tile_download"], exact=True)
            with page.expect_download(timeout=180_000) as di:
                if btn.count() and btn.first.is_visible():
                    h.click(btn.first)
                else:
                    more = tile.get_by_role("button", name="옵션 더보기").first
                    more.click(force=True)
                    h.beat(0.6)
                    overlay = page.locator(".cdk-overlay-container")
                    menu_dl = overlay.get_by_role("menuitem", name=ui["tile_download"]).first
                    menu_dl.hover()
                    h.beat(0.6)
                    orig = overlay.get_by_role("menuitem", name=re.compile("원본 크기|720p"))
                    if orig.count() and orig.first.is_visible():
                        h.click(orig.first)
                    else:
                        h.click(menu_dl)
            d = di.value
            ext = Path(d.suggested_filename).suffix.lower()
            if ext not in _EXT[req.kind]:
                raise RuntimeError(f"{req.kind} 대신 다른 파일이 받아짐: {d.suggested_filename}")
            dest = out_dir / f"flow_{i}_{d.suggested_filename}"
            d.save_as(dest)
            files.append(dest)
            h.dwell(1.2, 3.5)
        return files


def _now() -> datetime:
    return datetime.now().astimezone()
