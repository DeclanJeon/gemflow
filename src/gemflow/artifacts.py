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
