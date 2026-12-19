#!/usr/bin/env python3
"""Deterministic router and spec validator for Google Flow Agent (portable)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

SPEC_PATH = Path(__file__).resolve().parent.parent / "references" / "flow-agent-spec.json"
BASIC_IMAGE_ASPECTS = {"1:1", "16:9", "9:16", "4:3", "3:4"}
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


def load_spec(path: Path = SPEC_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_spec(spec: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in REQUIRED_KEYS if k not in spec]
    meta = spec.get("meta", {})
    resolution = meta.get("account_resolution", {})
    has_hardcoded = "required_account" in meta or "disallowed_accounts" in meta
    strategy = resolution.get("strategy")
    valid = not missing and not has_hardcoded and strategy == "dynamic"
    return {
        "valid": valid,
        "schema_version": spec.get("schema_version"),
        "strategy": strategy,
        "has_hardcoded_accounts": has_hardcoded,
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


def route_request(args: argparse.Namespace, spec: dict[str, Any]) -> tuple[dict[str, Any], int]:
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
        return {
            **base,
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
            return {
                **base,
                "task": "image",
                "primary_surface": "flow_direct",
                "direct_command": "/image",
            }, 0
        special_aspect = bool(args.aspect and args.aspect not in BASIC_IMAGE_ASPECTS)
        if args.preprod or args.series or args.count > 1 or args.resolution == "2K" or args.thinking or special_aspect:
            steps = ["project_memory_setup", "preproduction_asset_pack"] if (args.preprod or args.series) else ["preproduction_asset_pack"]
            return {
                **base,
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
    if args.direct or args.start_frame or args.end_frame or (args.exact_duration and args.model):
        cmd = "/animate" if (args.start_frame or args.end_frame) else "/video"
        return {
            **base,
            "task": "video",
            "primary_surface": "flow_direct",
            "direct_command": cmd,
        }, 0

    return {
        **base,
        "task": "video",
        "primary_surface": "flow_agent",
        "fallback_surface": "flow_direct_then_gemini_web",
        "agent_mode": agent_mode,
        "confirm_policy": confirm_policy,
    }, 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Route media requests according to flow-agent-spec.json")
    p.add_argument("--validate-spec", action="store_true", help="Validate flow-agent-spec.json and exit")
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
        print(f"[{result['status']}] surface={result.get('primary_surface', '-')} account={result.get('account', '-')}")
        if result.get("reason"):
            print(result["reason"])
        for w in result.get("warnings", []):
            print(f"WARNING: {w}")
    return code


if __name__ == "__main__":
    sys.exit(main())
