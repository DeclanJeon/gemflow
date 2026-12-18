"""Tiny subprocess runner used by the self-updater (injectable for tests)."""

from __future__ import annotations

import subprocess
from collections.abc import Callable

Runner = Callable[[list[str], dict[str, str], float], tuple[int, str, str]]


def subprocess_runner(argv: list[str], env: dict[str, str], timeout: float) -> tuple[int, str, str]:
    try:
        p = subprocess.run(argv, env=env or None, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except FileNotFoundError as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr
