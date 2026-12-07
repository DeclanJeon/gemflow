from pathlib import Path

from gemflow.domain import GenRequest, QuotaExhausted, Success, UiDrift
from gemflow.providers.flow_music.driver import FlowMusicProvider, effective_prompt
from gemflow.providers.flow_music.contract import ContractStore
from tests.support import S


def test_flowmusic_unsupported_reference_files_and_model_override():
    p = FlowMusicProvider(S())
    assert p.unsupported_reason(GenRequest(kind="image", prompt="p"))
    assert "참조" in (p.unsupported_reason(GenRequest(kind="music", prompt="p", refs=("a.mp3",))) or "")
    assert "모델" in (p.unsupported_reason(GenRequest(kind="music", prompt="p", model="x")) or "")


def test_clip_prompt_requests_a_short_song_without_promising_exact_duration():
    text = effective_prompt(GenRequest(kind="music", prompt="lofi beat", clip=True))
    assert "lofi beat" in text and "short" in text.lower()
    assert "30" not in text


class Locator:
    def __init__(self, page, key, items=None):
        self.page = page
        self.key = key
        self.items = items if items is not None else []
        self.first = self

    def count(self):
        return len(self.items)

    def nth(self, i):
        return Locator(self.page, self.key, [self.items[i]])

    def wait_for(self, **kw):
        if not self.items:
            raise TimeoutError(self.key)

    def click(self):
        self.page.clicks.append(self.key)
        if self.key[1] == "Send message":
            self.page.generated = True
        if self.key[1] == "Download":
            self.page.download_clicks += 1

    def fill(self, text):
        self.page.filled = text

    def inner_text(self):
        return self.page.app_text


class Download:
    suggested_filename = "song.mp3"

    def save_as(self, dest):
        Path(dest).write_bytes(b"mp3")


class ExpectDownload:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    @property
    def value(self):
        return Download()


class Page:
    url = "https://www.flowmusic.app/"

    def __init__(self, tmp_path, monkeypatch, app_text=""):
        self.clicks = []
        self.filled = ""
        self.app_text = app_text
        self.generated = False
        self.download_clicks = 0
        self.downloads = [object(), object()]
        monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
        store = ContractStore(tmp_path / "contract.json")
        store.save({
            "surface": "flow_music", "build_id": "b1", "locale": "en-US", "viewport": "1440x960",
            "actions": {
                "composer_input": {"role": "textbox", "name": "Chat message"},
                "submit": {"role": "button", "name": "Send message"},
                "download": {"role": "button", "name": "Download"},
            },
        })
        self.contract_path = tmp_path / "contract.json"

    def evaluate(self, script, arg=None):
        if "wanted" in script:
            return {"build_id": "b1", "locale": "en-US", "viewport": "1440x960", "controls": [], "wanted": arg}
        return self.app_text

    def get_by_role(self, role, name=None):
        if (role, name) in {("textbox", "Chat message"), ("button", "Send message")}:
            return Locator(self, (role, name), [object()])
        if name == "Download":
            return Locator(self, (role, name), self.downloads if self.generated else [])
        return Locator(self, (role, name), [])

    def locator(self, selector):
        present = selector == "body" or any(x in selector for x in ("textarea", "input[type='text']", "contenteditable"))
        return Locator(self, ("css", selector), [object()] if present else [])

    def expect_download(self, **kw):
        return ExpectDownload()


def test_generate_in_page_downloads_two_ab_variants(tmp_path, monkeypatch):
    page = Page(tmp_path, monkeypatch)
    p = FlowMusicProvider(S(), contract_path=page.contract_path)
    out = p._generate_in_page(page, GenRequest(kind="music", prompt="lofi", clip=True), "alice", tmp_path / "out")
    assert isinstance(out, Success)
    assert len(out.files) == 2 and all(f.suffix == ".mp3" for f in out.files)
    assert out.meta["variant_count"] == 2 and out.meta["format"] == "mp3"
    assert out.meta["contract_build_id"] == "b1"
    assert out.meta["clip_length_requested"] is True and out.meta["clip_length_guaranteed"] is False
    assert "short" in page.filled.lower()
    assert page.download_clicks == 2


def test_out_of_credits_app_state_is_quota(tmp_path, monkeypatch):
    page = Page(tmp_path, monkeypatch, app_text="You're out of credits")
    p = FlowMusicProvider(S(), contract_path=page.contract_path)
    out = p._generate_in_page(page, GenRequest(kind="music", prompt="lofi"), "alice", tmp_path / "out")
    assert isinstance(out, QuotaExhausted)


def test_missing_or_mismatched_contract_fails_closed_without_clicking(tmp_path, monkeypatch):
    page = Page(tmp_path, monkeypatch)
    page.contract_path = tmp_path / "missing.json"
    p = FlowMusicProvider(S(), contract_path=page.contract_path)
    out = p._generate_in_page(page, GenRequest(kind="music", prompt="lofi"), "alice", tmp_path / "out")
    assert isinstance(out, UiDrift)
    assert page.clicks == [] and not page.filled



def test_public_login_cta_produces_auth_required_before_generation(tmp_path, monkeypatch):
    from gemflow.domain import AuthRequired

    page = Page(tmp_path, monkeypatch)
    original_locator = page.locator

    def locator(selector):
        if 'has-text("Log in")' in selector:
            return Locator(page, ("css", selector), [object()])
        return original_locator(selector)

    page.locator = locator
    p = FlowMusicProvider(S(), contract_path=page.contract_path)
    out = p._generate_in_page(page, GenRequest(kind="music", prompt="lofi"), "alice", tmp_path / "out")
    assert isinstance(out, AuthRequired)
    assert not page.filled



def test_missing_download_action_uses_baseline_and_preexisting_buttons_are_not_downloaded(tmp_path, monkeypatch):
    import json

    page = Page(tmp_path, monkeypatch)
    c = json.loads(page.contract_path.read_text())
    del c["actions"]["download"]
    page.contract_path.write_text(json.dumps(c))
    page.downloads = [object()]  # an old library/download button exists before this generation

    original_get = page.get_by_role

    def get_by_role(role, name=None):
        if name == "Download":
            return Locator(page, (role, name), page.downloads + [object()] if page.generated else page.downloads[:1])
        return original_get(role, name=name)

    page.get_by_role = get_by_role
    p = FlowMusicProvider(S(), contract_path=page.contract_path)
    out = p._generate_in_page(page, GenRequest(kind="music", prompt="lofi"), "alice", tmp_path / "out")
    assert isinstance(out, Success)
    assert len(out.files) == 1  # only the newly added button after the pre-existing one
