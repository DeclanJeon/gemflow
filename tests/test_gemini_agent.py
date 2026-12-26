"""Gemini web agent surface (gemini.google.com/agent): request wording, defaults, selector contract."""

import pytest

from gemflow.config import Settings
from gemflow.domain import GenRequest, Success
from gemflow.providers.gemini_web.driver import GeminiWebProvider, _AgentCounts, _agent_prompt
from gemflow.providers.gemini_web.state import config


def test_agent_is_the_default_surface():
    assert Settings().gemini_web_surface == "agent"


def test_agent_selectors_are_configured_for_every_kind():
    ag, pr = config()["agent"], config()["agent_prompt"]
    assert ag["url"].endswith("/agent")
    for key in ("prompt_input", "plus_button", "send_button", "attachment", "turn", "card", "image", "viewer", "viewer_more", "viewer_close", "video_download",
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


def test_agent_prompt_asks_for_separate_images_in_one_message():
    p = _agent_prompt(GenRequest(kind="image", prompt="1) 산 2) 바다", count=2))
    assert "2장" in p and "별도의 이미지" in p and "1) 산 2) 바다" in p
    assert "별도의 이미지" not in _agent_prompt(GenRequest(kind="image", prompt="산"))


def test_agent_waits_for_every_requested_image():
    before = _AgentCounts(turns=4, cards=2, images=1, videos=1, tracks=1)
    assert not _AgentCounts(6, 3, 4, 1, 1).ready("image", before, count=4)
    assert _AgentCounts(6, 3, 5, 1, 1).ready("image", before, count=4)


class _ThreadPage:
    """The live quirk: the in-card menu always downloads the first picture; only the opened viewer is per image."""

    def __init__(self, pictures: list[bytes]):
        self.pictures, self.opened, self.source = pictures, None, 0
        self.after_reload = None
        self.ignored_clicks = 0
        self.reloaded = False  # in the session that drew them, pictures open a different viewer

    def reload(self, **kw):
        self.reloaded = True
        if self.after_reload is not None:  # the reloaded thread only holds the latest turns
            self.pictures = self.after_reload

    def locator(self, sel):
        return _Loc(self, sel)

    def get_by_role(self, role, name=None):
        return _Loc(self, f"{role}:{name}")

    def expect_download(self, timeout=0):
        page = self

        class Download:
            suggested_filename = "image.jpeg"

            def save_as(self, dest):
                dest.write_bytes(page.pictures[page.source])

        class Ctx:
            def __enter__(self):
                self.value = Download()
                return self

            def __exit__(self, *exc):
                return False

        return Ctx()


class _Loc:
    def __init__(self, page, sel, index=0, parent=""):
        self.page, self.sel, self.index, self.parent = page, sel, index, parent
        self.first = self.last = self if parent == "first" else None
        if self.first is None:
            self.first = self.last = _Loc(page, sel, index, "first")

    def count(self):
        return len(self.page.pictures)

    def get_attribute(self, name):
        return "https://img/" + self.page.pictures[self.index].decode()

    def nth(self, i):
        return _Loc(self.page, self.sel, i)

    def locator(self, sel):
        scope = self.sel + " " + sel
        return _Loc(self.page, scope, self.index)

    def filter(self, **kw):
        return self

    def scroll_into_view_if_needed(self):
        pass

    def hover(self):
        pass

    def wait_for(self, **kw):
        if self.page.opened is None:
            raise TimeoutError("viewer not open")

    def click(self):
        ag = config()["agent"]
        if self.sel == ag["image"]:
            if not self.page.reloaded:
                return
            if self.page.ignored_clicks:
                self.page.ignored_clicks -= 1
                return
            self.page.opened = self.index
        elif self.sel.endswith(ag["viewer_close"]):
            self.page.opened = None
        elif self.sel.startswith("menuitem"):
            self.page.source = self.page.opened if self.page.opened is not None else 0


def _download(tmp_path, monkeypatch, pictures, count, older=0):
    from gemflow.providers.gemini_web import driver

    monkeypatch.setattr(driver.time, "sleep", lambda _s: None)
    page = _ThreadPage(pictures)
    before = _AgentCounts(0, 0, older, 0, 0)
    now = _AgentCounts(0, 0, older + count, 0, 0)
    provider = GeminiWebProvider(Settings(accounts=["a"]))
    req = GenRequest(kind="image", prompt="x", count=count)
    return provider._agent_download(page, req, config()["agent"], before, now, tmp_path)


def test_each_generated_image_is_saved_from_its_own_viewer(tmp_path, monkeypatch):
    files = _download(tmp_path, monkeypatch, [b"a", b"b", b"c"], 3)
    assert [f.read_bytes() for f in files] == [b"a", b"b", b"c"]


def test_only_the_new_pictures_of_the_reloaded_thread_are_saved(tmp_path, monkeypatch):
    files = _download(tmp_path, monkeypatch, [b"old", b"a", b"b"], 2, older=1)
    assert [f.read_bytes() for f in files] == [b"a", b"b"]


def test_identical_downloads_are_reported_instead_of_succeeding(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="같은 이미지"):
        _download(tmp_path, monkeypatch, [b"a", b"a"], 2)


def test_agent_saves_what_was_drawn_when_it_stops_short_of_the_count(tmp_path, monkeypatch):
    from gemflow.providers.gemini_web import driver

    clock = [0.0]
    monkeypatch.setattr(driver.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(driver.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    monkeypatch.setattr(driver._AgentCounts, "read", classmethod(lambda cls, page, ag: cls(1, 1, 2, 0, 0)))
    monkeypatch.setattr(driver, "_agent_new_text", lambda *a: "2장을 만들었어요")
    monkeypatch.setattr(driver, "_agent_text", lambda *a: "")
    provider = GeminiWebProvider(Settings(accounts=["a"]))
    monkeypatch.setattr(provider, "_overlay_state", lambda page: None)
    saved = [tmp_path / "1.jpeg", tmp_path / "2.jpeg"]
    monkeypatch.setattr(provider, "_agent_download", lambda *a: saved)

    class Page:
        url = "https://gemini.google.com/agent"

    out = provider._agent_await(Page(), GenRequest(kind="image", prompt="x", count=4), config()["agent"],
                                _AgentCounts(0, 0, 0, 0, 0), tmp_path, 240)
    assert isinstance(out, Success) and out.files == saved
    assert clock[0] >= config()["agent"]["settle_s"]


def test_result_sentence_is_read_before_the_download_reloads_the_thread(tmp_path, monkeypatch):
    from gemflow.providers.gemini_web import driver

    thread = {"text": "사과를 그렸어요."}
    monkeypatch.setattr(driver, "_agent_text", lambda *a: thread["text"])
    provider = GeminiWebProvider(Settings(accounts=["a"]))
    monkeypatch.setattr(provider, "_agent_download", lambda *a: thread.clear() or thread.update(text="") or [tmp_path])
    counts = _AgentCounts(0, 0, 0, 0, 0)
    out = provider._agent_collect(None, GenRequest(kind="image", prompt="x"), {}, counts, counts, tmp_path)
    assert out.text == "사과를 그렸어요."


def test_new_pictures_are_saved_when_the_reloaded_thread_has_dropped_old_turns(tmp_path, monkeypatch):
    from gemflow.providers.gemini_web import driver

    monkeypatch.setattr(driver.time, "sleep", lambda _s: None)
    page = _ThreadPage([b"old1", b"old2", b"a", b"b"])
    page.after_reload = [b"old2", b"a", b"b"]
    before = _AgentCounts(0, 0, 2, 0, 0, seen=frozenset({"https://img/old1", "https://img/old2"}))
    now = _AgentCounts(0, 0, 4, 0, 0)
    files = GeminiWebProvider(Settings(accounts=["a"]))._agent_download(
        page, GenRequest(kind="image", prompt="x", count=2), config()["agent"], before, now, tmp_path)
    assert [f.read_bytes() for f in files] == [b"a", b"b"]


def test_old_pictures_are_never_saved_when_the_new_ones_do_not_come_back(tmp_path, monkeypatch):
    from gemflow.providers.gemini_web import driver

    clock = [0.0]
    monkeypatch.setattr(driver.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(driver.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    page = _ThreadPage([b"old1", b"a"])
    page.after_reload = [b"old1"]
    before = _AgentCounts(0, 0, 1, 0, 0, seen=frozenset({"https://img/old1"}))
    with pytest.raises(RuntimeError, match="새 이미지"):
        GeminiWebProvider(Settings(accounts=["a"]))._agent_download(
            page, GenRequest(kind="image", prompt="x"), config()["agent"], before,
            _AgentCounts(0, 0, 2, 0, 0), tmp_path)


def test_up_to_eight_images_fit_in_one_request():
    GenRequest(kind="image", prompt="x", count=8).validate()
    with pytest.raises(ValueError, match="1~8"):
        GenRequest(kind="image", prompt="x", count=9).validate()


def test_more_than_four_images_stay_on_the_gemini_agent():
    from gemflow.providers.aistudio import AiStudioProvider
    from gemflow.providers.flow_web.driver import FlowWebProvider

    many, four = (GenRequest(kind="image", prompt="x", count=n) for n in (5, 4))
    flow = FlowWebProvider(Settings(accounts=["a"], flow_agent_fallback=True))
    assert flow.unsupported_reason(four) is None and flow.unsupported_reason(many) is None  # the Flow agent
    api = AiStudioProvider(Settings(accounts=["a"]))
    api._key = lambda: "k"
    assert api.unsupported_reason(four) is None and "4장" in api.unsupported_reason(many)
    assert GeminiWebProvider(Settings(accounts=["a"])).unsupported_reason(many) is None


def test_waiting_time_grows_with_the_number_of_images():
    from gemflow.providers.gemini_web.driver import hard_limit_s, wait_limit_s

    base = config()["timeouts_s"]["image"]
    assert wait_limit_s("image") == wait_limit_s("image", 4) == base
    assert wait_limit_s("image", 8) == base + 4 * 60
    assert hard_limit_s("image", 8) == wait_limit_s("image", 8) + 300
    assert wait_limit_s("video", 1) == config()["timeouts_s"]["video"]


def test_a_viewer_that_does_not_open_is_retried_after_a_reload(tmp_path, monkeypatch):
    from gemflow.providers.gemini_web import driver

    monkeypatch.setattr(driver.time, "sleep", lambda _s: None)
    page = _ThreadPage([b"a", b"b"])
    page.ignored_clicks = 1
    files = GeminiWebProvider(Settings(accounts=["a"]))._agent_download(
        page, GenRequest(kind="image", prompt="x", count=2), config()["agent"],
        _AgentCounts(0, 0, 0, 0, 0), _AgentCounts(0, 0, 2, 0, 0), tmp_path)
    assert [f.read_bytes() for f in files] == [b"a", b"b"]
