"""Cross-process gate between running jobs (shared) and the gflow updater (exclusive)."""

from __future__ import annotations

import contextlib
import fcntl
import time
from collections.abc import Iterator

from gemflow import paths


class GateBusy(RuntimeError):
    pass


def _open():
    return open(paths.ensure(paths.state_dir()) / "update-gate.lock", "a")  # noqa: SIM115


@contextlib.contextmanager
def job_gate(wait_s: float = 0) -> Iterator[None]:
    """Held (shared) for the whole life of a job. Waits while an update is installing."""
    fh = _open()
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                fh.close()
                raise GateBusy("gflow 업데이트 중") from None
            time.sleep(0.2)
    try:
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


@contextlib.contextmanager
def update_window() -> Iterator[None]:
    """Exclusive: only if no job is running. New jobs wait until it is released."""
    fh = _open()
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise GateBusy("작업 진행 중") from None
    try:
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()
