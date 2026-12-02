"""gflow ships with gemflow as a dependency: one install, Flow works, and the updater manages that copy."""

import sys
import tomllib
from pathlib import Path

from click.testing import CliRunner

from gemflow import cli, gflow_bin
from gemflow.config import Settings
from gemflow.updater import Updater
from gemflow.store import Store
from tests.test_updater import FakeHttp, FakeGflow


def test_pyproject_declares_gflow_cli_as_a_dependency():
    root = Path(__file__).resolve().parents[1]
    deps = tomllib.loads((root / "pyproject.toml").read_text())["project"]["dependencies"]
    assert any(d.replace(" ", "").lower().startswith("gflow-cli") for d in deps)


def fake_env(tmp_path, monkeypatch, with_gflow=True):
    bindir = tmp_path / "venv" / "bin"
    bindir.mkdir(parents=True)
    (bindir / "python").write_text("")
    if with_gflow:
        (bindir / "gflow").write_text("#!/bin/sh\n")
    monkeypatch.setattr(sys, "executable", str(bindir / "python"))
    return bindir


def test_explicit_gflow_bin_wins(tmp_path, monkeypatch):
    fake_env(tmp_path, monkeypatch)
    assert gflow_bin.resolve(Settings(gflow_bin="/opt/custom/gflow")) == "/opt/custom/gflow"


def test_auto_prefers_the_gflow_installed_next_to_gemflow(tmp_path, monkeypatch):
    bindir = fake_env(tmp_path, monkeypatch)
    monkeypatch.setattr(gflow_bin.shutil, "which", lambda n: "/usr/bin/gflow")
    assert gflow_bin.resolve(Settings()) == str(bindir / "gflow")
    assert gflow_bin.is_bundled(Settings()) is True


def test_auto_falls_back_to_path_then_bare_name(tmp_path, monkeypatch):
    fake_env(tmp_path, monkeypatch, with_gflow=False)
    monkeypatch.setattr(gflow_bin.shutil, "which", lambda n: "/usr/bin/gflow")
    assert gflow_bin.resolve(Settings()) == "/usr/bin/gflow" and gflow_bin.is_bundled(Settings()) is False
    monkeypatch.setattr(gflow_bin.shutil, "which", lambda n: None)
    assert gflow_bin.resolve(Settings()) == "gflow"


def test_install_command_targets_the_bundled_environment(tmp_path, monkeypatch):
    bindir = fake_env(tmp_path, monkeypatch)
    argv = gflow_bin.install_argv("0.112.0", Settings())
    assert argv == ["uv", "pip", "install", "--python", str(bindir / "python"), "gflow-cli==0.112.0"]


def test_install_command_for_a_separately_installed_gflow(tmp_path, monkeypatch):
    fake_env(tmp_path, monkeypatch, with_gflow=False)
    monkeypatch.setattr(gflow_bin.shutil, "which", lambda n: "/usr/bin/gflow")
    assert gflow_bin.install_argv("0.112.0", Settings()) == ["uv", "tool", "install", "gflow-cli==0.112.0", "--force"]


def test_updater_upgrades_the_bundled_copy(tmp_path, monkeypatch):
    bindir = fake_env(tmp_path, monkeypatch)
    g = FakeGflow()
    calls = []

    def runner(argv, env, timeout):
        calls.append(argv)
        if argv[:3] == ["uv", "pip", "install"]:
            g.version = argv[-1].split("==")[1]
            return 0, "", ""
        argv = ["gflow", *argv[1:]] if argv[0] == str(bindir / "gflow") else argv
        return g(argv, env, timeout)

    store = Store(tmp_path / "db")
    u = Updater(Settings(accounts=["a"]), store, http=FakeHttp(), runner=runner, notify=lambda m: None)
    u.gflow_lock_dir = tmp_path / "no-locks"
    r = u.run()
    assert r["result"] == "updated"
    assert ["uv", "pip", "install", "--python", str(bindir / "python"), "gflow-cli==0.112.0"] in calls
    assert not any(c[:3] == ["uv", "tool", "install"] for c in calls)


def test_auth_flow_runs_gflow_login_for_the_mapped_profile(gemflow_home, monkeypatch):
    s = Settings.load()
    s.add_account("main", gflow_profile="work")
    ran = []
    monkeypatch.setattr(cli, "_run_interactive", lambda argv: ran.append(argv) or 0)
    monkeypatch.setattr(gflow_bin, "resolve", lambda settings: "/x/gflow")
    res = CliRunner().invoke(cli.main, ["auth", "flow", "--account", "main"])
    assert res.exit_code == 0 and ran == [["/x/gflow", "auth", "login", "--profile", "work"]]


def test_doctor_reports_which_gflow_is_used(gemflow_home, monkeypatch):
    Settings.load().add_account("main")
    monkeypatch.setattr(gflow_bin, "resolve", lambda settings: "/venv/bin/gflow")
    monkeypatch.setattr(gflow_bin, "is_bundled", lambda settings: True)
    out = CliRunner().invoke(cli.main, ["doctor"]).output
    assert "gemflow와 함께 설치된 gflow" in out and "/venv/bin/gflow" in out
