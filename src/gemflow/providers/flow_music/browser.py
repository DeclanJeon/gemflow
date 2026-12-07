"""Headed system-Chrome persistent context for Flow Music, one process per account/profile."""

from __future__ import annotations

import contextlib
import fcntl
import os
import random
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from gemflow import paths

FLOWMUSIC_URL = "https://www.flowmusic.app/"
VIEWPORT = {"width": 1440, "height": 960}


class ProfileBusy(RuntimeError):
    pass


def profile_dir(account: str) -> Path:
    return paths.data_dir() / "profiles-flowmusic" / account


@contextlib.contextmanager
def profile_lock(account: str, wait_s: float = 0) -> Iterator[None]:
    lock_path = paths.ensure(paths.state_dir() / "locks") / f"flowmusic-{account}.lock"
    fh = open(lock_path, "w")  # noqa: SIM115
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                fh.close()
                raise ProfileBusy(f"Flow Music 프로필 '{account}' 사용 중") from None
            time.sleep(2)
    try:
        fh.write(str(os.getpid()))
        fh.flush()
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def _pace_file(account: str) -> Path:
    return paths.ensure(paths.state_dir() / "pace") / f"flowmusic-{account}.ts"


def pace(account: str, lo: float, hi: float, state: Path | None = None, now=time.time, sleep=time.sleep,
         rand=random.uniform) -> float:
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


def kill_argv(account: str) -> list[str]:
    return ["pkill", "-f", f"--user-data-dir={profile_dir(account)}"]


def _kill(account: str) -> None:
    subprocess.run(kill_argv(account), check=False)


@contextlib.contextmanager
def watchdog(account: str, limit_s: float, kill=_kill) -> Iterator[None]:
    timer = threading.Timer(limit_s, kill, args=(account,))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


def jitter(base_ms: float) -> float:
    return base_ms * random.uniform(0.75, 1.25) / 1000


def launch(pw, account: str, headless: bool = False):
    pdir = profile_dir(account)
    pdir.mkdir(parents=True, exist_ok=True)
    tmp = paths.ensure(paths.data_dir() / "tmp")
    ctx = pw.chromium.launch_persistent_context(
        str(pdir),
        env={**os.environ, "TMPDIR": str(tmp)},
        channel="chrome",
        headless=headless,
        viewport=VIEWPORT,
        locale=os.environ.get("GEMFLOW_LOCALE", "en-US"),
        accept_downloads=True,
        downloads_path=str(paths.ensure(tmp / "downloads-flowmusic")),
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
