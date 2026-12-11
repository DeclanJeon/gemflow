"""Pomelli browser surface: explicit, contract-gated campaign brief automation."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

POMELLI_URL = "https://labs.google.com/u/0/pomelli/"
ASPECTS = {"1:1", "4:5", "9:16"}
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


class PomelliError(RuntimeError):
    pass


def validate_aspect(value: str | None) -> str | None:
    if value is None:
        return None
    if value not in ASPECTS:
        raise ValueError(f"aspect는 {sorted(ASPECTS)} 중 하나여야 함: {value!r}")
    return value


@dataclass(frozen=True)
class PomelliCampaignRequest:
    brief: str
    aspect: str | None = None
    account: str | None = None
    execute: bool = False

    def validate(self) -> None:
        if not self.brief.strip():
            raise ValueError("Pomelli brief가 비어 있음")
        validate_aspect(self.aspect)


def browser_contract() -> dict:
    return {
        "surface": "pomelli",
        "url": POMELLI_URL,
        "controls": {
            "brief_input": {"placeholder": "Describe the campaign you want to create"},
            "generate_brief": {"aria_label": "Generate Brief"},
            "aspect_button": {"text": "Aspect Ratio"},
        },
        "actions": {
            "aspect_1_1": "Square (1:1)",
            "aspect_4_5": "Feed (4:5)",
            "aspect_9_16": "Story (9:16)",
        },
        "forbidden_actions": ["publish", "share", "export to ads", "post to social"],
    }


def plan_campaign(req: PomelliCampaignRequest) -> dict:
    req.validate()
    return {"status": "dry-run", "surface": "pomelli", "brief": req.brief, "aspect": req.aspect,
            "execute_required": True, "contract": browser_contract(),
            "detail": "--execute 없이는 Pomelli 계정에 campaign을 만들지 않음"}


def network_event(method: str, url: str) -> dict | None:
    """Return a credential-free POST shape for Pomelli diagnostics, or None for noise."""
    parsed = urlparse(url)
    if method.upper() != "POST" or not parsed.netloc.endswith("google.com"):
        return None
    return {"method": "POST", "host": parsed.netloc, "path": parsed.path}


def network_response_event(method: str, url: str, status: int) -> dict | None:
    """Return the same credential-free POST shape with only the response status added."""
    event = network_event(method, url)
    if event is not None:
        event["status"] = int(status)
    return event


def pomelli_pending_copy(body: str) -> bool:
    """Detect live progress copy that means creative assets are still being rendered."""
    normalized = " ".join((body or "").lower().split())
    return any(phrase in normalized for phrase in (
        "this may take a few minutes", "less than a minute left", "almost there",
    ))


def campaign_phase(body: str, url: str, before_url: str, *, card_count: int, baseline_cards: int,
                   confirm_visible: int, download_controls: int, confirm_clicked: bool = False,
                   enabled_share_controls: int = 0, pending_copy: bool = False) -> str:
    """Classify Pomelli's documented two-phase flow without treating navigation text as completion.

    The live flow is Generate Brief → review/edit the generated brief → Confirm → generated
    creative assets. Generic words such as "Creative" can appear before completion, so they are
    only evidence together with a URL/card/download-control change.
    """
    normalized = " ".join((body or "").lower().split())
    creative_context = (
        confirm_clicked or url != before_url or card_count > baseline_cards or "creative" in normalized
    )
    completion_controls = download_controls > 0 or enabled_share_controls > 0
    if creative_context:
        if pending_copy:
            return "creative_pending"
        if completion_controls:
            return "creative_ready"
        if confirm_clicked:
            return "creative_pending"
    if confirm_visible > 0:
        return "brief_ready"
    return "generating_brief"


def generation_request_submitted(posts: list[dict], baseline_count: int) -> bool:
    """Detect actual generation RPCs while ignoring passive logging/telemetry POSTs."""
    markers = ("GenerateCampaignIdeas", "GenerateCampaign")
    return any(any(marker in post.get("path", "") for marker in markers) for post in posts[baseline_count:])


def timeout_result_status(submitted: bool) -> str:
    """A submitted POST may continue server-side, so it is pending rather than safely retryable."""
    return "pending" if submitted else "error"


def _visible_count(locator) -> int:
    try:
        total = locator.count()
    except Exception:  # noqa: BLE001 - locator can detach during navigation
        return 0
    count = 0
    for index in range(total):
        try:
            if locator.nth(index).is_visible():
                count += 1
        except Exception:  # noqa: BLE001
            pass
    return count


def _first_visible(locator):
    try:
        total = locator.count()
    except Exception:  # noqa: BLE001
        return None
    for index in range(total):
        try:
            item = locator.nth(index)
            if item.is_visible():
                return item
        except Exception:  # noqa: BLE001
            pass
    return None


def _download_control_count(page) -> int:
    pattern = re.compile(r"^Download\b", re.I)
    return sum(_visible_count(page.get_by_role(role, name=pattern)) for role in ("button", "link", "menuitem"))


def _share_control_counts(page) -> tuple[int, int]:
    """Return (enabled, disabled) visible Share buttons; disabled shares mean assets are not ready."""
    locator = page.get_by_role("button", name=re.compile(r"^Share$", re.I))
    enabled = disabled = 0
    try:
        total = locator.count()
    except Exception:  # noqa: BLE001
        return 0, 0
    for index in range(total):
        try:
            item = locator.nth(index)
            if not item.is_visible():
                continue
            if item.evaluate("(el) => el.disabled"):
                disabled += 1
            else:
                enabled += 1
        except Exception:  # noqa: BLE001
            pass
    return enabled, disabled


def _redact(value):
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return EMAIL.sub("<redacted-email>", value)
    return value


def run_campaign(req: PomelliCampaignRequest, out_dir: Path, runner: Callable | None = None) -> dict:
    req.validate()
    if not req.execute:
        return plan_campaign(req)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    runner = runner or playwright_campaign_runner
    try:
        result = runner(req, out_dir)
    except PomelliError as e:
        result = {"status": "error", "detail": str(e)}
    except Exception as e:  # noqa: BLE001 - browser failures must become fail-closed results
        result = {"status": "error", "detail": f"Pomelli 자동화 실패: {type(e).__name__}: {str(e)[:240]}"}
    result = {"surface": "pomelli", "created_at": datetime.now(UTC).isoformat(), **_redact(result)}
    (out_dir / "pomelli-report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                                 encoding="utf-8")
    return result


def _visible_contract_or_error(page) -> None:
    contract = browser_contract()["controls"]
    try:
        page.get_by_placeholder(contract["brief_input"]["placeholder"]).first.wait_for(state="visible", timeout=15_000)
        generate = page.get_by_role("button", name=contract["generate_brief"]["aria_label"])
        if generate.count() < 1:
            raise PomelliError("Pomelli Generate Brief 버튼 계약 불일치")
    except PomelliError:
        raise
    except Exception as e:  # noqa: BLE001
        raise PomelliError(f"Pomelli 입력창 계약 불일치 또는 로그인 필요: {type(e).__name__}") from e


def _choose_aspect(page, aspect: str | None) -> None:
    if not aspect:
        return
    key = {"1:1": "aspect_1_1", "4:5": "aspect_4_5", "9:16": "aspect_9_16"}.get(aspect)
    label = browser_contract()["actions"].get(key) if key else None
    if not label:
        raise PomelliError(f"Pomelli aspect {aspect}는 live campaign 메뉴에 없음")
    button = page.locator("button").filter(has_text="Aspect Ratio").first
    if button.count() < 1:
        raise PomelliError("Pomelli Aspect Ratio 버튼 계약 불일치")
    button.click()
    time.sleep(0.4)
    item = page.locator("[role=menuitem], .mat-mdc-menu-item").filter(has_text=label).first
    if item.count() < 1:
        page.keyboard.press("Escape")
        raise PomelliError(f"Pomelli aspect {aspect} 메뉴 계약 불일치: {label}")
    item.click()
    time.sleep(0.4)


def playwright_campaign_runner(req: PomelliCampaignRequest, out_dir: Path) -> dict:
    """Run one explicit Pomelli brief generation in the user's existing Google/Gemini profile."""
    from playwright.sync_api import sync_playwright

    from gemflow.config import Settings
    from gemflow.providers.gemini_web import browser

    settings = Settings.load()
    account = req.account or (settings.accounts[0] if settings.accounts else None)
    if not account:
        raise PomelliError("계정이 없음 — 먼저 gemflow auth login --surface gemini --account NAME")
    if not (browser.profile_dir(account) / "Default").exists():
        raise PomelliError(f"Google/Gemini 프로필 없음 — `gemflow auth login --surface gemini --account {account}`")
    with browser.profile_lock(account, wait_s=120), sync_playwright() as pw:
        ctx = browser.launch(pw, account, headless=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            posts: list[dict] = []
            responses: list[dict] = []
            browser_errors: list[str] = []

            def on_console(message) -> None:
                try:
                    if message.type in {"error", "warning"}:
                        browser_errors.append(f"console:{message.type}:{message.text[:180]}")
                except Exception:  # noqa: BLE001
                    pass

            def on_page_error(error) -> None:
                browser_errors.append(f"pageerror:{str(error)[:180]}")

            def on_request(request) -> None:
                try:
                    if event := network_event(request.method, request.url):
                        posts.append(event)
                except Exception:  # noqa: BLE001 - passive diagnostics must not stop automation
                    pass

            def on_response(response) -> None:
                try:
                    if event := network_response_event(response.request.method, response.url, response.status):
                        responses.append(event)
                except Exception:  # noqa: BLE001 - passive diagnostics must not stop automation
                    pass

            page.on("request", on_request)
            page.on("response", on_response)
            page.on("console", on_console)
            page.on("pageerror", on_page_error)
            page.goto(POMELLI_URL, wait_until="domcontentloaded", timeout=60_000)
            time.sleep(4)
            if "accounts.google.com" in page.url:
                raise PomelliError("Pomelli Google 로그인 필요")
            _visible_contract_or_error(page)
            composer = page.get_by_placeholder("Describe the campaign you want to create").first
            composer.click()
            composer.fill("")
            composer.press_sequentially(req.brief, delay=2)
            time.sleep(0.7)
            if composer.input_value() != req.brief:
                raise PomelliError("Pomelli brief 입력값 검증 실패 — 클릭하지 않음")
            _choose_aspect(page, req.aspect)
            before_url = page.url
            baseline_posts = len(posts)
            baseline_cards = page.locator('button[aria-label="More options"]').count()
            confirm_locator = page.get_by_role("button", name=re.compile(r"^Confirm$", re.I))
            baseline_confirm = _visible_count(confirm_locator)
            baseline_downloads = _download_control_count(page)
            baseline_enabled_shares, _baseline_disabled_shares = _share_control_counts(page)
            generate = page.get_by_role("button", name="Generate Brief").first
            if generate.evaluate("(el) => el.disabled"):
                raise PomelliError("Pomelli Generate Brief 버튼이 비활성화됨 — 클릭하지 않음")
            generate.click()
            deadline = time.monotonic() + 240
            settled = False
            confirm_clicked = False
            last_phase = "generating_brief"
            body = ""
            enabled_shares = disabled_shares = 0
            while time.monotonic() < deadline:
                time.sleep(3)
                if "accounts.google.com" in page.url:
                    raise PomelliError("Pomelli 세션 만료")
                try:
                    body = page.locator("body").inner_text(timeout=2_000)
                except Exception:  # noqa: BLE001 - navigation in progress
                    continue
                cards = page.locator('button[aria-label="More options"]').count()
                confirm_now = max(0, _visible_count(confirm_locator) - baseline_confirm)
                downloads_now = max(0, _download_control_count(page) - baseline_downloads)
                enabled_shares, disabled_shares = _share_control_counts(page)
                shares_now = max(0, enabled_shares - baseline_enabled_shares)
                last_phase = campaign_phase(body, page.url, before_url, card_count=cards, baseline_cards=baseline_cards,
                                            confirm_visible=confirm_now, download_controls=downloads_now, confirm_clicked=confirm_clicked,
                                            enabled_share_controls=shares_now, pending_copy=pomelli_pending_copy(body))
                if last_phase == "creative_ready":
                    settled = True
                    break
                if last_phase == "brief_ready" and not confirm_clicked:
                    confirm = _first_visible(confirm_locator)
                    if confirm is None:
                        raise PomelliError("Pomelli Confirm 버튼이 보이지 않음 — brief를 승인하지 않음")
                    if confirm.evaluate("(el) => el.disabled"):
                        raise PomelliError("Pomelli Confirm 버튼이 비활성화됨 — brief를 승인하지 않음")
                    confirm.click()
                    confirm_clicked = True
            if not settled:
                submitted = generation_request_submitted(posts, baseline_posts)
                if confirm_clicked:
                    detail = "240초 안에 Pomelli Confirm 후 creative 완료 상태를 확인하지 못함 — 생성이 계속 진행 중일 수 있어 재시도하지 않음"
                else:
                    detail = "240초 안에 Pomelli Generate Brief 후 Confirm 가능한 brief 상태를 확인하지 못함 — 재시도하지 않음"
                detail += f"; phase={last_phase}"
                if not submitted:
                    detail += "; Generate 클릭 후 generation RPC 신호가 없어 입력/클릭 계약을 재확인해야 함"
                post_paths = sorted({p["path"] for p in posts[baseline_posts:]})[:8]
                if post_paths:
                    detail += "; POST " + ",".join(post_paths)
                response_shapes = sorted({f'{r["path"]}={r["status"]}' for r in responses if r["path"] in post_paths})[:8]
                if response_shapes:
                    detail += "; response " + ",".join(response_shapes)
                if browser_errors:
                    detail += "; browser " + " | ".join(browser_errors[-3:])
                return {"status": timeout_result_status(submitted), "url": page.url, "visible_text": body[:12000],
                        "account": account, "confirm_clicked": confirm_clicked, "phase": last_phase,
                        "share_controls": {"enabled": enabled_shares, "disabled": disabled_shares},
                        "detail": detail, "network_posts": posts, "network_responses": responses,
                        "browser_errors": browser_errors[-10:]}
            time.sleep(2)
            body = page.locator("body").inner_text()
            headings = []
            try:
                headings = [x.strip() for x in page.locator("h1,h2,h3").all_inner_texts() if x.strip()]
            except Exception:  # noqa: BLE001
                pass
            return {"status": "succeeded", "campaign_title": headings[0] if headings else "Pomelli campaign",
                    "url": page.url, "visible_text": body[:12000], "account": account,
                    "confirm_clicked": confirm_clicked, "phase": last_phase,
                    "share_controls": {"enabled": enabled_shares, "disabled": disabled_shares},
                    "detail": "Pomelli brief Confirm 및 creative 완료 상태를 텍스트로 capture — asset download는 별도 계약",
                    "network_posts": posts, "network_responses": responses, "browser_errors": browser_errors[-10:]}
        finally:
            ctx.close()
