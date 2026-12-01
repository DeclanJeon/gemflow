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
