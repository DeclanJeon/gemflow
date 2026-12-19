#!/usr/bin/env python3
"""Deterministic router, spec validator, and per-project isolation helper for Google Flow Agent."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

SPEC_PATH = Path(__file__).resolve().parent.parent / "references" / "flow-agent-spec.json"
BASIC_IMAGE_ASPECTS = {"1:1", "16:9", "9:16", "4:3", "3:4"}
ANCHOR_NAME = ".flow-project.json"
DEFAULT_PROJECT_KEY = "default"
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
REQUIRED_KEYS = (
    "schema_version",
    "meta",
    "surfaces_and_modes",
    "settings_contract",
    "capabilities",
    "routing_matrix",
    "ui_contract",
)


def _gemflow_home() -> Path | None:
    val = os.environ.get("GEMFLOW_HOME", "").strip()
    return Path(val).expanduser() if val else None


def _config_dir() -> Path:
    home = _gemflow_home()
    return home / "config" if home else Path.home() / ".config" / "gemflow"


def _state_dir() -> Path:
    home = _gemflow_home()
    return home / "state" if home else Path.home() / ".local" / "state" / "gemflow"


def _is_uuid(value: str) -> bool:
    return bool(_UUID_RE.fullmatch((value or "").strip()))


def _normalize_project_key(value: str) -> str:
    key = (value or "").strip()
    if not key:
        raise ValueError("프로젝트 키가 비어 있습니다.")
    if _is_uuid(key):
        return key.lower()
    if ".." in key or not _SLUG_RE.fullmatch(key):
        raise ValueError(f"유효하지 않은 프로젝트 키: {value!r} (영문·숫자 시작, 영문·숫자·._- 1~64자 또는 UUID)")
    return key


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


def _registry_path(state_dir: Path, account: str) -> Path:
    return state_dir / f"flow-projects-{account}.json"


def _legacy_project_file(state_dir: Path, account: str) -> Path:
    return state_dir / f"flow-project-{account}.txt"


def _load_registry(state_dir: Path, account: str) -> dict[str, dict[str, str]]:
    rp = _registry_path(state_dir, account)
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
    if DEFAULT_PROJECT_KEY not in data:
        legacy = _legacy_project_file(state_dir, account)
        if legacy.is_file():
            pid = legacy.read_text(encoding="utf-8").strip()
            if _is_uuid(pid):
                data[DEFAULT_PROJECT_KEY] = {"id": pid.lower(), "title": "gemflow"}
    return data


def _find_anchor(start: Path | None = None) -> tuple[Path, dict[str, Any]] | None:
    cur = (start or Path.cwd()).resolve()
    for folder in (cur, *cur.parents):
        cand = folder / ANCHOR_NAME
        if cand.is_file():
            raw = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return cand, raw
    return None


def _write_anchor(
    directory: Path,
    project_key: str,
    flow_project_id: str | None = None,
    title: str | None = None,
) -> Path:
    key = _normalize_project_key(project_key)
    payload: dict[str, Any] = {"project_key": key, "title": (title or key).strip()}
    if flow_project_id:
        pid = flow_project_id.strip().lower()
        if not _is_uuid(pid):
            raise ValueError(f"유효하지 않은 Flow 프로젝트 UUID: {flow_project_id!r}")
        payload["flow_project_id"] = pid
    return _atomic_write_json(directory / ANCHOR_NAME, payload)


def _load_registered_accounts(config_dir: Path | None = None) -> list[str]:
    af = (config_dir or _config_dir()) / "accounts.toml"
    if not af.is_file():
        return []
    data = tomllib.loads(af.read_text(encoding="utf-8"))
    raw = data.get("accounts") or []
    return [str(a).strip() for a in raw if str(a).strip()]


def _load_local_config(config_dir: Path | None = None) -> dict[str, Any]:
    lf = (config_dir or _config_dir()) / "flow-agent.local.json"
    if not lf.is_file():
        return {}
    data = json.loads(lf.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _disabled_map(local_cfg: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in local_cfg.get("disabled_accounts") or []:
        if isinstance(entry, str) and entry.strip():
            out[entry.strip()] = "로컬 설정(flow-agent.local.json)에서 비활성화된 계정"
        elif isinstance(entry, dict):
            acct = str(entry.get("account") or "").strip()
            if acct:
                out[acct] = str(entry.get("reason") or "로컬 설정(flow-agent.local.json)에서 비활성화된 계정")
    return out


def _resolve_account(
    args: argparse.Namespace,
    registered: list[str],
    local_cfg: dict[str, Any],
) -> tuple[str | None, str | None]:
    if args.account and args.account.strip():
        return args.account.strip(), "cli:--account"
    for env_key in ("FLOW_AGENT_ACCOUNT", "GEMFLOW_ACCOUNT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val, f"env:{env_key}"
    local_default = str(local_cfg.get("default_account") or "").strip()
    if local_default:
        return local_default, "flow-agent.local.json"
    if registered:
        return registered[0], "accounts.toml"
    return None, None


def _resolve_project_info(
    args: argparse.Namespace,
    state_dir: Path,
    account: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Return (project_info, error_status)."""
    workspace = Path(args.workspace).expanduser() if args.workspace else Path.cwd()
    anchor = _find_anchor(workspace)
    anchor_path, anchor_data = (anchor[0], anchor[1]) if anchor else (None, None)

    project_key: str | None = None
    project_source: str | None = None
    if args.project and args.project.strip():
        try:
            project_key = _normalize_project_key(args.project)
        except ValueError as e:
            return {"status": "blocked", "reason": str(e)}, "blocked"
        project_source = "cli:--project"
        if not (anchor_data and str(anchor_data.get("project_key") or "").strip() == project_key):
            anchor_path, anchor_data = None, None
    elif anchor_data and str(anchor_data.get("project_key") or "").strip():
        try:
            project_key = _normalize_project_key(str(anchor_data["project_key"]))
        except ValueError as e:
            return {"status": "blocked", "reason": str(e)}, "blocked"
        project_source = f"anchor:{ANCHOR_NAME}"

    is_preprod_to_prod = args.scope == "preprod_to_prod" or (args.needs_images and args.needs_video)
    requires_isolation = bool(is_preprod_to_prod or args.preprod or args.series or args.multi_shot)

    if requires_isolation:
        if not project_key:
            return {
                "status": "needs_project",
                "account": account,
                "reason": (
                    "프리프로덕션·시리즈·멀티샷 작업은 다른 프로젝트와 섞이지 않도록 전용 프로젝트 키가 필요합니다. "
                    "`--project <slug>`를 넘기거나 작업 폴더에 `--init-project <slug>`로 `.flow-project.json`을 생성하세요."
                ),
            }, "needs_project"
        if project_key == DEFAULT_PROJECT_KEY and not args.allow_default_project:
            return {
                "status": "blocked",
                "account": account,
                "project_key": project_key,
                "reason": (
                    "프리프로덕션·시리즈·멀티샷 작업은 공용 'default' 프로젝트를 사용할 수 없습니다. "
                    "전용 `--project <slug>`를 지정하세요."
                ),
            }, "blocked"

    if not project_key:
        project_key = DEFAULT_PROJECT_KEY
        project_source = "default"

    reg = _load_registry(state_dir, account)
    flow_project_id: str | None = None
    if _is_uuid(project_key):
        flow_project_id = project_key
    elif project_key in reg:
        flow_project_id = reg[project_key]["id"]
    elif anchor_data and str(anchor_data.get("flow_project_id") or "").strip():
        cand = str(anchor_data["flow_project_id"]).strip().lower()
        if _is_uuid(cand):
            flow_project_id = cand

    url = f"https://flow.google.com/project/{flow_project_id}" if flow_project_id else "https://flow.google.com/"
    return {
        "project_key": project_key,
        "project_source": project_source,
        "project_registry": str(_registry_path(state_dir, account)),
        "flow_project_id": flow_project_id,
        "anchor_file": str(anchor_path) if anchor_path else None,
        "recommended_url": url,
    }, None


