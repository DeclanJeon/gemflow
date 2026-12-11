"""Store generated files with a JSON sidecar next to each one."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path


def save(
    out_dir: Path,
    job_id: str,
    provider: str,
    src_files: list[Path],
    sidecar: dict,
    now: datetime | None = None,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    saved: list[Path] = []
    for i, src in enumerate(src_files, 1):
        suffix = "" if len(src_files) == 1 else f"_{i}"
        dest = out_dir / f"{stamp}_{job_id[:8]}_{provider}{suffix}{src.suffix.lower()}"
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        side = dest.with_name(dest.name + ".json")
        side.write_text(json.dumps({**sidecar, "file": dest.name}, ensure_ascii=False, indent=2, default=str))
        saved.append(dest)
    return saved


def sidecar_path(media: Path) -> Path:
    return media.with_name(media.name + ".json")


def load_sidecar(files: list[Path]) -> dict | None:
    for media in files:
        side = sidecar_path(Path(media))
        if not side.is_file():
            continue
        try:
            data = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        return data if isinstance(data, dict) else None
    return None


def copy_sidecar(src: Path, dest: Path) -> None:
    side_src = sidecar_path(src)
    if not side_src.is_file():
        return
    try:
        data = json.loads(side_src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    data["file"] = dest.name
    sidecar_path(dest).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
