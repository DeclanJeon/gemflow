import threading
import time

from gemflow.providers.gemini_web import browser


def test_watchdog_kills_after_limit():
    killed = threading.Event()
    with browser.watchdog("main", 0.15, kill=lambda acct: killed.set()):
        assert killed.wait(2)


def test_watchdog_cancelled_on_normal_exit():
    calls = []
    with browser.watchdog("main", 0.2, kill=lambda acct: calls.append(acct)):
        pass
    time.sleep(0.4)
    assert calls == []


def test_watchdog_passes_account():
    got = []
    done = threading.Event()
    with browser.watchdog("backup", 0.1, kill=lambda a: (got.append(a), done.set())):
        done.wait(2)
    assert got == ["backup"]


def test_kill_command_targets_only_this_profile(gemflow_home):
    argv = browser.kill_argv("main")
    assert argv[:2] == ["pkill", "-f"] and f"--user-data-dir={browser.profile_dir('main')}" in argv[2]
    assert "backup" not in argv[2]


def test_hard_limit_exceeds_kind_timeout():
    from gemflow.providers.gemini_web.driver import hard_limit_s

    assert hard_limit_s("music") > 420 and hard_limit_s("video") > 900 and hard_limit_s("image") > 240
