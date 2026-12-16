"""Tests for gemflow self-updater (GitHub release / main branch)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from click.testing import CliRunner

from gemflow.config import Settings
from gemflow.self_update import GITHUB_LATEST, GITHUB_MAIN_COMMIT, SelfUpdater
from gemflow.store import Store


class FakeResp:
    def __init__(self, status_code: int, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}

    def json(self) -> dict:
        return self._payload


class FakeHttp:
    def __init__(self, routes: dict[str, FakeResp]) -> None:
        self.routes = routes

    def get(self, url: str, headers: dict | None = None) -> FakeResp:
        return self.routes.get(url, FakeResp(404))


def _store(tmp_path: Path) -> Store:
    return Store(tmp_path / "state.db")


def test_detect_mode_editable_vs_uv_tool(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    u1 = SelfUpdater(Settings(), _store(tmp_path), repo_dir=repo)
    assert u1.detect_mode() == "editable-git"

    u2 = SelfUpdater(Settings(), _store(tmp_path), repo_dir=tmp_path / "not-a-repo")
    assert u2.detect_mode() == "uv-tool"


def test_check_uses_release_when_present(tmp_path: Path) -> None:
    http = FakeHttp({
        GITHUB_LATEST: FakeResp(200, {"tag_name": "v0.6.0", "prerelease": False, "draft": False}),
    })
    u = SelfUpdater(Settings(), _store(tmp_path), http=http, repo_dir=tmp_path / "none",
                     current_version="0.5.1")
    info = u.check()
    assert info["mode"] == "uv-tool"
    assert info["release_tag"] == "v0.6.0"
    assert info["latest_version"] == "0.6.0"
    assert info["update_available"] is True


def test_check_falls_back_to_main_commit_when_no_release(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    http = FakeHttp({
        GITHUB_LATEST: FakeResp(404),
        GITHUB_MAIN_COMMIT: FakeResp(200, {"sha": "abcdef1234567890"}),
    })

    def runner(argv, env, timeout):
        if argv[:3] == ["git", "-C", str(repo)] and argv[3:] == ["rev-parse", "HEAD"]:
            return 0, "1111111222222222\n", ""
        if argv[:3] == ["git", "-C", str(repo)] and argv[3:] == ["status", "--porcelain"]:
            return 0, "", ""
        return 1, "", "unexpected"

    u = SelfUpdater(Settings(), _store(tmp_path), http=http, runner=runner, repo_dir=repo,
                     current_version="0.5.1")
    info = u.check()
    assert info["mode"] == "editable-git"
    assert info["release_tag"] is None
    assert info["latest_commit"] == "abcdef123456"
    assert info["current_commit"] == "111111122222"
    assert info["update_available"] is True
    assert info["dirty"] is False


def test_run_editable_git_refuses_dirty_worktree(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    calls: list[list[str]] = []

    def runner(argv, env, timeout):
        calls.append(argv)
        if argv[3:] == ["status", "--porcelain"]:
            return 0, " M README.md\n M src/gemflow/config.py\n", ""
        if argv[3:] == ["rev-parse", "HEAD"]:
            return 0, "111111122222\n", ""
        return 0, "", ""

    u = SelfUpdater(Settings(), _store(tmp_path), http=FakeHttp({}), runner=runner, repo_dir=repo)
    res = u.run(with_gflow=False, restart_mcp=False)
    assert res["result"] == "dirty-worktree"
    assert "README.md" in res["dirty_files"]
    assert not any("pull" in c for c in calls)


def test_run_editable_git_clean_pull_and_restart_when_active(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    calls: list[list[str]] = []
    head_calls = 0

    def runner(argv, env, timeout):
        nonlocal head_calls
        calls.append(argv)
        if argv[:3] == ["git", "-C", str(repo)]:
            sub = argv[3:]
            if sub == ["status", "--porcelain"]:
                return 0, "", ""
            if sub == ["rev-parse", "HEAD"]:
                head_calls += 1
                return 0, ("aaaa1111bbbb\n" if head_calls == 1 else "cccc2222dddd\n"), ""
            if sub[:2] == ["fetch", "origin"]:
                return 0, "", ""
            if sub[:3] == ["pull", "--ff-only", "origin"]:
                return 0, "Updating aaaa1111..cccc2222\n", ""
        if argv[:3] == ["uv", "pip", "install"]:
            return 0, "Installed gemflow\n", ""
        if argv == ["systemctl", "--user", "is-active", "mcp-gemflow.service"]:
            return 0, "active\n", ""
        if argv == ["systemctl", "--user", "restart", "mcp-gemflow.service"]:
            return 0, "", ""
        return 1, "", f"unexpected: {argv}"

    gflow_updater = SimpleNamespace(run=lambda: {"result": "up-to-date", "installed": "0.119.0"})
    u = SelfUpdater(Settings(), _store(tmp_path), http=FakeHttp({}), runner=runner,
                     repo_dir=repo, gflow_updater=gflow_updater)
    res = u.run(with_gflow=True, restart_mcp=True)
    assert res["result"] == "updated"
    assert res["previous_commit"] == "aaaa1111bbbb"
    assert res["commit"] == "cccc2222dddd"
    assert res["gflow"] == {"result": "up-to-date", "installed": "0.119.0"}
    assert res["mcp_restarted"] is True
    assert ["systemctl", "--user", "restart", "mcp-gemflow.service"] in calls


def test_run_editable_git_up_to_date_does_not_restart_mcp(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    calls: list[list[str]] = []

    def runner(argv, env, timeout):
        calls.append(argv)
        if argv[:3] == ["git", "-C", str(repo)]:
            sub = argv[3:]
            if sub == ["status", "--porcelain"]:
                return 0, "", ""
            if sub == ["rev-parse", "HEAD"]:
                return 0, "aaaa1111bbbb\n", ""
            if sub[:2] == ["fetch", "origin"]:
                return 0, "", ""
            if sub[:3] == ["pull", "--ff-only", "origin"]:
                return 0, "Already up to date.\n", ""
        return 1, "", f"unexpected: {argv}"

    u = SelfUpdater(Settings(), _store(tmp_path), http=FakeHttp({}), runner=runner, repo_dir=repo)
    res = u.run(with_gflow=False, restart_mcp=True)
    assert res["result"] == "up-to-date"
    assert res["mcp_restarted"] is False
    assert not any(c[0] == "systemctl" for c in calls)


def test_run_uv_tool_uses_release_or_main_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    calls: list[list[str]] = []

    def runner(argv, env, timeout):
        calls.append(argv)
        if argv[:3] == ["uv", "tool", "install"]:
            return 0, "Installed gemflow\n", ""
        if argv == ["systemctl", "--user", "is-active", "mcp-gemflow.service"]:
            return 3, "inactive\n", ""
        return 1, "", f"unexpected: {argv}"

    # No releases -> falls back to main
    http = FakeHttp({GITHUB_LATEST: FakeResp(404), GITHUB_MAIN_COMMIT: FakeResp(200, {"sha": "deadbeef1234"})})
    u = SelfUpdater(Settings(), _store(tmp_path), http=http, runner=runner,
                     repo_dir=tmp_path / "none", current_version="0.5.1")
    res = u.run(with_gflow=False, restart_mcp=True)
    assert res["result"] == "updated"
    assert res["target"] == "main"
    assert res["mcp_restarted"] is False
    assert any("git+https://github.com/DeclanJeon/gemflow.git@main" in arg for c in calls for arg in c)


def test_cli_update_check_json(monkeypatch) -> None:
    from gemflow import cli

    class FakeSelfUpdater:
        def __init__(self, *a, **kw):
            pass

        def run(self, **kw):
            return {"result": "check", "mode": "editable-git", "update_available": False, "args": kw}

    monkeypatch.setattr("gemflow.self_update.SelfUpdater", FakeSelfUpdater)
    res = CliRunner().invoke(cli.main, ["update", "--check", "--no-gflow", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["result"] == "check"
    assert data["args"]["check_only"] is True
    assert data["args"]["with_gflow"] is False
