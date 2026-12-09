"""Google Flow via the installed gflow CLI. We parse only its ``--json`` contract.

Never import gflow internals: they change release to release.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from gemflow import gflow_bin
from gemflow.config import Settings
from gemflow.domain import (
    AuthRequired,
    Blocked,
    ContentRefused,
    GenRequest,
    Outcome,
    QuotaExhausted,
    Success,
    Transient,
    UiDrift,
    Unsupported,
)

# Commands/options we depend on. The updater verifies each one is still in `--help`.
CONTRACT: dict[tuple[str, str], list[str]] = {
    ("image", "t2i"): ["--model", "--aspect", "--count", "--out", "--profile", "--json"],
    ("image", "i2i"): ["--ref", "--model", "--aspect", "--count", "--out", "--profile", "--json"],
    ("video", "t2v"): ["--model", "--aspect", "--duration", "--profile", "--max-credits", "--out-dir", "--json"],
    ("video", "i2v"): ["--model", "--initial-frame", "--aspect", "--duration", "--profile", "--max-credits",
                       "--out-dir", "--json"],
    ("video", "r2v"): ["--ref", "--model", "--aspect", "--duration", "--profile", "--max-credits",
                       "--out-dir", "--json"],
}

VIDEO_R2V_CAPS: dict[str, int] = {
    "omni-1.2-flash": 7,
    "omni_1_2_flash": 7,
    "omni-1.2": 7,
    "omni-flash": 7,
    "omni_flash": 7,
    "veo-lite": 3,
    "veo_3_1_lite": 3,
    "veo-fast": 3,
    "veo_3_1_fast": 3,
    "veo-lite-lp": 3,
    "veo_3_1_lite_lower_priority": 3,
    "veo-quality": 0,
    "veo_3_1_quality": 0,
}

IMAGE_ASPECTS = {"9:16", "16:9", "1:1", "4:3", "3:4"}
VIDEO_ASPECTS = {"9:16", "16:9"}

FLOW_IMAGE_MODEL_LATEST = "latest"
FLOW_IMAGE_MODEL_FALLBACK = "nano2"


def _label_version(label: str) -> tuple[int, int] | None:
    m = re.search(r"nano\s+banana\s+(\d+)(?:\.(\d+))?", label, re.I)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2) or 0)


def _alias_version(alias: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"nano-?(\d+)(?:[.-](\d+))?", alias.strip().lower())
    if not m:
        return None
    digits, minor = m.group(1), m.group(2)
    if minor is not None:
        return int(digits), int(minor)
    if digits == "21":
        return 2, 1
    return int(digits), 0


def select_latest_flow_image_model(catalog: dict | None) -> str | None:
    if not isinstance(catalog, dict):
        return None
    models = ((catalog.get("image") or {}).get("models") or [])
    best: tuple[tuple[int, int], str] | None = None
    for model in models:
        if not isinstance(model, dict):
            continue
        label = str(model.get("label") or "")
        if "lite" in label.lower():
            continue
        version = _label_version(label)
        aliases = [str(a) for a in (model.get("aliases") or []) if a]
        if version is None:
            version = next((v for a in aliases if (v := _alias_version(a)) is not None), None)
        if version is None or not aliases:
            continue
        if best is None or version > best[0]:
            best = version, aliases[0]
    return best[1] if best else None


def resolve_flow_image_model(catalog: dict | None, configured: str) -> str:
    if configured != FLOW_IMAGE_MODEL_LATEST:
        return configured
    return select_latest_flow_image_model(catalog) or FLOW_IMAGE_MODEL_FALLBACK


_BY_TYPE: dict[str, type] = {
    "rate-limit": QuotaExhausted,
    "insufficient-credits": QuotaExhausted,
    "waf-rejection": Blocked,
    "recaptcha-mint": Blocked,
    "auth-expired": AuthRequired,
    "auth-missing": AuthRequired,
    "aisandbox-auth": AuthRequired,
    "flow-account-chooser": AuthRequired,
    "ui-selector-drift": UiDrift,
    "flow-app": UiDrift,
    "flow-agent-ui": UiDrift,
    "wire-format": UiDrift,
    "bad-parameter": UiDrift,  # we built a bad command: a bug or a changed contract
    "content-policy": ContentRefused,
    "ui-mode-unavailable": Unsupported,
    "flow-host-migrated": Unsupported,
    "model-mode-incompatibility": Unsupported,
    "video-model-selection": Unsupported,
    "flow-access-unavailable": Unsupported,
    "profile-locked": Unsupported,  # another process holds the profile: try the next path
    "network": Transient,
    "transport-timeout": Transient,
    "media-download": Transient,
    "credit-cap-exceeded": UiDrift,
}
_BY_EXIT: dict[int, type] = {40: QuotaExhausted, 3: AuthRequired, 10: Blocked, 23: UiDrift, 41: ContentRefused}

Runner = Callable[[list[str], dict[str, str], float], tuple[int, str, str]]


def subprocess_runner(argv: list[str], env: dict[str, str], timeout: float) -> tuple[int, str, str]:
    try:
        p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except FileNotFoundError as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


def gflow_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update({"GFLOW_CLI_UPDATE_CHECK": "0", "GFLOW_CLI_EXIT_CODES": "2",
                "GFLOW_CLI_LEASE_WAIT_SECONDS": env.get("GFLOW_CLI_LEASE_WAIT_SECONDS", "60")})
    return env


def _make(cls: type, msg: str) -> Outcome:
    if cls is QuotaExhausted:
        return QuotaExhausted(msg)
    if cls is AuthRequired:
        return AuthRequired(msg)
    return cls(msg)


def classify(returncode: int, stdout: str) -> Outcome | None:
    """Map a gflow `--json` failure document to an Outcome. ``None`` means "not a failure"."""
    try:
        data = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        tail = (stdout or "").strip()[-300:]
        return UiDrift(f"gflow 결과 해석 불가 (exit {returncode}): {tail}")
    if not isinstance(data, dict):
        return UiDrift(f"gflow 결과 해석 불가 (exit {returncode})")
    if data.get("status") == "ok":
        return None
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    charged = err.get("charged") or data.get("charged")
    detail = err.get("detail") or data.get("error_message") or err.get("title") or "gflow 실패"
    slug = str(err.get("type") or "").rstrip("/").rsplit("/", 1)[-1]
    cls = _BY_TYPE.get(slug)
    if cls is None:
        cls = _BY_EXIT.get(int(err.get("exit_code") or returncode or 0))
        if cls is None:
            return UiDrift(f"gflow 결과 해석 불가 (type={slug or '?'}, exit {returncode}): {detail}")
    if charged in ("yes", "maybe") and cls in (Transient, UiDrift, Unsupported):
        # Flow may have billed/queued it: never retry or fall through silently.
        return UiDrift(f"{detail} (charged: {charged} — `gflow data list`로 확인)")
    if not err and data.get("status") == "fail":
        return UiDrift(f"{detail} (charged: {charged or '?'})")
    return _make(cls, f"[{slug}] {detail}" + (f" (charged: {charged})" if charged else ""))


class FlowProvider:
    name = "flow"
    billing = "subscription"

    def __init__(self, settings: Settings, runner: Runner = subprocess_runner) -> None:
        self.settings = settings
        self.runner = runner
        self._models_catalog: dict | None = None
        self._models_catalog_read = False

    def models_catalog(self) -> dict | None:
        if self._models_catalog_read:
            return self._models_catalog
        self._models_catalog_read = True
        argv = [gflow_bin.resolve(self.settings), "models", "--json"]
        code, stdout, _ = self.runner(argv, gflow_env(), 60)
        if code != 0:
            return None
        try:
            data = json.loads(stdout)
        except (json.JSONDecodeError, TypeError):
            return None
        if isinstance(data, dict) and isinstance(data.get("image"), dict):
            self._models_catalog = data
        return self._models_catalog

    def flow_image_model(self) -> str:
        configured = self.settings.flow_image_model
        if configured != FLOW_IMAGE_MODEL_LATEST:
            return configured
        return resolve_flow_image_model(self.models_catalog(), configured)

    def unsupported_reason(self, req: GenRequest) -> str | None:
        if req.kind == "music":
            return "Flow는 음악을 만들지 않음"
        if req.kind == "image":
            if not 1 <= req.count <= 4:
                return "Flow 이미지는 1~4장"
            if req.aspect and req.aspect not in IMAGE_ASPECTS:
                return f"Flow 이미지 비율 미지원: {req.aspect}"
        if req.kind == "video":
            if req.ref_mode == "r2v":
                model_key = (req.model or self.settings.flow_video_model or "").strip().lower()
                cap = VIDEO_R2V_CAPS.get(model_key, 7)
                if cap == 0:
                    return f"Flow {model_key} 모델은 r2v 다중 참조 미지원"
                if not 1 <= len(req.refs) <= cap:
                    return f"Flow r2v 참조 이미지는 1~{cap}장 ({model_key or 'default'})"
            elif len(req.refs) > 1:
                return "Flow 영상 i2v는 시작 프레임 1장만 지원 (다중 참조는 --ref / ref_mode=r2v 사용)"
            if req.aspect and req.aspect not in VIDEO_ASPECTS:
                return f"Flow 영상 비율 미지원: {req.aspect}"
            if req.duration and not 3 <= req.duration <= 15:
                return "Flow 영상 길이는 3~15초"
        return None

    def estimate(self, req: GenRequest):
        return None

    def argv(self, req: GenRequest, account: str, out_dir: Path) -> list[str]:
        g = gflow_bin.resolve(self.settings)
        profile = self.settings.gflow_profile(account)
        if req.kind == "image":
            sub = "i2i" if req.refs else "t2i"
            argv = [g, "image", sub, req.prompt]
            for r in req.refs:
                argv += ["--ref", r]
            argv += ["--model", "nano-pro" if req.pro else (req.model or self.flow_image_model()),
                     "--count", str(req.count), "--out", str(out_dir)]
            if req.aspect:
                argv += ["--aspect", req.aspect]
        else:
            if req.ref_mode == "r2v" and req.refs:
                argv = [g, "video", "r2v", req.prompt]
                for r in req.refs:
                    argv += ["--ref", r]
            elif req.refs:
                argv = [g, "video", "i2v", "--initial-frame", req.refs[0], req.prompt]
            else:
                argv = [g, "video", "t2v", req.prompt]
            argv += ["--model", req.model or self.settings.flow_video_model,
                     "--max-credits", str(self.settings.flow_max_credits), "--out-dir", str(out_dir)]
            if req.aspect:
                argv += ["--aspect", req.aspect]
            if req.duration:
                argv += ["--duration", str(req.duration)]
        return argv + ["--profile", profile, "--json"]

    def generate(self, req: GenRequest, account: str | None, out_dir: Path) -> Outcome:
        if reason := self.unsupported_reason(req):
            return Unsupported(reason)
        out_dir.mkdir(parents=True, exist_ok=True)
        timeout = 1800 if req.kind == "video" else 600
        code, stdout, stderr = self.runner(self.argv(req, account or "", out_dir), gflow_env(), timeout)
        if code == 127:
            return Unsupported(f"gflow 실행 불가: {stderr}")
        if code == 124:
            return UiDrift("gflow 시간 초과 (결과 불명 — `gflow data list`로 확인)")
        failure = classify(code, stdout)
        if failure is not None:
            return failure
        data = json.loads(stdout)
        if req.kind == "image":
            files = [Path(i["local_path"]) for i in data.get("images", []) if i.get("local_path")]
        else:
            files = [Path(data["local_path"])] if data.get("local_path") else []
        files = [f for f in files if f.is_file()]
        if not files:
            return UiDrift("gflow 성공 보고했지만 결과 파일 없음")
        meta = {"model": data.get("model") or (data.get("request") or {}).get("model"),
                "gflow_route": data.get("route"), "warnings": data.get("warnings", []),
                "quoted_credits": data.get("quoted_credits"), "project_id": data.get("project_id"),
                "charged": data.get("charged")}
        return Success(files=files, meta=meta)
