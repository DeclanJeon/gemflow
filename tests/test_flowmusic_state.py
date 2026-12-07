from datetime import datetime

import pytest

from gemflow.domain import AuthRequired, Blocked, ContentRefused, QuotaExhausted, Transient

NOW = datetime(2026, 12, 8, 1, 0)


def test_flowmusic_profile_is_separate_from_gemini_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
    from gemflow.providers.flow_music import browser as fb
    from gemflow.providers.gemini_web import browser as gb

    assert fb.profile_dir("alice") != gb.profile_dir("alice")
    assert "profiles-flowmusic" in str(fb.profile_dir("alice"))


def test_flowmusic_lock_is_separate_and_excludes_second_owner(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
    from gemflow.providers.flow_music.browser import ProfileBusy, profile_lock
    from gemflow.providers.gemini_web.browser import profile_lock as gemini_lock

    with profile_lock("alice"):
        with gemini_lock("alice"):  # same account may still use Gemini in another provider path
            pass
        with pytest.raises(ProfileBusy):
            with profile_lock("alice", wait_s=0):
                pass


@pytest.mark.parametrize("text", [
    "You're out of credits. Come back tomorrow.",
    "크레딧이 부족합니다",
    "You have run out of generation credits",
])
def test_flowmusic_out_of_credits_is_quota(text):
    from gemflow.providers.flow_music.state import classify

    out = classify(text, "https://www.flowmusic.app/", NOW)
    assert isinstance(out, QuotaExhausted)


def test_flowmusic_auth_and_blocked_and_refusal_and_error():
    from gemflow.providers.flow_music.state import classify

    assert isinstance(classify("", "https://accounts.google.com/signin", NOW), AuthRequired)
    assert isinstance(classify("unusual traffic detected", "https://www.flowmusic.app/", NOW), Blocked)
    assert isinstance(classify("I can't create that song because it violates policy", "https://www.flowmusic.app/", NOW), ContentRefused)
    assert isinstance(classify("Something went wrong. Please try again.", "https://www.flowmusic.app/", NOW), Transient)


def test_flowmusic_normal_generated_text_is_not_a_state():
    from gemflow.providers.flow_music.state import classify

    assert classify("Your song is ready. Download MP3 or WAV.", "https://www.flowmusic.app/", NOW) is None



def test_public_landing_recon_selector_names_are_the_baseline():
    from gemflow.providers.flow_music.state import config

    ui = config()["ui"]
    assert ui["composer_input"] == "Chat message"
    assert ui["submit"] == "Send message"
