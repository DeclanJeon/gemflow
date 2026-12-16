"""Self-update gemflow from GitHub (DeclanJeon/gemflow), with optional gflow sync and MCP restart."""

from __future__ import annotations

import fcntl
import importlib.metadata
import re
import sys
from pathlib import Path

from gemflow import paths
from gemflow.config import Settings
from gemflow.providers.flow import Runner, subprocess_runner
from gemflow.store import Store

REPO = "DeclanJeon/gemflow"
REPO_GIT_URL = f"https://github.com/{REPO}.git"
GITHUB_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
GITHUB_MAIN_COMMIT = f"https://api.github.com/repos/{REPO}/commits/main"
MCP_SERVICE = "mcp-gemflow.service"


def _http():
    import httpx

    return httpx.Client(
        timeout=20,
        headers={"User-Agent": "gemflow-self-updater", "Accept": "application/vnd.github+json"},
        follow_redirects=True,
    )


def _vkey(v: str) -> tuple[int, ...]:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", v.lstrip("v")))


def _default_repo_dir() -> Path | None:
    import gemflow

    pkg = Path(gemflow.__file__).resolve().parent
    # Editable layout: <repo>/src/gemflow/__init__.py
    cand = pkg.parent.parent
    if (cand / ".git").exists():
        return cand
    return None


def _installed_version() -> str:
    try:
        return importlib.metadata.version("gemflow")
    except importlib.metadata.PackageNotFoundError:
        return "0.0.0"


