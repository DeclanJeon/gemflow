"""Per-project Flow isolation: registry (per account) + workspace anchor (.flow-project.json)."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from gemflow import paths

ANCHOR_NAME = ".flow-project.json"
DEFAULT_KEY = "default"
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def is_uuid(value: str) -> bool:
    return bool(_UUID_RE.fullmatch((value or "").strip()))


def normalize_project_key(value: str) -> str:
    """Validate and normalize a Flow project key (safe slug or UUID)."""
    key = (value or "").strip()
    if not key:
        raise ValueError("프로젝트 키가 비어 있음")
    if is_uuid(key):
        return key.lower()
    if ".." in key or not _SLUG_RE.fullmatch(key):
        raise ValueError(f"유효하지 않은 프로젝트 키: {value!r} (영문·숫자 시작, 영문·숫자·._- 1~64자 또는 UUID)")
    return key


def legacy_project_file(account: str) -> Path:
    return paths.ensure(paths.state_dir()) / f"flow-project-{account}.txt"


def registry_path(account: str) -> Path:
    return paths.ensure(paths.state_dir()) / f"flow-projects-{account}.json"


def _atomic_write_json(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def load_registry(account: str) -> dict[str, dict[str, str]]:
    """Load the per-account Flow project map, seeding 'default' from legacy txt if present."""
    rp = registry_path(account)
    data: dict[str, dict[str, str]] = {}
    if rp.is_file():
        raw = json.loads(rp.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, dict) and v.get("id"):
                    data[str(k)] = {
                        "id": str(v["id"]).strip(),
                        "title": str(v.get("title") or k).strip(),
                    }
    if DEFAULT_KEY not in data:
        legacy = legacy_project_file(account)
        if legacy.is_file():
            pid = legacy.read_text(encoding="utf-8").strip()
            if is_uuid(pid):
                data[DEFAULT_KEY] = {"id": pid.lower(), "title": "gemflow"}
    return data


def save_registry(account: str, data: dict[str, dict[str, str]]) -> Path:
    return _atomic_write_json(registry_path(account), data)


def find_anchor(start: Path | None = None) -> tuple[Path, dict[str, Any]] | None:
    """Walk upward from start (or cwd) looking for .flow-project.json."""
    cur = (start or Path.cwd()).resolve()
    for folder in (cur, *cur.parents):
        cand = folder / ANCHOR_NAME
        if cand.is_file():
            raw = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return cand, raw
    return None


def write_anchor(
    directory: Path,
    project_key: str,
    flow_project_id: str | None = None,
    title: str | None = None,
) -> Path:
    key = normalize_project_key(project_key)
    payload: dict[str, Any] = {
        "project_key": key,
        "title": (title or key).strip(),
    }
    if flow_project_id:
        pid = flow_project_id.strip().lower()
        if not is_uuid(pid):
            raise ValueError(f"유효하지 않은 Flow 프로젝트 UUID: {flow_project_id!r}")
        payload["flow_project_id"] = pid
    return _atomic_write_json(directory / ANCHOR_NAME, payload)


def resolve_project(
    req_project: str | None = None,
    start: Path | None = None,
) -> tuple[str, Path | None, dict[str, Any] | None]:
    """Return (project_key, anchor_path, anchor_data) using explicit arg -> anchor file -> 'default'."""
    if req_project and req_project.strip():
        key = normalize_project_key(req_project)
        anchor = find_anchor(start)
        if anchor and str(anchor[1].get("project_key") or "").strip() == key:
            return key, anchor[0], anchor[1]
        return key, None, None
    anchor = find_anchor(start)
    if anchor:
        raw_key = str(anchor[1].get("project_key") or "").strip()
        if raw_key:
            return normalize_project_key(raw_key), anchor[0], anchor[1]
    return DEFAULT_KEY, None, None


def get_project_entry(
    account: str,
    project_key: str,
    anchor_data: dict[str, Any] | None = None,
) -> dict[str, str] | None:
    """Resolve saved {id, title} for project_key from registry, explicit UUID, or anchor."""
    if is_uuid(project_key):
        return {"id": project_key.lower(), "title": ""}
    reg = load_registry(account)
    if project_key in reg:
        return reg[project_key]
    if anchor_data and str(anchor_data.get("project_key") or "").strip() == project_key:
        apid = str(anchor_data.get("flow_project_id") or "").strip()
        if is_uuid(apid):
            return {"id": apid.lower(), "title": str(anchor_data.get("title") or project_key).strip()}
    return None


def record_project(
    account: str,
    project_key: str,
    pid: str,
    title: str | None = None,
    anchor_path: Path | None = None,
) -> None:
    """Persist UUID for project_key in the per-account registry (and matching anchor file if given)."""
    key = normalize_project_key(project_key)
    norm_pid = pid.strip().lower()
    if not is_uuid(norm_pid):
        raise ValueError(f"유효하지 않은 Flow 프로젝트 UUID: {pid!r}")
    reg = load_registry(account)
    resolved_title = (title or ("gemflow" if key == DEFAULT_KEY else key)).strip()
    reg[key] = {"id": norm_pid, "title": resolved_title}
    save_registry(account, reg)
    if anchor_path is not None and anchor_path.is_file():
        write_anchor(anchor_path.parent, key, flow_project_id=norm_pid, title=resolved_title)
    if key == DEFAULT_KEY:
        legacy_project_file(account).write_text(norm_pid, encoding="utf-8")
