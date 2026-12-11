"""UI-first Google Flow Music generation provider.

The provider is deliberately fail-closed: it only clicks after the cached recon contract matches
this build/locale/viewport and every required role+accessible-name control is present.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from gemflow.config import Settings
from gemflow.domain import AuthRequired, GenRequest, Outcome, Success, Transient, UiDrift, Unsupported
from gemflow.providers.flow_music import browser
from gemflow.providers.flow_music.contract import ContractStore, validate_page_contract
from gemflow.providers.flow_music.recon import capture_contract
from gemflow.providers.flow_music.auth import _signed_in
from gemflow.providers.flow_music.state import classify, config

AUDIO_EXT = {".mp3", ".wav", ".m4a"}


def effective_prompt(req: GenRequest) -> str:
    if not req.clip:
        return req.prompt
    return req.prompt + "\n\n(Short song / clip-length version, concise arrangement)"


def _now() -> datetime:
    return datetime.now().astimezone()


def hard_limit_s() -> int:
    return int(config()["timeouts_s"]["music"]) + 300


def timeout_outcome(timeout_s: int) -> Transient:
    return Transient(f"{timeout_s}초 안에 결과가 나오지 않음 (생성이 계속 진행 중일 수 있어 재시도하지 않음)",
                     retryable=False)


def check_audio_download(filename: str) -> str | None:
    ext = Path(filename).suffix.lower()
    if ext in AUDIO_EXT:
        return None
    return f"음악 대신 다른 파일이 받아짐: {filename} (기대 확장자: {', '.join(sorted(AUDIO_EXT))})"


def _more_option_labels(page) -> list[str]:
    """Visible per-song overflow buttons, newest DOM order, as accessible names.

    Flow Music does not expose a standalone Download button for a finished song. Each generated song card
    has ``aria-label="More options for <title>"``; the menu then contains Download → MP3/WAV/M4A.
    """
    try:
        labels = page.locator('button[aria-label*="More options for"]').evaluate_all(
            "(els) => els.map(e => e.getAttribute('aria-label')).filter(Boolean)")
    except Exception:  # noqa: BLE001 - navigation/frame timing just means no completed song yet
        return []
    return [str(label) for label in labels if label]


def _new_option_labels(page, before: list[str]) -> list[str]:
    seen_before = set(before)
    labels: list[str] = []
    for label in _more_option_labels(page):
        if label not in seen_before and label not in labels:
            labels.append(label)
    return labels


class FlowMusicProvider:
    name = "flow_music"
    billing = "subscription"

    def __init__(self, settings: Settings, headless: bool = False, contract_path: Path | None = None,
                 operation_runner=None) -> None:
        self.settings = settings
        self.headless = headless
        self.contract_path = contract_path
        self.operation_runner = operation_runner

    def unsupported_reason(self, req: GenRequest) -> str | None:
        if req.kind != "music":
            return "Flow Music은 음악만 생성"
        if req.refs:
            return "Flow Music 참조 파일 업로드는 아직 지원하지 않음"
        if req.model:
            return "Flow Music 모델 직접 지정은 UI 계약이 없어 지원하지 않음"
        return None

    def estimate(self, req: GenRequest):
        return None

    def generate(self, req: GenRequest, account: str | None, out_dir: Path) -> Outcome:
        account = account or (self.settings.accounts[0] if self.settings.accounts else None)
        if not account:
            return Unsupported("계정이 없습니다 — gemflow auth login --surface flow_music --account NAME")
        if not (browser.profile_dir(account) / "Default").exists():
            return AuthRequired(f"Flow Music 프로필 없음 — `gemflow auth login --surface flow_music --account {account}`")
        try:
            with browser.profile_lock(account, wait_s=600):
                self._pace(account)
                return self._run(req, account, out_dir)
        except browser.ProfileBusy as e:
            return Unsupported(str(e))
        except Exception as e:  # noqa: BLE001 - browser failures classify as drift; never fall through silently
            return UiDrift(f"Flow Music 자동화 실패: {type(e).__name__}: {str(e)[:300]}")


    def operation(self, req, account: str | None = None, out_dir: Path | None = None) -> Outcome:
        """Validate the advanced-operation contract surface without clicking or spending credits."""
        from gemflow.music_ops import required_actions

        account = account or (self.settings.accounts[0] if self.settings.accounts else None)
        if not account:
            return Unsupported("계정이 없습니다 — gemflow auth login --surface flow_music --account NAME")
        if not (browser.profile_dir(account) / "Default").exists():
            return AuthRequired(f"Flow Music 프로필 없음 — `gemflow auth login --surface flow_music --account {account}`")
        contract = ContractStore(self.contract_path).load()
        if contract is None:
            return UiDrift("Flow Music UI 계약이 없음 — `gemflow flowmusic recon` 실행")
        missing = sorted(action for action in required_actions(req) if action not in (contract.get("actions") or {}))
        if missing:
            return UiDrift("Flow Music 고급 작업 계약 부족: " + ", ".join(missing) + " — recon 필요")
        if not req.execute:
            return Unsupported(
                f"{req.operation}은 Flow Music 서버 처리를 시작할 수 있음 — 실제 실행은 --execute 필요"
            )
        if req.operation not in {"stems", "music_video"}:
            return Unsupported(
                f"{req.operation} 실행은 아직 live recon되지 않음 — stems와 template music_video만 계약이 확보됨"
            )
        runner = self.operation_runner or self._default_operation_runner
        return runner(self, req, account, out_dir or Path.cwd())

    @staticmethod
    def _default_operation_runner(provider, req, account: str, out_dir: Path) -> Outcome:
        from gemflow.providers.flow_music.operations import run_music_video_operation, run_stems_operation

        if req.operation == "music_video":
            return run_music_video_operation(provider, req, account, out_dir)
        return run_stems_operation(provider, req, account, out_dir)

    def _pace(self, account: str) -> None:
        lo, hi = self.settings.submit_jitter_s
        browser.pace(account, lo, hi)

    def _run(self, req: GenRequest, account: str, out_dir: Path) -> Outcome:
        from playwright.sync_api import sync_playwright

        out_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as pw, browser.watchdog(account, hard_limit_s()):
            ctx = browser.launch(pw, account, headless=self.headless)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(config()["ui"]["url"], wait_until="domcontentloaded", timeout=60_000)
                return self._generate_in_page(page, req, account, out_dir)
            finally:
                ctx.close()

    def _generate_in_page(self, page, req: GenRequest, account: str, out_dir: Path) -> Outcome:
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            page.locator("textarea, [contenteditable='true']").first.wait_for(state="visible", timeout=15_000)
        except Exception:  # noqa: BLE001 - let contract validation produce the drift/auth outcome below
            pass
        probe = capture_contract(page)
        store = ContractStore(self.contract_path)
        contract = store.load_or_stale(probe["build_id"], probe["locale"], probe["viewport"])
        if contract is None:
            return UiDrift("Flow Music UI 계약이 없거나 빌드/언어/화면이 다름 — `gemflow flowmusic recon` 실행")
        missing = validate_page_contract(page, contract, {"composer_input", "submit"})
        if missing:
            return UiDrift("Flow Music UI 계약 불일치: " + ", ".join(missing) + " — recon 필요")
        if not _signed_in(page):
            return AuthRequired("Flow Music 로그인 필요 — `gemflow auth login --surface flow_music`")
        actions = dict(contract["actions"])
        composer = page.get_by_role(actions["composer_input"]["role"], name=actions["composer_input"]["name"]).first
        submit = page.get_by_role(actions["submit"]["role"], name=actions["submit"]["name"]).first
        prompt = effective_prompt(req)
        composer.click()
        time.sleep(browser.jitter(350))
        composer.fill(prompt)
        time.sleep(browser.jitter(700))
        before_options = _more_option_labels(page)
        submit.click()
        browser.mark_submit(account)
        timeout_s = int(config()["timeouts_s"]["music"])
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if "accounts.google.com" in page.url:
                return AuthRequired("Flow Music 세션 만료")
            if st := self._app_state(page, prompt):
                return st
            labels = _new_option_labels(page, before_options)
            if labels:
                files = self._download_variants(page, labels, out_dir)
                if files:
                    return Success(files=files, meta={
                        "model": "flow-music",
                        "variants": len(files),
                        "variant_count": len(files),
                        "format": files[0].suffix.lstrip("."),
                        "contract_build_id": contract.get("build_id"),
                        "clip_length_requested": req.clip,
                        "clip_length_guaranteed": False,
                    })
                return UiDrift("생성된 곡 메뉴는 있으나 파일을 받지 못함")
            time.sleep(3)
        return timeout_outcome(timeout_s)

    def _app_state(self, page, prompt: str) -> Outcome | None:
        """Classify app-owned status/dialog text, with the user's own prompt removed first."""
        try:
            txt = page.evaluate(
                "() => [...document.querySelectorAll('[role=alert],[role=dialog],.toast,[data-testid*=toast],main')]"
                ".map(e=>e.innerText).join('\\n')")
        except Exception:  # noqa: BLE001
            return None
        if not txt or not txt.strip():
            return None
        for line in prompt.splitlines():
            if line.strip():
                txt = txt.replace(line.strip(), "")
        return classify(txt, page.url, _now())

    def _download_variants(self, page, labels: list[str], out_dir: Path) -> list[Path]:
        files: list[Path] = []
        for i, label in enumerate(labels[:2]):  # at most one A/B pair; never pay for another generation
            with page.expect_download(timeout=180_000) as di:
                page.get_by_role("button", name=label).first.click()
                time.sleep(0.4)
                page.get_by_role("menuitem", name=config()["ui"].get("download", "Download")).first.click()
                time.sleep(0.4)
                mp3 = page.get_by_role("menuitem", name=config()["ui"].get("download_format", "MP3"))
                if mp3.count() > 0:
                    mp3.first.dispatch_event("click")
            d = di.value
            if bad := check_audio_download(d.suggested_filename):
                raise RuntimeError(bad)
            dest = out_dir / f"flowmusic_{i}_{Path(d.suggested_filename).name}"
            d.save_as(dest)
            files.append(dest)
            time.sleep(browser.jitter(1000))
        return files
