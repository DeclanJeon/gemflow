"""Settings: built-in defaults overlaid with ``<config_dir>/config.toml``."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from gemflow import human, paths


ACCOUNT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def validate_account_name(name: str) -> None:
    """Names become directory names and route keys (``provider:name:kind``): keep them boring."""
    if not ACCOUNT_NAME.fullmatch(name or ""):
        raise ValueError(f"계정 이름은 영문·숫자·-·_ 1~32자: {name!r}")


def accounts_file() -> Path:
    return paths.config_dir() / "accounts.toml"


def _toml_key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k, ensure_ascii=False)


def _default_order() -> dict[str, list[str]]:
    # Provider priority (first = tried first on every account). Images, one or several (asked for in a single
    # message), go to the Gemini web agent (gemini.google.com/agent) first; every video goes to Google Flow.
    # Video never falls back to the Gemini agent. Music uses the Gemini agent first and Flow Music second.
    return {"music": ["gemini_web", "flow_music"], "image": ["gemini_web", "flow"], "video": ["flow"]}


def _default_models() -> dict[str, str]:
    return {
        "music": "lyria-3.5",
        "music_clip": "lyria-3-clip-preview",
        "image": "gemini-nano-banana-3",
        "image_pro": "gemini-3-pro-image",
        "video": "gemini-omni-1.2-flash",
    }


@dataclass
class Settings:
    # Names of your Google accounts, primary first. Empty until you run `gemflow auth login --account NAME`
    # (or `gemflow accounts add NAME`); they are stored in <config_dir>/accounts.toml.
    accounts: list[str] = field(default_factory=list)
    order: dict[str, list[str]] = field(default_factory=_default_order)
    metered: dict[str, str] = field(
        default_factory=lambda: {"image": "aistudio"}
    )
    models: dict[str, str] = field(default_factory=_default_models)
    output_dir: Path = field(default_factory=paths.default_output_dir)
    approval_ttl_s: int = 900
    mcp_wait_s: int = 150
    # Gemini web surface: "agent" = gemini.google.com/agent (the persistent Gemini Agent thread, default);
    # "chat" = the legacy gemini.google.com/app new-chat flow with the 업로드 및 도구 menu.
    gemini_web_surface: str = "agent"
    # Google Flow (flow.google.com) driven in the browser by gemflow itself, with human-paced input (gemflow.human).
    flow_image_model: str = "Nano Banana 3"   # alias (nano3, nano-pro, nano2, nano2-lite) or the dropdown label
    flow_image_resolution: str = "2K"          # Nano Banana 3 only: 1K | 2K
    flow_video_model: str = "Omni 1.2 Flash"  # alias (omni, veo-lite) or the dropdown label
    flow_video_resolution: str = "720p"        # Omni only: 360p | 720p
    # Plain multi-image jobs falling back to the Flow agent. Off: it accepted requests but drew nothing (2/2 live).
    flow_agent_fallback: bool = False
    flow_max_credits: int = 100                # refuse a generation whose popover cost exceeds this
    flow_max_per_hour: int = human.HOURLY_CAP       # self-imposed hourly submit cap (a person does not generate non-stop)
    # Chat surface only: model mode used for generation ("" = leave whatever the account has). The agent surface
    # has no mode menu.
    gemini_web_mode: str = "자동 모드"
    submit_jitter_s: tuple[float, float] = (5.0, 15.0)
    quota_retry_hours: float = 5.0
    notify: bool = True

    # ---- account registry (accounts.toml, written by gemflow itself) ---------------
    def add_account(self, name: str) -> bool:
        """Register an account (appended = lower priority). Returns False if it already existed."""
        validate_account_name(name)
        added = name not in self.accounts
        if added:
            self.accounts.append(name)
        self._save_accounts()
        return added

    def remove_account(self, name: str) -> bool:
        if name not in self.accounts:
            return False
        self.accounts.remove(name)
        self._save_accounts()
        return True

    def _save_accounts(self) -> None:
        path = accounts_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# managed by gemflow (gemflow accounts ...); config.toml overrides these", f"accounts = {json.dumps(self.accounts, ensure_ascii=False)}"]
        path.write_text("\n".join(lines) + "\n")

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        s = cls()
        af = accounts_file()
        if af.is_file():
            reg = tomllib.loads(af.read_text())
            s.accounts = list(reg.get("accounts", []))
        path = path or paths.config_dir() / "config.toml"
        if not path.is_file():
            return s
        data = tomllib.loads(path.read_text())
        for key, val in data.items():
            if not hasattr(s, key):
                continue
            cur = getattr(s, key)
            if isinstance(cur, dict) and isinstance(val, dict):
                cur.update(val)
            elif key == "output_dir":
                s.output_dir = Path(val).expanduser()
            elif key == "submit_jitter_s":
                s.submit_jitter_s = (float(val[0]), float(val[1]))
            else:
                setattr(s, key, val)
        return s
