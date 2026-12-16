"""Extended Google Flow operations via gflow-cli 0.119+ with gemflow account resolution and job gating."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from contextlib import nullcontext
from pathlib import Path

from gemflow import gflow_bin, paths
from gemflow.config import Settings
from gemflow.domain import UiDrift, Unsupported
from gemflow.gate import GateBusy, job_gate
from gemflow.providers.flow import Runner, classify, gflow_env, subprocess_runner
from gemflow.router import _detail

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class FlowOps:
    """Thin, account-aware wrapper for extended flow.google.com commands in gflow-cli."""

    def __init__(self, settings: Settings, runner: Runner = subprocess_runner, *, use_gate: bool = True) -> None:
        self.settings = settings
        self.runner = runner
        self.use_gate = use_gate

    def _resolve_account(self, account: str | None) -> str | None:
        return account or (self.settings.accounts[0] if self.settings.accounts else None)

    def _gate(self):
        return job_gate(self.settings.gate_wait_s) if self.use_gate else nullcontext()

    def _exec(
        self,
        args: list[str],
        *,
        account: str | None = None,
        require_account: bool = True,
        expect_json: bool = True,
        gated: bool = True,
        timeout: float = 600,
    ) -> dict:
        acct = self._resolve_account(account)
        if require_account and acct is None:
            return {"status": "failed", "detail": "등록된 계정이 없습니다. `gemflow accounts add <이름>`으로 추가하세요."}

        argv = [gflow_bin.resolve(self.settings), *args]
        if require_account and acct is not None:
            argv += ["--profile", self.settings.gflow_profile(acct)]
        if expect_json:
            argv.append("--json")

        try:
            ctx = self._gate() if gated else nullcontext()
            with ctx:
                code, stdout, stderr = self.runner(argv, gflow_env(), timeout)
        except GateBusy as e:
            return {"status": "failed", "detail": f"{e} — 잠시 후 다시 시도"}

        if code == 127:
            out = Unsupported(f"gflow 실행 불가: {stderr}")
            return {"status": "failed", "kind": type(out).__name__, "detail": _detail(out)}
        if code == 124:
            out = UiDrift("gflow 시간 초과 (결과 불명)")
            return {"status": "failed", "kind": type(out).__name__, "detail": _detail(out)}

        if expect_json:
            try:
                data = json.loads(stdout) if stdout.strip() else {}
            except ValueError:
                if code != 0:
                    if (failure := classify(code, stdout)) is not None:
                        return {"status": "failed", "kind": type(failure).__name__, "detail": _detail(failure)}
                    return {"status": "failed", "detail": (stderr or stdout or f"exit {code}").strip()}
                return {"status": "failed", "kind": "UiDrift", "detail": f"gflow JSON 해석 실패: {stdout[:200]}"}
            if code != 0 or (isinstance(data, dict) and data.get("status") == "fail"):
                if (failure := classify(code, stdout)) is not None:
                    return {"status": "failed", "kind": type(failure).__name__, "detail": _detail(failure)}
                return {"status": "failed", "detail": (stderr or stdout or f"exit {code}").strip()}
        else:
            if code != 0:
                if (failure := classify(code, stdout)) is not None:
                    return {"status": "failed", "kind": type(failure).__name__, "detail": _detail(failure)}
                return {"status": "failed", "detail": (stderr or stdout or f"exit {code}").strip()}
            data = {"output": stdout.strip()}

        route = f"flow:{acct}" if (require_account and acct) else "flow:all"
        return {"status": "succeeded", "route": route, "data": data}

    # ---- Image ---------------------------------------------------------------
    def image_svg(
        self,
        prompt: str,
        *,
        image: str | None = None,
        refs: Sequence[str] = (),
        aspect: str | None = None,
        embed: bool = False,
        project: str | None = None,
        account: str | None = None,
        out_dir: str | None = None,
    ) -> dict:
        if image and not (_UUID.match(image) or Path(image).expanduser().is_file()):
            return {"status": "failed", "detail": f"기준 이미지를 찾을 수 없음: {image}"}
        for r in refs:
            if not (_UUID.match(r) or Path(r).expanduser().is_file()):
                return {"status": "failed", "detail": f"참조 이미지를 찾을 수 없음: {r}"}
        folder = paths.ensure(Path(out_dir).expanduser() if out_dir else self.settings.output_dir / "svg")
        args = ["image", "svg", prompt, "--out-dir", str(folder)]
        if image:
            args += ["--image", image]
        for r in refs:
            args += ["--ref", r]
        if aspect:
            args += ["--aspect", aspect]
        if embed:
            args.append("--embed")
        if project:
            args += ["--project", project]
        return self._exec(args, account=account, timeout=600)

    def image_layers(
        self,
        source: str,
        *,
        prompt: str | None = None,
        project: str | None = None,
        account: str | None = None,
        out_dir: str | None = None,
    ) -> dict:
        if not (_UUID.match(source) or Path(source).expanduser().is_file()):
            return {"status": "failed", "detail": f"원본 이미지를 찾을 수 없음: {source}"}
        folder = paths.ensure(Path(out_dir).expanduser() if out_dir else self.settings.output_dir / "layers")
        args = ["image", "layers", source, "--out-dir", str(folder)]
        if prompt:
            args += ["--prompt", prompt]
        if project:
            args += ["--project", project]
        return self._exec(args, account=account, timeout=600)

    def image_upload(
        self,
        path: str,
        *,
        project: str | None = None,
        account: str | None = None,
    ) -> dict:
        if not Path(path).expanduser().is_file():
            return {"status": "failed", "detail": f"업로드할 파일을 찾을 수 없음: {path}"}
        args = ["image", "upload", path]
        if project:
            args += ["--project", project]
        return self._exec(args, account=account, timeout=180)

    # ---- Video ---------------------------------------------------------------
    def video_edit(
        self,
        source: str,
        prompt: str,
        *,
        refs: Sequence[str] = (),
        model: str = "omni-1.2",
        aspect: str | None = None,
        resolution: str | None = None,
        count: int = 1,
        max_credits: int | None = None,
        project: str | None = None,
        account: str | None = None,
        out_dir: str | None = None,
        out_file: str | None = None,
    ) -> dict:
        if not (_UUID.match(source) or Path(source).expanduser().is_file()):
            return {"status": "failed", "detail": f"원본 영상을 찾을 수 없음: {source}"}
        for r in refs:
            if not Path(r).expanduser().is_file():
                return {"status": "failed", "detail": f"참조 이미지를 찾을 수 없음: {r}"}
        args = ["video", "edit", source, prompt, "--model", model, "--count", str(count)]
        for r in refs:
            args += ["--ref", r]
        if aspect:
            args += ["--aspect", aspect]
        if resolution:
            args += ["--resolution", resolution]
        if max_credits is not None:
            args += ["--max-credits", str(max_credits)]
        if project:
            args += ["--project", project]
        if out_file:
            args += ["--out-file", str(Path(out_file).expanduser())]
        else:
            folder = paths.ensure(Path(out_dir).expanduser() if out_dir else self.settings.output_dir / "video-edit")
            args += ["--out-dir", str(folder)]
        return self._exec(args, account=account, timeout=900)

    def video_extend(
        self,
        source: str,
        prompt: str,
        *,
        duration: int | None = None,
        aspect: str | None = None,
        refs: Sequence[str] = (),
        max_credits: int | None = None,
        project: str | None = None,
        out_file: str | None = None,
        account: str | None = None,
    ) -> dict:
        if not (_UUID.match(source) or Path(source).expanduser().is_file()):
            return {"status": "failed", "detail": f"원본 영상을 찾을 수 없음: {source}"}
        for r in refs:
            if not Path(r).expanduser().is_file():
                return {"status": "failed", "detail": f"참조 이미지를 찾을 수 없음: {r}"}
        args = ["video", "extend", source, prompt, "--yes"]
        if duration is not None:
            args += ["--duration", str(duration)]
        if aspect:
            args += ["--aspect", aspect]
        for r in refs:
            args += ["--ref", r]
        if max_credits is not None:
            args += ["--max-credits", str(max_credits)]
        if project:
            args += ["--project", project]
        if out_file:
            args += ["--out-file", str(Path(out_file).expanduser())]
        return self._exec(args, account=account, timeout=900)

    def video_upscale(
        self,
        media_id: str,
        *,
        scale: str | None = None,
        project: str | None = None,
        account: str | None = None,
        out_dir: str | None = None,
    ) -> dict:
        folder = paths.ensure(Path(out_dir).expanduser() if out_dir else self.settings.output_dir / "video-upscale")
        args = ["video", "upscale", media_id, "--out", str(folder)]
        if scale:
            args += ["--scale", scale]
        if project:
            args += ["--project", project]
        return self._exec(args, account=account, timeout=900)

    # ---- Character -----------------------------------------------------------
    def character_create(
        self,
        project: str,
        name: str,
        *,
        face_prompt: str | None = None,
        image: str | None = None,
        body_image: str | None = None,
        body_prompt: str | None = None,
        voice: str | None = None,
        personality: str | None = None,
        model: str = "nano2",
        format_prompt: bool = False,
        account: str | None = None,
    ) -> dict:
        if not face_prompt and not image:
            return {"status": "failed", "detail": "face_prompt 또는 image 중 하나는 필수입니다."}
        if image and not Path(image).expanduser().is_file():
            return {"status": "failed", "detail": f"캐릭터 이미지를 찾을 수 없음: {image}"}
        if body_image and not Path(body_image).expanduser().is_file():
            return {"status": "failed", "detail": f"전신 이미지를 찾을 수 없음: {body_image}"}
        args = ["character", "create", "--project", project, "--name", name, "--model", model]
        if face_prompt:
            args += ["--face-prompt", face_prompt]
        if image:
            args += ["--image", image]
        if body_image:
            args += ["--body-image", body_image]
        if body_prompt:
            args += ["--body-prompt", body_prompt]
        if voice:
            args += ["--voice", voice]
        if personality:
            args += ["--personality", personality]
        if format_prompt:
            args.append("--format-prompt")
        return self._exec(args, account=account, timeout=600)

    def character_list(self, project: str, *, account: str | None = None) -> dict:
        return self._exec(["character", "list", "--project", project], account=account, gated=False, timeout=120)

    def character_show(
        self,
        project: str,
        *,
        char_id: str | None = None,
        name: str | None = None,
        account: str | None = None,
    ) -> dict:
        if bool(char_id) == bool(name):
            return {"status": "failed", "detail": "char_id 또는 name 중 정확히 하나를 지정하세요."}
        args = ["character", "show", "--project", project]
        args += ["--id", char_id] if char_id else ["--name", name or ""]
        return self._exec(args, account=account, gated=False, timeout=120)

    def character_rm(
        self,
        project: str,
        *,
        char_id: str | None = None,
        name: str | None = None,
        account: str | None = None,
    ) -> dict:
        if bool(char_id) == bool(name):
            return {"status": "failed", "detail": "char_id 또는 name 중 정확히 하나를 지정하세요."}
        args = ["character", "rm", "--project", project, "--yes"]
        args += ["--id", char_id] if char_id else ["--name", name or ""]
        return self._exec(args, account=account, gated=False, timeout=120)

    def character_voices(self) -> dict:
        return self._exec(["character", "voices"], require_account=False, gated=False, timeout=60)

    # ---- Voice TTS -----------------------------------------------------------
    def voice_tts(
        self,
        text: str,
        out_file: str,
        *,
        provider: str = "edge",
        voice: str | None = None,
        rate: str = "+0%",
        pitch: str = "+0Hz",
    ) -> dict:
        out_path = Path(out_file).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        args = ["voice", "tts", text, "--out-file", str(out_path), "--provider", provider,
                "--rate", rate, "--pitch", pitch]
        if voice:
            args += ["--voice", voice]
        return self._exec(args, require_account=False, gated=False, timeout=180)

    # ---- Scene ---------------------------------------------------------------
    def scene_create(
        self,
        project: str,
        clip_refs: Sequence[str],
        *,
        out_file: str | None = None,
        force: bool = False,
        account: str | None = None,
    ) -> dict:
        if not clip_refs:
            return {"status": "failed", "detail": "clip_refs가 최소 1개 필요합니다."}
        args = ["scene", "create", *clip_refs, "--project", project]
        if out_file:
            args += ["--out-file", str(Path(out_file).expanduser())]
        if force:
            args.append("--force")
        return self._exec(args, account=account, timeout=600)

    def scene_show(self, project: str, scene_id: str, *, account: str | None = None) -> dict:
        return self._exec(
            ["scene", "show", "--project", project, "--scene", scene_id],
            account=account,
            gated=False,
            timeout=120,
        )

    # ---- Agent Instructions --------------------------------------------------
    def instructions_list(self, project: str, *, account: str | None = None) -> dict:
        return self._exec(["instructions", "list", "--project", project], account=account, gated=False, timeout=120)

    def instructions_add(
        self,
        project: str,
        title: str,
        text: str,
        *,
        refs: Sequence[str] = (),
        disabled: bool = False,
        account: str | None = None,
    ) -> dict:
        args = ["instructions", "add", title, "--text", text, "--project", project]
        for r in refs:
            args += ["--ref", r]
        if disabled:
            args.append("--disabled")
        return self._exec(args, account=account, expect_json=False, timeout=180)

    def _instructions_card_op(
        self,
        op: str,
        project: str,
        *,
        title: str | None = None,
        card_id: str | None = None,
        account: str | None = None,
    ) -> dict:
        if not title and not card_id:
            return {"status": "failed", "detail": "title 또는 card_id 중 하나를 지정하세요."}
        args = ["instructions", op, "--project", project]
        if card_id:
            args += ["--id", card_id]
        elif title:
            args.append(title)
        return self._exec(args, account=account, expect_json=False, timeout=120)

    def instructions_enable(
        self, project: str, *, title: str | None = None, card_id: str | None = None, account: str | None = None
    ) -> dict:
        return self._instructions_card_op("enable", project, title=title, card_id=card_id, account=account)

    def instructions_disable(
        self, project: str, *, title: str | None = None, card_id: str | None = None, account: str | None = None
    ) -> dict:
        return self._instructions_card_op("disable", project, title=title, card_id=card_id, account=account)

    def instructions_rm(
        self, project: str, *, title: str | None = None, card_id: str | None = None, account: str | None = None
    ) -> dict:
        return self._instructions_card_op("rm", project, title=title, card_id=card_id, account=account)

    def instructions_toggle_mode(self, project: str, *, on: bool, account: str | None = None) -> dict:
        args = ["instructions", "toggle-mode", "--on" if on else "--off", "--project", project]
        return self._exec(args, account=account, expect_json=False, timeout=120)

    # ---- Credits -------------------------------------------------------------
    def credits(self, *, account: str | None = None, refresh: bool = False) -> dict:
        if account:
            args = ["credits", "user"]
            if refresh:
                args.append("--refresh")
            return self._exec(args, account=account, gated=False, timeout=120)
        args = ["credits", "list"]
        if refresh:
            args.append("--refresh")
        return self._exec(args, require_account=False, gated=False, timeout=120)