class SelfUpdater:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        http=None,
        runner: Runner = subprocess_runner,
        repo_dir: Path | None = None,
        current_version: str | None = None,
        gflow_updater=None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.http = http or _http()
        self.runner = runner
        self.repo_dir = repo_dir if repo_dir is not None else _default_repo_dir()
        self._current_version = current_version
        self._gflow_updater = gflow_updater

    def current_version(self) -> str:
        return self._current_version or _installed_version()

    def detect_mode(self) -> str:
        if self.repo_dir is not None and (self.repo_dir / ".git").exists():
            return "editable-git"
        return "uv-tool"

    def _git(self, *args: str, timeout: float = 120) -> tuple[int, str, str]:
        assert self.repo_dir is not None
        return self.runner(["git", "-C", str(self.repo_dir), *args], {}, timeout)

    def _git_head(self) -> str | None:
        if self.detect_mode() != "editable-git":
            return None
        code, out, _ = self._git("rev-parse", "HEAD", timeout=30)
        return out.strip()[:12] if code == 0 and out.strip() else None

    def _git_dirty_files(self) -> list[str]:
        if self.detect_mode() != "editable-git":
            return []
        code, out, _ = self._git("status", "--porcelain", timeout=30)
        if code != 0 or not out.strip():
            return []
        files = []
        for line in out.splitlines():
            if len(line) >= 4:
                files.append(line[3:].strip())
        return files

    def latest_release(self) -> tuple[str | None, str | None]:
        """Return (tag_name, normalized_version) from GitHub Releases, or (None, None)."""
        r = self.http.get(GITHUB_LATEST)
        if r.status_code != 200:
            return None, None
        data = r.json()
        if data.get("prerelease") or data.get("draft"):
            return None, None
        tag = str(data.get("tag_name") or "").strip()
        if not tag:
            return None, None
        return tag, tag.lstrip("v")

    def latest_main_commit(self) -> str | None:
        r = self.http.get(GITHUB_MAIN_COMMIT)
        if r.status_code != 200:
            return None
        sha = str(r.json().get("sha") or "").strip()
        return sha[:12] if sha else None

    def check(self, ref: str | None = None) -> dict:
        mode = self.detect_mode()
        cur_ver = self.current_version()
        cur_commit = self._git_head() if mode == "editable-git" else None
        dirty = bool(self._git_dirty_files()) if mode == "editable-git" else False
        tag, latest_ver = self.latest_release()
        latest_commit = None if tag else self.latest_main_commit()

        if ref:
            update_available = True
        elif latest_ver:
            update_available = _vkey(latest_ver) > _vkey(cur_ver)
        elif latest_commit and cur_commit:
            update_available = latest_commit != cur_commit
        else:
            update_available = bool(latest_commit)

        out: dict = {
            "result": "check",
            "mode": mode,
            "repo": REPO,
            "current_version": cur_ver,
            "release_tag": tag,
            "latest_version": latest_ver,
            "latest_commit": latest_commit,
            "update_available": update_available,
        }
        if mode == "editable-git":
            out["repo_dir"] = str(self.repo_dir)
            out["current_commit"] = cur_commit
            out["dirty"] = dirty
        return out

    def _restart_mcp_if_active(self) -> bool:
        code, out, _ = self.runner(["systemctl", "--user", "is-active", MCP_SERVICE], {}, 15)
        if code != 0 or out.strip() != "active":
            return False
        rc, _, _ = self.runner(["systemctl", "--user", "restart", MCP_SERVICE], {}, 30)
        return rc == 0

    def _run_gflow_update(self) -> dict:
        if self._gflow_updater is not None:
            return self._gflow_updater.run()
        from gemflow.updater import Updater

        return Updater(self.settings, self.store).run()

    def run(
        self,
        *,
        check_only: bool = False,
        with_gflow: bool = True,
        restart_mcp: bool = True,
        ref: str | None = None,
    ) -> dict:
        if check_only:
            res = self.check(ref=ref)
            if with_gflow:
                from gemflow.updater import Updater

                gu = self._gflow_updater or Updater(self.settings, self.store)
                res["gflow_status"] = gu.status() if hasattr(gu, "status") else None
            return res

        lock = paths.ensure(paths.state_dir()) / "self-updater.lock"
        with open(lock, "w") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"result": "already-running"}
            return self._run_locked(with_gflow=with_gflow, restart_mcp=restart_mcp, ref=ref)

    def _run_locked(self, *, with_gflow: bool, restart_mcp: bool, ref: str | None) -> dict:
        mode = self.detect_mode()
        if mode == "editable-git":
            res = self._update_editable_git(ref=ref)
        else:
            res = self._update_uv_tool(ref=ref)

        if res.get("result") in ("dirty-worktree", "failed"):
            return res

        updated = res.get("result") == "updated"
        if with_gflow:
            gflow_res = self._run_gflow_update()
            res["gflow"] = gflow_res
            if gflow_res.get("result") == "updated":
                updated = True

        res["mcp_restarted"] = self._restart_mcp_if_active() if (restart_mcp and updated) else False
        return res

    def _update_editable_git(self, *, ref: str | None) -> dict:
        dirty_files = self._git_dirty_files()
        if dirty_files:
            return {
                "result": "dirty-worktree",
                "mode": "editable-git",
                "repo_dir": str(self.repo_dir),
                "dirty_files": dirty_files,
                "detail": "커밋되지 않은 로컬 변경 사항이 있어 자동 pull을 중단했습니다. 커밋 또는 stash 후 다시 실행하세요.",
            }

        prev = self._git_head()
        branch = ref or "main"
        code, _, err = self._git("fetch", "origin", branch, timeout=120)
        if code != 0:
            return {"result": "failed", "mode": "editable-git", "detail": f"git fetch 실패: {err.strip()}"}

        code, out, err = self._git("pull", "--ff-only", "origin", branch, timeout=120)
        if code != 0:
            return {"result": "failed", "mode": "editable-git", "detail": f"git pull 실패: {(err or out).strip()}"}

        now = self._git_head()
        if now and prev and now == prev:
            return {
                "result": "up-to-date",
                "mode": "editable-git",
                "repo_dir": str(self.repo_dir),
                "commit": now,
                "version": self.current_version(),
            }

        code, _, err = self.runner(
            ["uv", "pip", "install", "--python", sys.executable, "-e", str(self.repo_dir)],
            {},
            600,
        )
        if code != 0:
            return {"result": "failed", "mode": "editable-git", "detail": f"의존성 동기화 실패: {err.strip()}"}

        return {
            "result": "updated",
            "mode": "editable-git",
            "repo_dir": str(self.repo_dir),
            "previous_commit": prev,
            "commit": now,
            "version": self.current_version(),
        }

    def _update_uv_tool(self, *, ref: str | None) -> dict:
        tag, latest_ver = (None, None) if ref else self.latest_release()
        target = ref or tag or "main"
        cur_ver = self.current_version()

        if not ref and latest_ver and _vkey(latest_ver) <= _vkey(cur_ver):
            return {
                "result": "up-to-date",
                "mode": "uv-tool",
                "version": cur_ver,
                "target": target,
            }

        spec = f"git+{REPO_GIT_URL}@{target}"
        code, _, err = self.runner(["uv", "tool", "install", "--force", spec], {}, 600)
        if code != 0:
            return {"result": "failed", "mode": "uv-tool", "target": target, "detail": f"uv tool install 실패: {err.strip()}"}

        return {
            "result": "updated",
            "mode": "uv-tool",
            "previous_version": cur_ver,
            "target": target,
            "version": latest_ver or cur_ver,
        }
