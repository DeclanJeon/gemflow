import json

import pytest

from tests.support import S
from gemflow.config import Settings
from gemflow.providers.flow import CONTRACT
from gemflow.store import Store
from gemflow.updater import Updater

HELP_ALL = " ".join(o for opts in CONTRACT.values() for o in opts)
PROBE = json.dumps({"status": "fail", "error": {"type": "https://gflow-cli.dev/errors/bad-parameter",
                    "charged": "no", "exit_code": 2, "exit_code_legacy": 2}})
MODELS = json.dumps({"image": {"models": [{"name": "NARWHAL", "aliases": ["nano2"]}, {"name": "NB3", "aliases": ["nano3"]}]},
                     "video": {"models": [{"name": "omni_1_2_flash", "aliases": ["omni-1.2-flash", "omni-1.2"]}]}})


class Resp:
    def __init__(self, code, data=None, headers=None):
        self.status_code, self._d, self.headers = code, data, headers or {}

    def json(self):
        return self._d


class FakeHttp:
    def __init__(self, latest="0.112.0", pypi=True, prerelease=False):
        self.latest, self.pypi, self.pre = latest, pypi, prerelease
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append((url, headers or {}))
        if "api.github.com" in url:
            if headers and headers.get("If-None-Match") == "etag1":
                return Resp(304)
            return Resp(200, {"tag_name": f"v{self.latest}", "prerelease": self.pre}, {"ETag": "etag1"})
        return Resp(200 if self.pypi else 404, {})


class FakeGflow:
    """Simulates `uv tool install` + gflow commands; `broken` versions fail verification."""

    def __init__(self, installed="0.111.0", broken=()):
        self.version, self.broken, self.calls = installed, set(broken), []

    def __call__(self, argv, env, timeout):
        self.calls.append(argv)
        if argv[0] == "uv":
            self.version = argv[3].split("==")[1]
            return 0, "", ""
        if argv[0] == "pgrep":
            return 1, "", ""
        cmd = argv[1:]
        if cmd == ["--version"]:
            return 0, f"gflow, version {self.version}\n", ""
        if self.version in self.broken and cmd[-1] == "--help":
            return 0, "Usage: nothing", ""
        if cmd[-1] == "--help":
            return 0, HELP_ALL, ""
        if cmd[:2] == ["image", "i2i"]:
            return 2, PROBE, ""
        if cmd[:1] == ["models"]:
            return 0, MODELS, ""
        return 0, "ok", ""


def mk(tmp_path, http=None, gflow=None):
    store = Store(tmp_path / "db")
    notes = []
    u = Updater(S(), store, http=http or FakeHttp(), runner=gflow or FakeGflow(), notify=notes.append)
    u.gflow_lock_dir = tmp_path / "no-locks"
    return u, store, notes


def test_updates_and_verifies(tmp_path):
    u, store, notes = mk(tmp_path)
    r = u.run()
    assert r["result"] == "updated" and r["version"] == "0.112.0"
    assert store.meta_get("gflow_prev") == "0.111.0"
    assert notes and "0.112.0" in notes[0]


def test_up_to_date_uses_etag(tmp_path):
    g = FakeGflow(installed="0.112.0")
    http = FakeHttp()
    u, *_ = mk(tmp_path, http, g)
    assert u.run()["result"] == "up-to-date"
    assert u.run()["result"] == "up-to-date"
    assert http.calls[-1][1].get("If-None-Match") == "etag1"


def test_skips_when_pypi_missing(tmp_path):
    u, *_ = mk(tmp_path, FakeHttp(pypi=False))
    assert u.run()["result"] == "waiting-pypi"


def test_prerelease_ignored(tmp_path):
    u, *_ = mk(tmp_path, FakeHttp(prerelease=True))
    assert u.run()["result"] == "up-to-date"


def test_verify_failure_rolls_back_and_blocks(tmp_path):
    g = FakeGflow(broken={"0.112.0"})
    u, store, notes = mk(tmp_path, gflow=g)
    r = u.run()
    assert r["result"] == "rolled-back" and g.version == "0.111.0"
    assert "0.112.0" in u.blocked()
    assert any("되돌림" in n for n in notes)
    assert u.run()["result"] == "blocked"


def test_deferred_when_job_running(tmp_path):
    from gemflow.domain import GenRequest
    u, store, _ = mk(tmp_path)
    jid = store.create_job(GenRequest(kind="music", prompt="x"), None, None)
    store.set_job(jid, status="running")
    assert u.run()["result"] == "deferred"


def test_manual_rollback_and_unblock(tmp_path):
    g = FakeGflow()
    u, store, _ = mk(tmp_path, gflow=g)
    u.run()
    r = u.rollback()
    assert r["result"] == "rolled-back" and g.version == "0.111.0" and "0.112.0" in u.blocked()
    u.unblock("0.112.0")
    assert "0.112.0" not in u.blocked()


def test_deferred_when_gflow_profile_lease_held(tmp_path):
    import fcntl
    locks = tmp_path / "locks"
    locks.mkdir()
    f = open(locks / "profile_alice-abc.lock", "w")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    u, *_ = mk(tmp_path)
    u.gflow_lock_dir = locks
    r = u.run()
    assert r["result"] == "deferred" and "프로필" in r["reason"]
    fcntl.flock(f, fcntl.LOCK_UN)
    f.close()
    assert u.run()["result"] == "updated"
