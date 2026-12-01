"""systemd user timer that runs `gemflow updater run` every 30 minutes."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

NAME = "gemflow-gflow-update"


def unit_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user"


def render(exe: str) -> tuple[str, str]:
    path = f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin"
    service = f"""[Unit]
Description=gemflow: update gflow-cli to the latest verified GitHub release

[Service]
Type=oneshot
Environment=PATH={path}
ExecStart={exe} updater run
"""
    timer = f"""[Unit]
Description=gemflow: check gflow-cli releases every 30 minutes

[Timer]
OnCalendar=*:0/30
RandomizedDelaySec=120
Persistent=true

[Install]
WantedBy=timers.target
"""
    return service, timer


def _run(argv: list[str]) -> int:
    return subprocess.run(argv, check=False).returncode


def install(exe: str | None = None, unit_dir: Path | None = None, run: Callable[[list[str]], int] = _run) -> Path:
    exe = exe or shutil.which("gemflow") or "gemflow"
    d = unit_dir or globals()["unit_dir"]()
    d.mkdir(parents=True, exist_ok=True)
    service, timer = render(exe)
    (d / f"{NAME}.service").write_text(service)
    (d / f"{NAME}.timer").write_text(timer)
    run(["systemctl", "--user", "daemon-reload"])
    run(["systemctl", "--user", "enable", "--now", f"{NAME}.timer"])
    return d / f"{NAME}.timer"


def uninstall(run: Callable[[list[str]], int] = _run) -> None:
    run(["systemctl", "--user", "disable", "--now", f"{NAME}.timer"])
    for ext in ("service", "timer"):
        (unit_dir() / f"{NAME}.{ext}").unlink(missing_ok=True)
    run(["systemctl", "--user", "daemon-reload"])
