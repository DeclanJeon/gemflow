"""Filesystem locations. ``GEMFLOW_HOME`` relocates everything (tests, sandboxes)."""

from __future__ import annotations

import os
from pathlib import Path


def _home() -> Path | None:
    v = os.environ.get("GEMFLOW_HOME")
    return Path(v).expanduser() if v else None


def config_dir() -> Path:
    h = _home()
    return h / "config" if h else Path.home() / ".config" / "gemflow"


def state_dir() -> Path:
    h = _home()
    return h / "state" if h else Path.home() / ".local" / "state" / "gemflow"


def data_dir() -> Path:
    h = _home()
    return h / "data" if h else Path.home() / ".local" / "share" / "gemflow"


def default_output_dir() -> Path:
    h = _home()
    return h / "output" if h else Path.home() / "gemflow-output"


def db_path() -> Path:
    return state_dir() / "gemflow.db"


def profiles_dir() -> Path:
    return data_dir() / "profiles"


def ensure(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p
