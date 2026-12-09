"""Keep the installed gflow at the latest GitHub release, verified, with rollback.

Run by a systemd user timer every 30 minutes (`gemflow updater install`).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from gemflow import gflow_bin, paths
from gemflow.config import Settings
from gemflow.gate import GateBusy, update_window
from gemflow.providers.flow import CONTRACT, Runner, gflow_env, resolve_flow_image_model, subprocess_runner
from gemflow.store import Store

GITHUB_LATEST = "https://api.github.com/repos/ffroliva/gflow-cli/releases/latest"
PYPI_VERSION = "https://pypi.org/pypi/gflow-cli/{v}/json"
PROBE_REF = "/nonexistent/gemflow-update-probe.png"
# In-flight gflow generation processes (long-lived `gflow mcp run` servers are not counted).
BUSY_PATTERN = r"gflow(-cli)? (image|video|movie|run|scene|character)( |$)"


def notify_send(msg: str) -> None:
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "gemflow", "gemflow: gflow 업데이트", msg], check=False)


def _http():
    import httpx

    return httpx.Client(timeout=20, headers={"User-Agent": "gemflow-updater",
                                             "Accept": "application/vnd.github+json"}, follow_redirects=True)


def _vkey(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", v))


class Updater:
    def __init__(self, settings: Settings, store: Store, http=None, runner: Runner = subprocess_runner,
                 notify: Callable[[str], None] = notify_send) -> None:
        self.settings = settings
        self.store = store
        self.http = http or _http()
        self.runner = runner
        self.notify = notify
        self.gflow_lock_dir = Path.home() / ".local" / "share" / "gflow-cli" / "locks"

    # ---- facts --------------------------------------------------------------
    def _gflow(self, *args: str, timeout: float = 120) -> tuple[int, str, str]:
        return self.runner([gflow_bin.resolve(self.settings), *args], gflow_env(), timeout)

    def installed_version(self) -> str | None:
        code, out, _ = self._gflow("--version", timeout=60)
        m = re.search(r"(\d+\.\d+\.\d+\S*)", out or "")
        return m.group(1) if code == 0 and m else None

    def latest_release(self) -> str | None:
        headers = {}
        if etag := self.store.meta_get("gh_etag"):
            headers["If-None-Match"] = etag
        r = self.http.get(GITHUB_LATEST, headers=headers)
        if r.status_code == 304:
            return self.store.meta_get("gh_latest")
        if r.status_code != 200:
            return None
        data = r.json()
        if data.get("prerelease") or data.get("draft"):
            return self.store.meta_get("gh_latest")
        v = str(data.get("tag_name", "")).lstrip("v")
        if etag := r.headers.get("ETag"):
            self.store.meta_set("gh_etag", etag)
        self.store.meta_set("gh_latest", v)
        return v

    def on_pypi(self, v: str) -> bool:
        return self.http.get(PYPI_VERSION.format(v=v)).status_code == 200

    def _blocked_path(self) -> Path:
        return paths.state_dir() / "gflow-blocked.json"

    def blocked(self) -> set[str]:
        p = self._blocked_path()
        return set(json.loads(p.read_text())) if p.is_file() else set()

    def _set_blocked(self, versions: set[str]) -> None:
        paths.ensure(self._blocked_path().parent)
        self._blocked_path().write_text(json.dumps(sorted(versions)))

    def busy(self) -> str | None:
        if self.store.active_count():
            return "gemflow 작업 진행 중"
        if held := self._held_gflow_leases():
            return f"gflow 프로필 사용 중: {', '.join(held)}"
        code, out, _ = self.runner(["pgrep", "-af", BUSY_PATTERN], {}, 10)
        if code == 0 and out.strip():
            return "gflow 생성 작업 진행 중"
        return None

    def _held_gflow_leases(self) -> list[str]:
        import fcntl

        held = []
        if not self.gflow_lock_dir.is_dir():
            return held
        for lock in self.gflow_lock_dir.glob("*.lock"):
            try:
                with open(lock, "a") as fh:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(fh, fcntl.LOCK_UN)
            except BlockingIOError:
                held.append(lock.stem.rsplit("-", 1)[0])
            except OSError:
                continue
        return held

    # ---- actions --------------------------------------------------------------
    def install(self, v: str) -> bool:
        code, _, err = self.runner(gflow_bin.install_argv(v, self.settings), gflow_env(), 600)
        return code == 0

    def verify(self, v: str) -> list[str]:
        fails: list[str] = []
        if (got := self.installed_version()) != v:
            fails.append(f"버전 불일치: {got} != {v}")
            return fails
        for (group, cmd), opts in CONTRACT.items():
            code, out, _ = self._gflow(group, cmd, "--help")
            missing = [o for o in opts if o not in out]
            if code != 0 or missing:
                fails.append(f"`gflow {group} {cmd}` 옵션 사라짐: {missing or code}")
        for acct in self.settings.accounts:
            code, out, err = self._gflow("auth", "status", "--profile", self.settings.gflow_profile(acct), timeout=180)
            if "Traceback" in (out + err):
                fails.append(f"`gflow auth status` 비정상 종료 ({acct})")
        code, _, err = self._gflow("capabilities")
        if code != 0:
            fails.append(f"`gflow capabilities` 실패: {err[-200:]}")
        code, out, _ = self._gflow("image", "i2i", "probe", "--ref", PROBE_REF, "--json")
        try:
            d = json.loads(out)
            e = d["error"]
            if not (d["status"] == "fail" and e["type"].endswith("/bad-parameter") and e["charged"] == "no"
                    and "exit_code" in e):
                fails.append(f"오류 JSON 형식 변경: {out[:200]}")
        except (ValueError, KeyError, TypeError):
            fails.append(f"오류 JSON 해석 불가: {out[:200]}")
        code, out, _ = self._gflow("models", "--json")
        try:
            doc = json.loads(out)
            for kind, wanted in (("image", resolve_flow_image_model(doc, self.settings.flow_image_model)),
                                 ("video", self.settings.flow_video_model)):
                models = doc[kind]["models"]
                names = {a for m in models for a in m.get("aliases", [])} | {m.get("name") for m in models}
                if wanted not in names:
                    fails.append(f"{kind} 모델 '{wanted}' 사라짐 (gemflow 설정 flow_{kind}_model)")
        except (ValueError, KeyError, TypeError):
            fails.append("`gflow models --json` 해석 불가")
        return fails

    def run(self) -> dict:
        import fcntl

        lock = paths.ensure(paths.state_dir()) / "updater.lock"
        with open(lock, "w") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"result": "already-running"}
            return self._run()

    def _run(self) -> dict:
        if (recovered := self._recover()) is not None:
            self.store.meta_set("gflow_installing", "")
            return recovered
        self.store.meta_set("gflow_installing", "")
        cur = self.installed_version()
        if cur is None:
            self.notify("gflow 버전을 확인할 수 없음 (설치가 없거나 깨짐) — `uv tool install gflow-cli` 확인 필요")
            return {"result": "gflow-missing"}
        latest = self.latest_release()
        if not latest or _vkey(latest) <= _vkey(cur):
            return {"result": "up-to-date", "installed": cur, "latest": latest}
        if latest in self.blocked():
            return {"result": "blocked", "installed": cur, "latest": latest}
        if not self.on_pypi(latest):
            return {"result": "waiting-pypi", "installed": cur, "latest": latest}
        if reason := self.busy():
            return {"result": "deferred", "reason": reason, "installed": cur, "latest": latest}
        try:
            with update_window():
                return self._update(cur, latest)
        except GateBusy as e:
            return {"result": "deferred", "reason": str(e), "installed": cur, "latest": latest}

    def _update(self, cur: str, latest: str) -> dict:
        # Crash safety: if we die between install and verify, the next run finds this marker and recovers.
        self.store.meta_set("gflow_installing", json.dumps({"from": cur, "to": latest}))
        try:
            return self._update_inner(cur, latest)
        finally:
            self.store.meta_set("gflow_installing", "")

    def _recover(self) -> dict | None:
        marker = self.store.meta_get("gflow_installing")
        if not marker:
            return None
        try:
            m = json.loads(marker)
            frm, to = m["from"], m["to"]
        except (ValueError, KeyError, TypeError):
            self.store.meta_set("gflow_installing", "")
            return None
        try:
            with update_window():
                cur = self.installed_version()
                if cur == frm:
                    return None
                if cur == to and not self.verify(to):
                    self.store.meta_set("gflow_prev", frm)
                    self.store.meta_set("gflow_current", to)
                    return None
                self._set_blocked(self.blocked() | {to})
                if self.install(frm) and self.installed_version() == frm:
                    self.notify(f"이전 업데이트가 중단되어 gflow {frm}로 복구함 ({to} 차단)")
                    return {"result": "rolled-back", "installed": frm, "latest": to, "failures": ["중단된 업데이트 복구"]}
                self.notify(f"중단된 gflow 업데이트 복구 실패 — uv tool install gflow-cli=={frm} --force")
                return {"result": "rollback-failed", "installed": self.installed_version(), "latest": to}
        except GateBusy:
            return {"result": "deferred", "reason": "작업 진행 중 — 복구 대기"}

    def _update_inner(self, cur: str, latest: str) -> dict:
        if not self.install(latest):
            self.notify(f"gflow {latest} 설치 실패 — {cur} 유지")
            return {"result": "install-failed", "installed": cur, "latest": latest}
        fails = self.verify(latest)
        if fails:
            self._set_blocked(self.blocked() | {latest})
            if not self.install(cur) or self.installed_version() != cur:
                now = self.installed_version()
                self.notify(f"gflow {latest} 점검 실패, {cur}로 되돌리기 실패 (현재 {now}). "
                            f"수동 조치: uv tool install gflow-cli=={cur} --force")
                return {"result": "rollback-failed", "installed": now, "latest": latest, "failures": fails}
            self.notify(f"gflow {latest} 점검 실패 → {cur}로 되돌림: {'; '.join(fails)[:300]}")
            return {"result": "rolled-back", "installed": cur, "latest": latest, "failures": fails}
        self.store.meta_set("gflow_prev", cur)
        self.store.meta_set("gflow_updated_at", self.store.clock().isoformat())
        self.store.meta_set("gflow_current", latest)
        if self.settings.notify:
            self.notify(f"gflow {cur} → {latest} 업데이트 완료 (실행 중인 `gflow mcp` 서버는 재시작해야 새 버전 사용)")
        return {"result": "updated", "version": latest, "previous": cur}

    def rollback(self) -> dict:
        import fcntl

        lock = paths.ensure(paths.state_dir()) / "updater.lock"
        with open(lock, "w") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with update_window():
                    return self._rollback()
            except (BlockingIOError, GateBusy):
                return {"result": "deferred", "reason": "작업 또는 다른 업데이트 진행 중"}

    def _rollback(self) -> dict:
        prev = self.store.meta_get("gflow_prev")
        cur = self.installed_version()
        if not prev or prev == cur:
            return {"result": "nothing-to-rollback", "installed": cur}
        if not self.install(prev) or self.installed_version() != prev:
            self.notify(f"gflow {prev}로 되돌리기 실패 (현재 {self.installed_version()})")
            return {"result": "rollback-failed", "installed": self.installed_version()}
        if cur:
            self._set_blocked(self.blocked() | {cur})
        self.store.meta_set("gflow_current", prev)
        self.notify(f"gflow {cur} → {prev} 수동 되돌림")
        return {"result": "rolled-back", "installed": prev, "blocked": cur}

    def unblock(self, v: str) -> None:
        self._set_blocked(self.blocked() - {v})

    def status(self) -> dict:
        return {"installed": self.installed_version(), "latest_seen": self.store.meta_get("gh_latest"),
                "previous": self.store.meta_get("gflow_prev"), "updated_at": self.store.meta_get("gflow_updated_at"),
                "blocked": sorted(self.blocked())}

    def recent_update_hint(self) -> str | None:
        return recent_update_hint(self.store)


def recent_update_hint(store: Store) -> str | None:
    """For failure messages: 'gflow X updated N hours ago, rollback if suspicious'."""
    from datetime import datetime

    at = store.meta_get("gflow_updated_at")
    if not at:
        return None
    hours = (store.clock() - datetime.fromisoformat(at)).total_seconds() / 3600
    if hours > 72:
        return None
    return f"gflow {store.meta_get('gflow_current')}로 {hours:.0f}시간 전 업데이트됨. 의심되면: gemflow updater rollback"