def load_spec(path: Path = SPEC_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_spec(spec: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in REQUIRED_KEYS if k not in spec]
    meta = spec.get("meta", {})
    resolution = meta.get("account_resolution", {})
    has_hardcoded = "required_account" in meta or "disallowed_accounts" in meta
    strategy = resolution.get("strategy")
    has_isolation = bool(meta.get("project_isolation", {}).get("anchor_file") == ANCHOR_NAME)
    valid = not missing and not has_hardcoded and strategy == "dynamic" and has_isolation
    return {
        "valid": valid,
        "schema_version": spec.get("schema_version"),
        "strategy": strategy,
        "has_hardcoded_accounts": has_hardcoded,
        "has_project_isolation": has_isolation,
        "missing_keys": missing,
    }


def _select_agent_mode(args: argparse.Namespace) -> str:
    if (
        args.multi_shot
        or args.narration
        or args.research
        or args.motion_graphics
        or (args.duration is not None and args.duration > 15)
    ):
        return "심층적 사고"
    return "표준"


def _with_account_checks(args: argparse.Namespace) -> tuple[dict[str, Any], int] | tuple[str, str, Path, Path]:
    cfg_dir = _config_dir()
    state_dir = _state_dir()
    registered = _load_registered_accounts(cfg_dir)
    local_cfg = _load_local_config(cfg_dir)
    disabled = _disabled_map(local_cfg)

    account, account_source = _resolve_account(args, registered, local_cfg)
    if not account:
        return {
            "status": "needs_account",
            "reason": "사용할 계정을 찾지 못했습니다. `gemflow auth login --account <NAME>`으로 등록하거나 `--account <NAME>` / `FLOW_AGENT_ACCOUNT`를 지정하세요.",
            "registry_path": str(cfg_dir / "accounts.toml"),
        }, 2

    if account in disabled:
        return {
            "status": "blocked",
            "account": account,
            "account_source": account_source,
            "reason": f"'{account}' 계정은 사용할 수 없습니다: {disabled[account]}",
        }, 2

    if registered and account not in registered and not args.allow_unregistered:
        return {
            "status": "blocked",
            "account": account,
            "account_source": account_source,
            "registered_accounts": registered,
            "reason": (
                f"'{account}' 계정은 accounts.toml에 등록되어 있지 않습니다 (등록됨: {', '.join(registered)}). "
                "활성 구독 계정만 사용하거나 의도적인 단독 프로필이면 --allow-unregistered를 지정하세요."
            ),
        }, 2

    return account, account_source or "unknown", cfg_dir, state_dir


def route_request(args: argparse.Namespace, spec: dict[str, Any]) -> tuple[dict[str, Any], int]:
    workspace = Path(args.workspace).expanduser().resolve() if args.workspace else Path.cwd().resolve()

    if args.init_project:
        try:
            key = _normalize_project_key(args.init_project)
            anchor_file = _write_anchor(workspace, key, flow_project_id=args.project_id, title=key)
        except ValueError as e:
            return {"status": "blocked", "reason": str(e)}, 2
        return {
            "status": "initialized",
            "project_key": key,
            "anchor_file": str(anchor_file),
            "flow_project_id": args.project_id.strip().lower() if args.project_id else None,
        }, 0

    acct_res = _with_account_checks(args)
    if len(acct_res) == 2:
        return acct_res
    account, account_source, _cfg_dir, state_dir = acct_res

    if args.list_projects:
        reg = _load_registry(state_dir, account)
        return {
            "status": "ok",
            "account": account,
            "project_registry": str(_registry_path(state_dir, account)),
            "projects": reg,
        }, 0

    if args.bind_project:
        if not args.project_id:
            return {"status": "blocked", "reason": "--bind-project에는 --project-id <UUID>가 필요합니다."}, 2
        try:
            key = _normalize_project_key(args.bind_project)
            pid = args.project_id.strip().lower()
            if not _is_uuid(pid):
                raise ValueError(f"유효하지 않은 Flow 프로젝트 UUID: {args.project_id!r}")
        except ValueError as e:
            return {"status": "blocked", "reason": str(e)}, 2
        reg = _load_registry(state_dir, account)
        title = "gemflow" if key == DEFAULT_PROJECT_KEY else key
        reg[key] = {"id": pid, "title": title}
        rp = _atomic_write_json(_registry_path(state_dir, account), reg)
        anchor = _find_anchor(workspace)
        anchor_updated: str | None = None
        if anchor and str(anchor[1].get("project_key") or "").strip() == key:
            anchor_updated = str(_write_anchor(anchor[0].parent, key, flow_project_id=pid, title=title))
        return {
            "status": "bound",
            "account": account,
            "project_key": key,
            "flow_project_id": pid,
            "project_registry": str(rp),
            "anchor_file": anchor_updated,
        }, 0

    lock_file = str(state_dir / "locks" / f"gemini-{account}.lock")
    warnings: list[str] = []
    if args.has_audio or args.narration:
        silent_pitfall = spec["settings_contract"]["general"]["controls"]["return_silent_videos"]["pitfall"]
        warnings.append(f"일반 > 무음 동영상 반환 스위치를 반드시 OFF(false)로 확인하세요: {silent_pitfall}")

    confirm_policy = spec["settings_contract"]["agent"]["confirm_before_generating"]["recommended_policy"]
    agent_mode = _select_agent_mode(args)

    base = {
        "status": "routed",
        "account": account,
        "account_source": account_source,
        "lock_file": lock_file,
        "warnings": warnings,
    }

    is_preprod_to_prod = args.scope == "preprod_to_prod" or (args.needs_images and args.needs_video)
    if is_preprod_to_prod:
        proj, err = _resolve_project_info(args, state_dir, account)
        if err:
            return proj, 2
        return {
            **base,
            **proj,
            "scope": "preprod_to_prod",
            "primary_surface": "flow_agent",
            "image_surface": "flow_agent",
            "video_surface": "flow_agent",
            "agent_mode": agent_mode,
            "recommended_steps": [
                "project_memory_setup",
                "preproduction_asset_pack",
                "video_generation_agent_or_multi_shot",
                "targeted_edit",
            ],
            "confirm_policy": confirm_policy,
        }, 0

    if args.task == "music":
        return {
            **base,
            "task": "music",
            "primary_surface": "gemini_web_agent",
            "fallback_surface": "flow_music",
            "command": "gemflow music",
        }, 0

    if args.task == "image":
        if args.direct or args.model or args.pro:
            proj, err = _resolve_project_info(args, state_dir, account)
            if err:
                return proj, 2
            return {
                **base,
                **proj,
                "task": "image",
                "primary_surface": "flow_direct",
                "direct_command": "/image",
            }, 0
        special_aspect = bool(args.aspect and args.aspect not in BASIC_IMAGE_ASPECTS)
        if args.preprod or args.series or args.count > 1 or args.resolution == "2K" or args.thinking or special_aspect:
            proj, err = _resolve_project_info(args, state_dir, account)
            if err:
                return proj, 2
            steps = ["project_memory_setup", "preproduction_asset_pack"] if (args.preprod or args.series) else ["preproduction_asset_pack"]
            return {
                **base,
                **proj,
                "task": "image",
                "primary_surface": "flow_agent",
                "agent_mode": "표준",
                "recommended_steps": steps,
                "confirm_policy": confirm_policy,
            }, 0
        return {
            **base,
            "task": "image",
            "primary_surface": "gemini_web_agent",
            "fallback_surface": "flow_direct",
            "command": "gemflow image",
        }, 0

    # Default: video task
    proj, err = _resolve_project_info(args, state_dir, account)
    if err:
        return proj, 2
    if args.direct or args.start_frame or args.end_frame or (args.exact_duration and args.model):
        cmd = "/animate" if (args.start_frame or args.end_frame) else "/video"
        return {
            **base,
            **proj,
            "task": "video",
            "primary_surface": "flow_direct",
            "direct_command": cmd,
        }, 0

    return {
        **base,
        **proj,
        "task": "video",
        "primary_surface": "flow_agent",
        "fallback_surface": "flow_direct_then_gemini_web",
        "agent_mode": agent_mode,
        "confirm_policy": confirm_policy,
    }, 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Route media requests according to flow-agent-spec.json")
    p.add_argument("--validate-spec", action="store_true", help="Validate flow-agent-spec.json and exit")
    p.add_argument("--init-project", default=None, help="Write .flow-project.json in --workspace (or cwd)")
    p.add_argument("--bind-project", default=None, help="Bind a Flow project UUID to project_key in registry")
    p.add_argument("--project-id", default=None, help="Flow project UUID for --init-project or --bind-project")
    p.add_argument("--list-projects", action="store_true", help="List registered Flow projects for account")
    p.add_argument("--project", default=None, help="Flow project key or UUID for isolation")
    p.add_argument("--workspace", default=None, help="Workspace directory to look up .flow-project.json")
    p.add_argument("--allow-default-project", action="store_true", help="Allow shared 'default' project for preprod/series")
    p.add_argument("--task", choices=["video", "image", "music"], default="video")
    p.add_argument("--scope", choices=["single", "preprod_to_prod"], default="single")
    p.add_argument("--account", default=None)
    p.add_argument("--allow-unregistered", action="store_true")
    p.add_argument("--needs-images", action="store_true")
    p.add_argument("--needs-video", action="store_true")
    p.add_argument("--preprod", action="store_true")
    p.add_argument("--series", action="store_true")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--resolution", choices=["1K", "2K"], default=None)
    p.add_argument("--aspect", default=None)
    p.add_argument("--multi-shot", action="store_true")
    p.add_argument("--narration", action="store_true")
    p.add_argument("--has-audio", action="store_true")
    p.add_argument("--research", action="store_true")
    p.add_argument("--motion-graphics", action="store_true")
    p.add_argument("--duration", type=int, default=None)
    p.add_argument("--direct", action="store_true")
    p.add_argument("--exact-duration", action="store_true")
    p.add_argument("--start-frame", default=None)
    p.add_argument("--end-frame", default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--pro", action="store_true")
    p.add_argument("--thinking", default=None)
    p.add_argument("--json", action="store_true", help="Emit JSON output")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    spec = load_spec()
    if args.validate_spec:
        res = validate_spec(spec)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["valid"] else 1
    result, code = route_request(args, spec)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[{result['status']}] surface={result.get('primary_surface', '-')} account={result.get('account', '-')} project={result.get('project_key', '-')}")
        if result.get("reason"):
            print(result["reason"])
        for w in result.get("warnings", []):
            print(f"WARNING: {w}")
    return code


if __name__ == "__main__":
    sys.exit(main())
