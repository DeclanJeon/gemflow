from unittest.mock import MagicMock

from gemflow.config import Settings
from gemflow.providers.gemini_web.driver import GeminiWebProvider


def fake_page(current_text: str):
    page = MagicMock()
    btn = MagicMock()
    btn.inner_text.return_value = current_text
    page.locator.return_value.first = btn
    return page, btn


def test_set_mode_switches_and_returns_previous():
    page, btn = fake_page("Neon 높음")
    p = GeminiWebProvider(Settings(gemini_web_mode="자동 모드"))
    prev = p._set_mode(page, "자동 모드")
    assert prev == "Neon"
    btn.click.assert_called_once()
    page.get_by_role.assert_called_with("menuitemradio", name=__import__("re").compile("자동\\ 모드"))


def test_set_mode_noop_when_already_selected():
    page, btn = fake_page("자동 모드")
    p = GeminiWebProvider(Settings())
    assert p._set_mode(page, "자동 모드") is None
    btn.click.assert_not_called()


def test_set_mode_noop_when_disabled():
    page, btn = fake_page("Neon 높음")
    assert GeminiWebProvider(Settings(gemini_web_mode=""))._set_mode(page, "") is None
    btn.click.assert_not_called()


def test_restore_mode_picks_previous_entry():
    page, btn = fake_page("자동 모드")
    GeminiWebProvider(Settings())._restore_mode(page, "Neon")
    btn.click.assert_called_once()
    page.get_by_role.assert_called_with("menuitemradio", name=__import__("re").compile("Neon"))


def test_restore_mode_never_raises():
    page, btn = fake_page("자동 모드")
    btn.click.side_effect = RuntimeError("page closed")
    GeminiWebProvider(Settings())._restore_mode(page, "Neon")  # best effort


def test_default_mode_is_auto():
    assert Settings().gemini_web_mode == "자동 모드"
