import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from gemflow import cli, config
from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.service import NoAccountsError
from tests.test_service import make


def test_no_accounts_by_default():
    assert Settings().accounts == [] and Settings.load().accounts == []


def test_add_account_persists_in_order_and_dedupes(gemflow_home):
    s = Settings.load()
    s.add_account("main")
    s.add_account("backup", gflow_profile="my-flow")
    s.add_account("main")  # duplicate: ignored
    loaded = Settings.load()
    assert loaded.accounts == ["main", "backup"]
    assert loaded.gflow_profile("backup") == "my-flow" and loaded.gflow_profile("main") == "main"
    assert (gemflow_home / "config" / "accounts.toml").is_file()


@pytest.mark.parametrize("bad", ["", "a:b", "has space", "../x", "x" * 33, "한글"])
def test_add_account_rejects_unsafe_names(bad):
    with pytest.raises(ValueError):
        Settings.load().add_account(bad)


def test_remove_account(gemflow_home):
    s = Settings.load()
    s.add_account("a")
    s.add_account("b", gflow_profile="p")
    assert Settings.load().remove_account("b") is True
    after = Settings.load()
    assert after.accounts == ["a"] and after.gflow_profile("b") == "b"
    assert after.remove_account("zzz") is False


def test_config_toml_overrides_accounts_file(gemflow_home):
    Settings.load().add_account("from-file")
    (gemflow_home / "config" / "config.toml").write_text('accounts = ["from-config"]\n')
    assert Settings.load().accounts == ["from-config"]


def test_accounts_file_roundtrip_is_valid_toml(gemflow_home):
    import tomllib

    s = Settings.load()
    s.add_account("main", gflow_profile='odd"profile')
    data = tomllib.loads((gemflow_home / "config" / "accounts.toml").read_text())
    assert data["accounts"] == ["main"] and data["gflow_profiles"]["main"] == 'odd"profile'


# ---- behaviour without accounts ---------------------------------------------------
def test_submit_without_accounts_raises_with_guidance(tmp_path):
    svc, _ = make(tmp_path)
    svc.settings.accounts = []
    with pytest.raises(NoAccountsError) as e:
        svc.submit(GenRequest(kind="music", prompt="x"))
    assert "auth import" in str(e.value) and "--via api" in str(e.value)


def test_explicit_account_or_api_route_needs_no_configured_accounts(tmp_path):
    svc, provs = make(tmp_path)
    svc.settings.accounts = []
    assert svc.submit(GenRequest(kind="music", prompt="x"), account="solo").status == "succeeded"
    svc2, provs2 = make(tmp_path / "second")
    svc2.settings.accounts = []
    assert svc2.submit(GenRequest(kind="music", prompt="y"), via="api").status in ("needs_approval", "held", "succeeded")


def test_cli_music_without_accounts_is_a_usage_error(tmp_path, monkeypatch):
    svc, _ = make(tmp_path)
    svc.settings.accounts = []
    monkeypatch.setattr(cli, "_service", lambda: svc)
    res = CliRunner().invoke(cli.main, ["music", "lofi", "--json"])
    assert res.exit_code == 2 and "auth import" in res.output


def test_gemini_driver_without_accounts_is_unsupported_not_a_crash(tmp_path):
    from gemflow.domain import Unsupported
    from gemflow.providers.gemini_web.driver import GeminiWebProvider

    out = GeminiWebProvider(Settings()).generate(GenRequest(kind="music", prompt="x"), None, tmp_path)
    assert isinstance(out, Unsupported) and "계정" in out.reason


# ---- CLI account management -------------------------------------------------------
def test_auth_import_registers_the_account(gemflow_home, monkeypatch):
    from gemflow.providers.gemini_web import auth as wauth

    calls = []
    monkeypatch.setattr(wauth, "import_from_gflow", lambda a, p, force=False: calls.append((a, p)) or Path("/x"))
    res = CliRunner().invoke(cli.main, ["auth", "import", "--account", "main", "--gflow-profile", "work"])
    assert res.exit_code == 0 and calls == [("main", "work")]
    s = Settings.load()
    assert s.accounts == ["main"] and s.gflow_profile("main") == "work"


def test_accounts_cli_list_add_remove(gemflow_home):
    r = CliRunner()
    assert "계정이 없습니다" in r.invoke(cli.main, ["accounts", "list"]).output
    assert r.invoke(cli.main, ["accounts", "add", "main", "--gflow-profile", "p1"]).exit_code == 0
    assert r.invoke(cli.main, ["accounts", "add", "backup"]).exit_code == 0
    out = r.invoke(cli.main, ["accounts", "list", "--json"]).output
    assert [a["name"] for a in json.loads(out)] == ["main", "backup"] and json.loads(out)[0]["gflow_profile"] == "p1"
    assert r.invoke(cli.main, ["accounts", "remove", "backup"]).exit_code == 0
    assert Settings.load().accounts == ["main"]
    assert r.invoke(cli.main, ["accounts", "add", "bad:name"]).exit_code == 2


def test_doctor_flags_missing_accounts(gemflow_home):
    out = CliRunner().invoke(cli.main, ["doctor"])
    assert "FAIL" in out.output and "등록된 계정 없음" in out.output and out.exit_code == 1


def test_auth_status_without_accounts_explains(gemflow_home):
    out = CliRunner().invoke(cli.main, ["auth", "status"])
    assert out.exit_code == 0 and "계정이 없습니다" in out.output
