"""Headed system-Chrome persistent context for Gemini web, one process per profile."""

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


def kill_argv(account: str) -> list[str]:
    return ["pkill", "-f", f"--user-data-dir={profile_dir(account)}"]


def _kill(account: str) -> None:
    subprocess.run(kill_argv(account), check=False)


@contextlib.contextmanager
def watchdog(account: str, limit_s: float, kill=_kill) -> Iterator[None]:
    """Hard wall-clock cap for one browser session.

    Playwright's sync API is not thread-safe, so on expiry we kill this profile's Chrome from outside;
    the blocked Playwright call then raises in the worker thread. Cancelled on normal exit.
    """
    timer = threading.Timer(limit_s, kill, args=(account,))
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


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


_PASTE_JS = """
async ({sel, files}) => {
  const el = document.querySelector(sel) || document.activeElement;
  if (!el) return {ok: false, why: 'no target'};
  el.focus();
  const dt = new DataTransfer();
  for (const f of files) {
    const bin = Uint8Array.from(atob(f.b64), c => c.charCodeAt(0));
    dt.items.add(new File([bin], f.name, {type: f.type, lastModified: Date.now()}));
  }
  const ev = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
  const notCancelled = el.dispatchEvent(ev);
  return {ok: true, handled: !notCancelled, n: dt.files.length};
}
"""


def paste_files(page, target_selector: str, paths) -> bool:
    """Copy local files into the page the way a user would (select file, Ctrl+C, Ctrl+V in the composer).

    The files are wrapped in a ``DataTransfer`` and delivered as a ``paste`` event on the composer, so no OS file
    chooser or OS clipboard is involved (works headless and on Wayland). Returns False when the page did not
    take the paste (caller falls back to the file chooser).
    """
    import base64
    import mimetypes

    files = []
    for p in paths:
        p = Path(p)
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        files.append({"name": p.name, "type": mime, "b64": base64.b64encode(p.read_bytes()).decode()})
    res = page.evaluate(_PASTE_JS, {"sel": target_selector, "files": files})
    return bool(res.get("ok") and res.get("handled"))
