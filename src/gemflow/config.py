"""Settings: built-in defaults overlaid with ``<config_dir>/config.toml``."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from gemflow import paths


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
    # Provider priority (first = tried first on every account). Vector art and video belong on Flow;
    # music belongs on Flow Music first, with the Gemini app as the final subscription fallback.
    # Images try the Gemini app (gemini.google.com) first and fall back to Flow when Gemini cannot make them.
    # Video stays Flow/gflow-first: the Gemini app's video controls differ too much to be a silent substitute.
    return {"music": ["flow_music", "gemini_web"], "image": ["gemini_web", "flow"], "video": ["flow"]}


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
    # Names of your Google accounts, primary first. Empty until you run `gemflow auth import|login --account NAME`
    # (or `gemflow accounts add NAME`); they are stored in <config_dir>/accounts.toml.
    accounts: list[str] = field(default_factory=list)
    gflow_profiles: dict[str, str] = field(default_factory=dict)
    order: dict[str, list[str]] = field(default_factory=_default_order)
    metered: dict[str, str] = field(
        default_factory=lambda: {"image": "aistudio", "video": "aistudio"}
    )
    models: dict[str, str] = field(default_factory=_default_models)
    output_dir: Path = field(default_factory=paths.default_output_dir)
    approval_ttl_s: int = 900
    mcp_wait_s: int = 150
    gate_wait_s: float = 900.0
    flow_max_credits: int = 100
    # Seconds to keep between two Flow submissions on the same account (random in [lo, hi]). Closely spaced
    # bursts are what triggered Flow's PUBLIC_ERROR_UNUSUAL_ACTIVITY refusals.
    flow_submit_gap_s: tuple[float, float] = (30.0, 60.0)
    flow_headed_retry: bool = True
    # Flow Tools: "Image Extract" (Nano Banana 3 layer decomposition) template id, and the project to open tools in
    # ("" = the first project on flow.google.com).
    flow_image_extract_tool: str = "619edd60-ed09-4302-a567-2acbd7a59006"
    flow_tools_project: str = ""  # an image that hit a UI selector drift is retried once in a visible browser
    flow_image_model: str = "nano3"  # Nano Banana 3 (gflow alias); "latest" = newest non-lite in gflow's catalog
    # Gemini web model mode used for generation ("" = leave whatever the account has). The mode is saved on the
    # account, and e.g. "심층 분석 (Neon)" cannot call the music/video tools, so we pin one and restore the old one.
    gemini_web_mode: str = "자동 모드"
    flow_video_model: str = "omni-1.2-flash"  # pinned: without --model gflow uses the account's last UI selection
    # Narration voice for `gemflow compose --voiceover-text` (edge-tts provider). Korean by default;
    # `edge-tts --list-voices` shows the others. Flow credits are never used for narration.
    narrate_voice: str = "ko-KR-SunHiNeural"
    submit_jitter_s: tuple[float, float] = (5.0, 15.0)
    quota_retry_hours: float = 5.0
    notify: bool = True
    gflow_bin: str = ""  # "" = the gflow installed together with gemflow (see gemflow.gflow_bin); else a path

    def gflow_profile(self, account: str) -> str:
        return self.gflow_profiles.get(account, account)

    # ---- account registry (accounts.toml, written by gemflow itself) ---------------
    def add_account(self, name: str, gflow_profile: str | None = None) -> bool:
        """Register an account (appended = lower priority). Returns False if it already existed."""
        validate_account_name(name)
        added = name not in self.accounts
        if added:
            self.accounts.append(name)
        if gflow_profile and gflow_profile != name:
            self.gflow_profiles[name] = gflow_profile
        elif gflow_profile == name:
            self.gflow_profiles.pop(name, None)
        self._save_accounts()
        return added

    def remove_account(self, name: str) -> bool:
        if name not in self.accounts:
            return False
        self.accounts.remove(name)
        self.gflow_profiles.pop(name, None)
        self._save_accounts()
        return True

    def _save_accounts(self) -> None:
        path = accounts_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# managed by gemflow (gemflow accounts ...); config.toml overrides these", f"accounts = {json.dumps(self.accounts, ensure_ascii=False)}"]
        used = {k: v for k, v in self.gflow_profiles.items() if k in self.accounts}
        if used:
            lines += ["", "[gflow_profiles]"]
            lines += [f"{_toml_key(k)} = {json.dumps(v, ensure_ascii=False)}" for k, v in used.items()]
        path.write_text("\n".join(lines) + "\n")

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        s = cls()
        af = accounts_file()
        if af.is_file():
            reg = tomllib.loads(af.read_text())
            s.accounts = list(reg.get("accounts", []))
            s.gflow_profiles = dict(reg.get("gflow_profiles", {}))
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
            elif key == "flow_submit_gap_s":
                s.flow_submit_gap_s = (float(val[0]), float(val[1]))
            else:
                setattr(s, key, val)
        return s
