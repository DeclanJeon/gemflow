"""Compose: join finished clips with Lyria music and narration.

The routing story this module completes:

- images / video  -> Flow (``gflow image|video``), free or credit-metered, never billed per call
- music           -> Lyria through the subscription surface (Gemini app) first; the Gemini API
                     ``lyria-3.5`` / ``lyria-3-clip-preview`` only as the approved metered fallback
- narration       -> local TTS via ``gflow audio narrate`` (no Flow credits)
- the join        -> ``gflow video assemble``, which never contacts Flow at all

So a finished video can be built without spending Flow credits on the edit step, and the only
possible charge is a Lyria API fallback the user approves explicitly.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from gemflow import gflow_bin, paths
from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.providers.flow import subprocess_runner

Runner = Callable[[list[str], dict[str, str], float], tuple[int, str, str]]


class ComposeError(RuntimeError):
    """A step of the compose pipeline failed; the message is meant for the user."""


def sidecar_path(out_file: Path) -> Path:
    """Sidecar next to the artifact, same convention as generated media (``<file>.json``)."""
    return out_file.with_name(out_file.name + ".json")


def _fingerprint(p: Path) -> dict:
    p = Path(p).resolve()  # absolute paths: a sidecar has to make sense from another directory
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return {"path": str(p), "sha256": h.hexdigest(), "bytes": p.stat().st_size}


def write_sidecar(out_file: Path, *, clips: Sequence[Path], music: Path | None, voiceover: Path | None,
                  params: dict, argv: list[str], elapsed_s: float) -> Path:
    """Record how this MP4 was made: inputs (with hashes), mix settings and the exact command.

    Compose is local and free, so nothing here is a billing record — it exists so a finished video can
    be reproduced later (which clip, which music, which level) without keeping the whole pipeline alive.
    """
    side = sidecar_path(out_file)
    data = {
        "tool": "gemflow compose",
        "kind": "compose",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "elapsed_s": round(elapsed_s, 1),
        "out": _fingerprint(out_file),
        "inputs": {
            "clips": [_fingerprint(Path(c)) for c in clips],
            "music": _fingerprint(Path(music)) if music else None,
            "voiceover": _fingerprint(Path(voiceover)) if voiceover else None,
        },
        "params": params,
        "command": argv,
        "note": "로컬 합성 — Flow 크레딧·API 비용 없음",
        "file": out_file.name,
    }
    side.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return side


def _env() -> dict[str, str]:
    import os

    return dict(os.environ)


def _tail(s: str, n: int = 400) -> str:
    s = (s or "").strip()
    return s[-n:] if len(s) > n else s


def _run(argv: list[str], runner: Runner | None, timeout: float) -> tuple[int, str, str]:
    return (runner or subprocess_runner)(argv, _env(), timeout)


def generate_music(settings: Settings, prompt: str, clip: bool = False, via: str | None = None,
                   account: str | None = None, provider: Callable[[], object] | None = None) -> Path:
    """Generate music through the normal router (subscription first, approved API fallback)."""
    if provider is None:
        from gemflow.service import Service

        def provider() -> object:  # type: ignore[misc]
            return Service.default()

    svc = provider()
    res = svc.submit(GenRequest(kind="music", prompt=prompt, clip=clip), via=via,
                     account=account)  # type: ignore[attr-defined]
    if res.status != "succeeded" or not res.files:
        hint = f" — {res.detail}" if res.detail else ""
        if res.approval:
            hint = f" — 승인 필요: gemflow approve {res.approval['approval_id']}"
        raise ComposeError(f"음악 생성 실패 [{res.status}]{hint}")
    return Path(res.files[0])


def narrate(settings: Settings, text: str, out_file: Path, voice: str | None = None,
            speech_provider: str = "edge", runner: Runner | None = None) -> Path:
    """Synthesize narration locally (``gflow audio narrate``); no Flow credits are spent."""
    if out_file.exists():
        raise ComposeError(f"이미 있는 파일: {out_file}")
    argv = [gflow_bin.resolve(settings), "audio", "narrate", text, "--out-file", str(out_file),
            "--provider", speech_provider, "--json"]
    argv += ["--voice", voice or settings.narrate_voice]
    code, out, err = _run(argv, runner, 300.0)
    if code != 0 or not out_file.exists():
        raise ComposeError(f"내레이션 생성 실패 (exit {code}): {_tail(err or out)}")
    return out_file


def assemble(settings: Settings, clips: Sequence[Path], out_file: Path, music: Path | None = None,
             voiceover: Path | None = None, music_volume: float = 0.3, voiceover_volume: float = 1.0,
             clip_volume: float = 1.0, duck: bool = True, runner: Runner | None = None) -> Path:
    """Join clips with optional music/voiceover. Runs locally; no Flow credits."""
    if not clips:
        raise ComposeError("합칠 클립이 없습니다")
    for c in clips:
        if not Path(c).is_file():
            raise ComposeError(f"클립 없음: {c}")
    if out_file.exists():
        raise ComposeError(f"이미 있는 파일: {out_file}")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    argv = [gflow_bin.resolve(settings), "video", "assemble", *[str(c) for c in clips],
            "--out-file", str(out_file), "--clip-volume", str(clip_volume), "--music-volume", str(music_volume),
            "--voiceover-volume", str(voiceover_volume), "--duck" if duck else "--no-duck", "--json"]
    if music:
        argv += ["--music", str(music)]
    if voiceover:
        argv += ["--voiceover", str(voiceover)]
    started = time.monotonic()
    code, out, err = _run(argv, runner, 1800.0)
    if code != 0 or not out_file.exists():
        raise ComposeError(f"합성 실패 (exit {code}): {_tail(err or out)}")
    write_sidecar(out_file, clips=clips, music=music, voiceover=voiceover, argv=argv,
                  elapsed_s=time.monotonic() - started,
                  params={"clip_volume": clip_volume, "music_volume": music_volume,
                          "voiceover_volume": voiceover_volume, "duck": duck})
    return out_file


def default_out_file(settings: Settings) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return paths.ensure(settings.output_dir / "compose") / f"compose-{stamp}.mp4"


def parse_outputs(stdout: str) -> dict:
    """Best-effort read of ``gflow --json``; empty when gflow printed plain text."""
    try:
        return json.loads(stdout)
    except (ValueError, TypeError):
        return {}
