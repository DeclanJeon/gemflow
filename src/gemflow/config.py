"""Settings: built-in defaults overlaid with ``<config_dir>/config.toml``."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from gemflow import paths


def _default_order() -> dict[str, list[str]]:
    return {"music": ["gemini_web"], "image": ["flow", "gemini_web"], "video": ["flow", "gemini_web"]}


def _default_models() -> dict[str, str]:
    return {
        "music": "lyria-3.5",
        "music_clip": "lyria-3-clip-preview",
        "image": "gemini-nano-banana-2.1",
        "image_pro": "gemini-3-pro-image",
        "video": "gemini-omni-1.2-flash",
    }


@dataclass
class Settings:
    accounts: list[str] = field(default_factory=lambda: ["main", "backup"])
    gflow_profiles: dict[str, str] = field(default_factory=dict)
    order: dict[str, list[str]] = field(default_factory=_default_order)
    metered: dict[str, str] = field(
        default_factory=lambda: {"music": "aistudio", "image": "aistudio", "video": "aistudio"}
    )
    models: dict[str, str] = field(default_factory=_default_models)
    output_dir: Path = field(default_factory=paths.default_output_dir)
    approval_ttl_s: int = 900
    mcp_wait_s: int = 150
    gate_wait_s: float = 900.0
    flow_max_credits: int = 100
    flow_image_model: str = "nano2"
    # Gemini web model mode used for generation ("" = leave whatever the account has). The mode is saved on the
    # account, and e.g. "심층 분석 (Neon)" cannot call the music/video tools, so we pin one and restore the old one.
    gemini_web_mode: str = "자동 모드"
    flow_video_model: str = "omni-1.2-flash"  # pinned: without --model gflow uses the account's last UI selection
    submit_jitter_s: tuple[float, float] = (5.0, 15.0)
    quota_retry_hours: float = 5.0
    notify: bool = True
    gflow_bin: str = "gflow"

    def gflow_profile(self, account: str) -> str:
        return self.gflow_profiles.get(account, account)

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        s = cls()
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
