import pytest
from datetime import datetime

from gemflow.domain import AuthRequired, Blocked, ContentRefused, QuotaExhausted
from gemflow.providers.gemini_web.state import classify, parse_reset

NOW = datetime(2026, 12, 2, 1, 0)


def test_quota_with_reset_time():
    out = classify("음악 생성 사용량 한도에 도달했습니다. 오전 3:10에 다시 사용할 수 있습니다.", "https://gemini.google.com/app/x", NOW)
    assert isinstance(out, QuotaExhausted) and out.reset_at and out.reset_at.hour == 3


def test_quota_english():
    assert isinstance(classify("You've reached your limit for video generation", "https://gemini.google.com/app", NOW),
                       QuotaExhausted)


def test_login_by_url():
    assert isinstance(classify("", "https://accounts.google.com/v3/signin/identifier", NOW), AuthRequired)


def test_blocked():
    assert isinstance(classify("We noticed unusual activity from your network", "https://gemini.google.com/app", NOW),
                      Blocked)


def test_refused():
    assert isinstance(classify("죄송하지만 해당 요청으로는 이미지를 생성할 수 없습니다.", "https://gemini.google.com/app", NOW),
                      ContentRefused)


def test_normal_text_none():
    assert classify("요청하신 대로 어쿠스틱 팝 곡을 만들었습니다. 0:00 / 2:01",
                    "https://gemini.google.com/app/x", NOW) is None


def test_parse_reset_variants():
    assert parse_reset("오후 2:05에 재설정", NOW).hour == 14
    assert parse_reset("resets at 7:30 PM", NOW).hour == 19
    r = parse_reset("오전 0:30", NOW)
    assert r.day == 3  # earlier than now -> tomorrow
    assert parse_reset("no time here", NOW) is None


def test_generic_gemini_failure_is_transient_not_drift():
    from gemflow.domain import Transient

    out = classify("요청을 처리하는 데 어려움이 있습니다. 대신 다른 것을 도와드릴까요?",
                   "https://gemini.google.com/app/x", NOW)
    assert isinstance(out, Transient)


@pytest.mark.parametrize("text", ["오류가 발생한 것 같습니다. 다른 작업을 도와드릴까요?", "문제가 발생했습니다 (4)"])
def test_more_gemini_error_phrases_are_transient(text):
    from gemflow.domain import Transient

    assert isinstance(classify(text, "https://gemini.google.com/app/x", NOW), Transient)


def test_gemini_capacity_message_is_a_short_quota_cooldown():
    from datetime import timedelta

    out = classify("죄송합니다. 현재 동영상 생성 트래픽이 비정상적으로 높아 최대 용량에 도달했습니다. 나중에 다시 시도해 주세요.",
                   "https://gemini.google.com/app/x", NOW)
    assert isinstance(out, QuotaExhausted)  # falls through to the next route instead of hammering the same one
    assert out.reset_at is not None and timedelta(minutes=10) <= out.reset_at - NOW.astimezone() <= timedelta(minutes=20)
