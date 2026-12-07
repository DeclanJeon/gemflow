"""Flow Music sessions: copy a signed-in Google/gflow profile, interactive login, status."""

from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path

from gemflow.providers.flow_music.browser import FLOWMUSIC_URL, launch, profile_dir, profile_lock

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
    for db in ("Cookies", "Login Data"):
        s, d = src / "Default" / db, dest / "Default" / db
        if s.is_file():
            with sqlite3.connect(f"file:{s}?mode=ro", uri=True) as a, sqlite3.connect(d) as b:
                a.backup(b)
    return dest


def _signed_in(page) -> bool:
    if "accounts.google.com" in page.url:
        return False
    # The public landing page already exposes the composer; visible login/signup CTAs are the decisive signal.
    try:
        if page.locator('button:has-text("Log in"), button:has-text("Sign up")').count() > 0:
            return False
    except Exception:  # noqa: BLE001 - navigation/frame timing: fall through to composer detection
        pass
    return page.locator("textarea, input[type='text'], [contenteditable='true']").count() > 0


def login(account: str, timeout_s: int = 600) -> bool:
    from playwright.sync_api import sync_playwright

    with profile_lock(account), sync_playwright() as pw:
        ctx = launch(pw, account)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(FLOWMUSIC_URL)
        print("Chrome 창에서 Google 계정으로 Flow Music에 로그인하세요. 곡 입력창이 보이면 자동으로 닫힙니다.")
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
    """Open Flow Music briefly and read sign-in state. Does not print or persist email/user ids."""
    from playwright.sync_api import sync_playwright

    if not (profile_dir(account) / "Default").exists():
        return {"account": account, "profile": False, "logged_in": False}
    with profile_lock(account, wait_s=60), sync_playwright() as pw:
        ctx = launch(pw, account)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(FLOWMUSIC_URL, wait_until="domcontentloaded", timeout=60_000)
            time.sleep(5)
            return {"account": account, "profile": True, "logged_in": _signed_in(page)}
        finally:
            ctx.close()
