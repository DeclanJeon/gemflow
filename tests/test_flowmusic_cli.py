import json

from click.testing import CliRunner

from gemflow import cli


def test_auth_login_accepts_flow_music_surface(monkeypatch):
    called = {}
    monkeypatch.setattr("gemflow.providers.flow_music.auth.login", lambda account: called.setdefault("account", account) or True)
    res = CliRunner().invoke(cli.main, ["auth", "login", "--account", "alice", "--surface", "flow_music"])
    assert res.exit_code == 0, res.output
    assert called["account"] == "alice"


def test_auth_status_accepts_flow_music_surface(monkeypatch):
    monkeypatch.setattr("gemflow.providers.flow_music.auth.status", lambda account: {"account": account, "logged_in": True})
    res = CliRunner().invoke(cli.main, ["auth", "status", "--account", "alice", "--surface", "flow_music"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.output)["logged_in"] is True


def test_flowmusic_recon_command_wires_recon_and_prints_no_email(monkeypatch):
    monkeypatch.setattr("gemflow.providers.flow_music.auth.status", lambda account: {"account": account, "logged_in": True})
    monkeypatch.setattr("gemflow.providers.flow_music.recon.recon_account", lambda account: {
        "build_id": "b1", "actions": {"composer_input": {}, "submit": {}}, "network_contract": {}})
    res = CliRunner().invoke(cli.main, ["flowmusic", "recon", "--account", "alice", "--json"])
    assert res.exit_code == 0, res.output
    data = json.loads(res.output)
    assert data["build_id"] == "b1" and "@" not in res.output


def test_flowmusic_doctor_reports_profile_and_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
    res = CliRunner().invoke(cli.main, ["flowmusic", "doctor", "--account", "alice", "--json"])
    assert res.exit_code == 1  # no profile/contract yet, but the command exists and reports machine-readable checks
    data = json.loads(res.output)
    assert data["profile"] is False and data["contract"] is False



def test_flowmusic_signed_in_is_false_when_login_cta_is_visible():
    from gemflow.providers.flow_music.auth import _signed_in

    class L:
        def __init__(self, n):
            self.n = n
        def count(self):
            return self.n

    class P:
        url = "https://www.flowmusic.app/"
        def locator(self, selector):
            if "textarea" in selector:
                return L(1)
            if "button" in selector:
                return L(2)
            return L(0)

    assert _signed_in(P()) is False
