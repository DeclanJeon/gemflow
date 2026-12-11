"""Flow Music UI reconnaissance: learn selectors/state/network shape without persisting credentials."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from urllib.parse import urlparse

from gemflow.providers.flow_music.contract import key_tree, redact_schema
from gemflow.providers.flow_music.state import config

_IDISH = re.compile(r"^(?:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[A-Za-z0-9_-]{16,}|\d{6,})$")

def _is_idish(part: str) -> bool:
    return bool(_IDISH.match(part) or (len(part) >= 5 and any(c.isdigit() for c in part) and any(c.isalpha() for c in part)))


def template_path(url: str) -> str:
    parts = []
    for part in urlparse(url).path.split("/"):
        if not part:
            continue
        parts.append("{id}" if _is_idish(part) else part)
    return "/" + "/".join(parts)


def network_entry(method: str, url: str, headers: dict, body: dict | list | None) -> dict:
    # Headers are intentionally not persisted. Content-type is metadata, everything else may carry credentials.
    safe_headers = {"content-type": headers.get("content-type", "")} if headers else {}
    entry = redact_schema({
        "method": method.upper(),
        "path": template_path(url),
        "content_type": safe_headers.get("content-type", ""),
    })
    # Key names are schema, not credentials; values have already been reduced to type names.
    entry["request_keys"] = key_tree(body or {})
    return entry


def capture_contract(page, network: dict | None = None) -> dict:
    """Capture the current page's accessible controls and build fingerprint.

    The JavaScript returns only role/name/text/tag/bbox diagnostics. It never reads localStorage,
    cookies, tokens, account ids, or email text.
    """
    cfg = config()["ui"]
    data = page.evaluate(
        """(wanted) => {
          const norm = s => (s || '').replace(/\\s+/g, ' ').trim();
          const build = (window.__NEXT_DATA__ && window.__NEXT_DATA__.buildId) ||
            document.querySelector('meta[name="build-id"]')?.content || document.documentElement.dataset.build || 'unknown';
          const controls = [...document.querySelectorAll('button,[role="button"],input,textarea,[contenteditable="true"],a')]
            .map(el => {
              const r = el.getBoundingClientRect();
              const tag = el.tagName.toLowerCase();
              const implicit = tag === 'button' ? 'button' : (tag === 'a' ? 'link' :
                (tag === 'textarea' || tag === 'input' || el.isContentEditable ? 'textbox' : el.getAttribute('role') || tag));
              return {role: el.getAttribute('role') || implicit,
                name: norm(el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.innerText || el.value),
                text: norm(el.innerText), tag,
                bbox: {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}};
            }).filter(c => c.name);
          return {build_id: build, locale: document.documentElement.lang || navigator.language,
                  viewport: `${innerWidth}x${innerHeight}`, controls, wanted};
        }""",
        {k: cfg[k] for k in ("create_song", "composer_input", "submit", "session_songs", "download",
                             "get_stems", "create_video")},
    )
    actions = {}
    for action, wanted in data.pop("wanted").items():
        needle = str(wanted).lower()
        matches = [c for c in data["controls"] if needle in (c.get("name") or "").lower() or needle in (c.get("text") or "").lower()]
        if matches:
            c = matches[0]
            actions[action] = {"role": c["role"], "name": c["name"], "tag": c["tag"], "bbox": c["bbox"]}
    return {
        "surface": "flow_music",
        "build_id": data["build_id"],
        "locale": data["locale"],
        "viewport": data["viewport"],
        "captured_at": datetime.now(UTC).isoformat(),
        "actions": actions,
        "states": {"out_of_credits": config()["states"]["quota"]},
        "network_contract": network or {},
    }


def network_shape(method: str, url: str, body_json: str | None) -> dict:
    try:
        body = json.loads(body_json) if body_json else {}
    except json.JSONDecodeError:
        body = {}
    return network_entry(method, url, {}, body)


def recon_account(account: str, settle_s: float = 10.0, timeout_s: int = 60) -> dict:
    """Open an existing signed-in profile, learn the current UI contract, and save it.

    This performs no generation and no click that could spend credits. Network capture is passive and
    stores only method/path-template/key-tree shape, never headers or payload values.
    """
    import time

    from playwright.sync_api import sync_playwright

    from gemflow.providers.flow_music import browser
    from gemflow.providers.flow_music.auth import _signed_in
    from gemflow.providers.flow_music.contract import ContractStore

    network: dict[str, dict] = {}

    def on_request(req) -> None:
        try:
            host = urlparse(req.url).netloc
            if not host.endswith("flowmusic.app") or req.method.upper() not in {"POST", "PUT", "PATCH"}:
                return
            body = req.post_data or ""
            entry = network_shape(req.method, req.url, body)
            network[f"{entry['method']} {entry['path']}"] = entry
        except Exception:  # noqa: BLE001 - passive recon must never break the browser session
            pass

    with browser.profile_lock(account, wait_s=60), sync_playwright() as pw:
        ctx = browser.launch(pw, account, headless=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.on("request", on_request)
            page.goto(config()["ui"]["url"], wait_until="domcontentloaded", timeout=timeout_s * 1000)
            time.sleep(settle_s)
            if not _signed_in(page):
                raise RuntimeError(f"Flow Music 로그인 필요 — `gemflow auth login --surface flow_music --account {account}`")
            c = capture_contract(page, network)
            missing = [k for k in ("composer_input", "submit") if k not in c["actions"]]
            if missing:
                raise RuntimeError("필수 Flow Music 컨트롤을 찾지 못함: " + ", ".join(missing))
            ContractStore().save(c)
            return c
        finally:
            ctx.close()
