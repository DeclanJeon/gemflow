"""Which gflow gemflow drives, and how to install a specific version of it.

gflow-cli is a dependency of gemflow, so ``pip/uv install gemflow`` puts a ``gflow`` executable next to
gemflow's own interpreter. That copy is preferred; ``gflow_bin`` in config.toml overrides it, and a gflow
found on PATH is the fallback for unusual installs.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from gemflow.config import Settings


def _bundled_candidate() -> Path:
    return Path(sys.executable).parent / ("gflow.exe" if os.name == "nt" else "gflow")


def resolve(settings: Settings) -> str:
    if settings.gflow_bin:
        return settings.gflow_bin
    bundled = _bundled_candidate()
    if bundled.is_file():
        return str(bundled)
    return shutil.which("gflow") or "gflow"


def is_bundled(settings: Settings) -> bool:
    exe = Path(resolve(settings))
    return exe.is_file() and exe.parent == Path(sys.executable).parent


def install_argv(version: str, settings: Settings) -> list[str]:
    """Command that installs gflow-cli==version into the environment the chosen gflow lives in."""
    if is_bundled(settings):
        return ["uv", "pip", "install", "--python", sys.executable, f"gflow-cli=={version}"]
    return ["uv", "tool", "install", f"gflow-cli=={version}", "--force"]
