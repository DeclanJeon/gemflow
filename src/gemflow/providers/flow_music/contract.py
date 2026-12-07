"""Versioned, redacted Flow Music UI/network contract cache."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gemflow import paths

SENSITIVE_KEYS = {
    "authorization", "cookie", "set-cookie", "x-goog-authuser", "access_token", "refresh_token", "id_token",
    "token", "api_key", "apikey", "key", "secret", "password", "email", "user_id", "userid", "sid", "session",
}
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
URL_SECRET = re.compile(r"([?&](?:access_token|refresh_token|id_token|token|api_key|key|secret|password)=)[^&#\s]+", re.I)


def default_contract_path() -> Path:
    return paths.data_dir() / "flowmusic-contract.json"


def _redact_string(v: str) -> str:
    return URL_SECRET.sub(r"\1<redacted>", EMAIL.sub("<redacted-email>", v))


def redact_schema(value: Any) -> Any:
    """Recursively remove credential-shaped keys and redact emails; keep structure/types, never secrets."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            kl = str(k).lower()
            if kl in SENSITIVE_KEYS or kl.endswith("token") or kl.endswith("cookie"):
                continue
            out[str(k)] = redact_schema(v)
        return out
    if isinstance(value, list):
        return [redact_schema(v) for v in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value


def key_tree(value: Any) -> Any:
    """JSON shape only: key names plus scalar type names; no values."""
    if isinstance(value, dict):
        return {str(k): key_tree(v) for k, v in value.items()}
    if isinstance(value, list):
        return [key_tree(value[0])] if value else []
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    return "string"


class ContractStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_contract_path()

    def save(self, contract: dict) -> None:
        c = redact_schema(dict(contract))
        c.setdefault("surface", "flow_music")
        c["captured_at"] = datetime.now(UTC).isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(c, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        tmp.replace(self.path)

    def load(self) -> dict | None:
        try:
            return json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError):
            return None

    def load_or_stale(self, build_id: str, locale: str, viewport: str) -> dict | None:
        c = self.load()
        if not c:
            return None
        if c.get("build_id") != build_id or c.get("locale") != locale or c.get("viewport") != viewport:
            return None
        return c


def validate_page_contract(page, contract: dict, only: set[str] | None = None) -> list[str]:
    """Return missing required actions. Role+accessible name are authoritative; bbox/CSS are not."""
    missing: list[str] = []
    for action, spec in (contract.get("actions") or {}).items():
        if only is not None and action not in only:
            continue
        role = spec.get("role")
        name = spec.get("name")
        if not role or not name:
            missing.append(action)
            continue
        try:
            loc = page.get_by_role(role, name=name)
            if loc.count() < 1:
                missing.append(action)
        except Exception:  # noqa: BLE001 - validation failure means drift, never click blindly
            missing.append(action)
    return missing
