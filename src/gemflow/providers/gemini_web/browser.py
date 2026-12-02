"""Headed system-Chrome persistent context for Gemini web, one process per profile."""

from __future__ import annotations

import contextlib
import fcntl
import os
import random
import time
from collections.abc import Iterator
from pathlib import Path

from gemflow import paths

GEMINI_URL = "https://gemini.google.com/app"
VIEWPORT = {"width": 1440, "height": 960}


class ProfileBusy(RuntimeError):
    pass


def profile_dir(account: str) -> Path:
    return paths.profiles_dir() / account


@contextlib.contextmanager
def profile_lock(account: str, wait_s: float = 0) -> Iterator[None]:
    lock_path = paths.ensure(paths.state_dir() / "locks") / f"gemini-{account}.lock"
    fh = open(lock_path, "w")  # noqa: SIM115
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                fh.close()
                raise ProfileBusy(f"Gemini 웹 프로필 '{account}' 사용 중") from None
            time.sleep(2)
    try:
        fh.write(str(os.getpid()))
        fh.flush()
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def _pace_file(account: str) -> Path:
    return paths.ensure(paths.state_dir() / "pace") / f"gemini-{account}.ts"


def pace(account: str, lo: float, hi: float, state: Path | None = None, now=time.time, sleep=time.sleep,
         rand=random.uniform) -> float:
    """Sleep so consecutive submits from ANY process are >= a random lo..hi apart. Returns seconds slept."""
    f = state or _pace_file(account)
    try:
        last = float(f.read_text())
    except (OSError, ValueError):
        return 0.0
    wait = rand(lo, hi) - (now() - last)
    if wait > 0:
        sleep(wait)
        return wait
    return 0.0


def mark_submit(account: str, state: Path | None = None, now=time.time) -> None:
    (state or _pace_file(account)).write_text(str(now()))


def jitter(base_ms: float) -> float:
    """±25% around base, in seconds."""
    return base_ms * random.uniform(0.75, 1.25) / 1000


def launch(pw, account: str, headless: bool = False):
    pdir = profile_dir(account)
    pdir.mkdir(parents=True, exist_ok=True)
    # /tmp is a RAM-backed, quota-limited tmpfs shared with other agents: keep Chrome's temp files in $HOME.
    tmp = paths.ensure(paths.data_dir() / "tmp")
    ctx = pw.chromium.launch_persistent_context(
        str(pdir),
        env={**os.environ, "TMPDIR": str(tmp)},
        channel="chrome",
        headless=headless,
        viewport=VIEWPORT,
        locale=os.environ.get("GEMFLOW_LOCALE", "ko-KR"),
        accept_downloads=True,
        downloads_path=str(paths.ensure(tmp / "downloads")),
        ignore_default_args=["--enable-automation", "--no-sandbox"],
        args=[
            "--disable-blink-features=AutomationControlled",
            "--password-store=basic",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=CloudSyncedFolderChecker",
        ],
    )
    ctx.add_init_script("Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
    return ctx
