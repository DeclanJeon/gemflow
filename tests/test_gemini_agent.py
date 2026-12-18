"""Gemini web agent surface (gemini.google.com/agent): request wording, defaults, selector contract."""

from gemflow.config import Settings
from gemflow.domain import GenRequest
from gemflow.providers.gemini_web.driver import GeminiWebProvider, _AgentCounts, _agent_prompt
from gemflow.providers.gemini_web.state import config


def test_agent_is_the_default_surface():
    assert Settings().gemini_web_surface == "agent"


def test_agent_selectors_are_configured_for_every_kind():
    ag, pr = config()["agent"], config()["agent_prompt"]
    assert ag["url"].endswith("/agent")
    for key in ("prompt_input", "plus_button", "send_button", "attachment", "turn", "card", "image", "image_more", "video_download",
                "music_download", "music_menu_item"):
        assert ag[key]
    assert set(pr) == {"music", "image", "video"}


def test_agent_prompt_is_plain_language_with_options():
    p = _agent_prompt(GenRequest(kind="video", prompt="코스모스 꽃밭", aspect="16:9", duration=10))
    assert "동영상" in p and "코스모스 꽃밭" in p and "10초" in p and "16:9" in p
    p = _agent_prompt(GenRequest(kind="image", prompt="사과", count=2))
    assert "이미지" in p and "2장" in p
    assert "30초" in _agent_prompt(GenRequest(kind="music", prompt="lofi", clip=True))


def test_agent_counts_detect_only_new_results():
    before = _AgentCounts(turns=4, cards=2, images=1, videos=1, tracks=1)
    assert not _AgentCounts(5, 2, 1, 1, 1).ready("image", before)
    assert _AgentCounts(6, 3, 2, 1, 1).ready("image", before)
    assert _AgentCounts(6, 3, 1, 2, 1).ready("video", before)
    assert _AgentCounts(6, 3, 1, 1, 2).ready("music", before)
    assert not _AgentCounts(6, 3, 1, 1, 2).ready("video", before)


def test_agent_surface_does_not_offer_chat_only_options():
    p = GeminiWebProvider(Settings(accounts=["a"]))
    assert "--transparent" in (p.unsupported_reason(GenRequest(kind="image", prompt="x", transparent=True)) or "")
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", model="veo")) is not None


def test_pick_sentence_skips_ui_noise_and_tags():
    from gemflow.providers.gemini_web.driver import _pick_sentence

    assert _pick_sentence("수정\nreply\n<USER_REQUEST>\n사과 이미지를 그렸어요.\n0:00 / 0:10") == "사과 이미지를 그렸어요."
    assert _pick_sentence("reply\nmore_horiz") == ""


def test_paste_files_builds_a_datatransfer_paste_event(tmp_path):
    from gemflow.providers.gemini_web import browser

    f = tmp_path / "ref.png"
    f.write_bytes(b"\x89PNG")
    seen = {}

    class Page:
        def evaluate(self, js, arg):
            seen.update(arg)
            return {"ok": True, "handled": True, "n": len(arg["files"])}

    assert browser.paste_files(Page(), "div.editor", [f]) is True
    assert seen["sel"] == "div.editor" and seen["files"][0]["name"] == "ref.png"
    assert seen["files"][0]["type"] == "image/png" and seen["files"][0]["b64"]

    class Refusing:
        def evaluate(self, js, arg):
            return {"ok": True, "handled": False}

    assert browser.paste_files(Refusing(), "div.editor", [f]) is False
