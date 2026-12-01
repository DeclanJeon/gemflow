"""Gemini web sessions: import a signed-in gflow profile, interactive login, status."""

from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path

from gemflow.providers.gemini_web.browser import GEMINI_URL, launch, profile_dir, profile_lock

_SKIP = {"SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile", "Cache", "Code Cache",
         "GPUCache", "GPUPersistentCache", "GrShaderCache", "ShaderCache", "DawnCache", "Crashpad",
         "BrowserMetrics", "component_crx_cache", "extensions_crx_cache", "Service Worker",
         "optimization_guide_model_store", "segmentation_platform", ".gflow-lease"}


def gflow_profile_dir(gflow_profile: str) -> Path:
    return Path.home() / ".local" / "share" / "gflow-cli" / f"profile_{gflow_profile}"


def import_from_gflow(account: str, gflow_profile: str, force: bool = False) -> Path:
    src = gflow_profile_dir(gflow_profile)
    if not (src / "Default" / "Cookies").is_file():
        raise FileNotFoundError(f"gflow 프로필에 로그인 세션 없음: {src}")
    dest = profile_dir(account)
    if dest.exists():
        if not force:
            raise FileExistsError(f"이미 있음: {dest} (--force로 덮어쓰기)")
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=lambda d, names: [n for n in names if n in _SKIP or n.endswith(".lock")])
    # consistent snapshot of the cookie DB even if gflow touched it recently
    for db in ("Cookies", "Login Data"):
        s, d = src / "Default" / db, dest / "Default" / db
        if s.is_file():
            with sqlite3.connect(f"file:{s}?mode=ro", uri=True) as a, sqlite3.connect(d) as b:
                a.backup(b)
    return dest


def _signed_in(page) -> bool:
    url = page.url
    if "accounts.google.com" in url:
        return False
    return page.locator("rich-textarea, div[contenteditable='true']").count() > 0


def login(account: str, timeout_s: int = 600) -> bool:
    from playwright.sync_api import sync_playwright

    with profile_lock(account), sync_playwright() as pw:
        ctx = launch(pw, account)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(GEMINI_URL)
        print("Chrome 창에서 Google 계정으로 로그인하세요. Gemini 입력창이 보이면 자동으로 닫힙니다.")
        deadline = time.monotonic() + timeout_s
        ok = False
        while time.monotonic() < deadline:
            try:
                if _signed_in(page):
                    ok = True
                    break
            except Exception:  # noqa: BLE001 - page navigating
                pass
            time.sleep(2)
        ctx.close()
        return ok


def status(account: str) -> dict:
    """Open Gemini briefly and read sign-in state, account e-mail and plan badge."""
    import re

    from playwright.sync_api import sync_playwright

    from gemflow.providers.gemini_web.state import config

    if not (profile_dir(account) / "Default").exists():
        return {"account": account, "profile": False, "logged_in": False, "email": None, "plan": None}
    with profile_lock(account, wait_s=60), sync_playwright() as pw:
        ctx = launch(pw, account)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=60_000)
            time.sleep(6)
            logged = _signed_in(page)
            email = plan = None
            link = page.locator(f"a[aria-label^='{config()['ui']['account_link_prefix']}']").first
            if link.count():
                label = link.get_attribute("aria-label") or ""
                if m := re.search(r"\(([^)]+@[^)]+)\)", label):
                    email = m.group(1)
                lines = [x.strip() for x in link.inner_text().splitlines() if x.strip()]
                plan = lines[-1] if len(lines) > 1 else None
            return {"account": account, "profile": True, "logged_in": logged, "email": email, "plan": plan}
        finally:
            ctx.close()
