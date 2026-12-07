import json

from gemflow.providers.flow_music.contract import ContractStore, redact_schema, validate_page_contract


class Locator:
    def __init__(self, n):
        self.n = n

    def count(self):
        return self.n


class Page:
    def __init__(self, present):
        self.present = set(present)

    def get_by_role(self, role, name=None):
        return Locator(1 if (role, name) in self.present else 0)


def contract(actions=None):
    return {
        "surface": "flow_music",
        "build_id": "build-1",
        "locale": "en-US",
        "viewport": "1440x960",
        "actions": actions or {
            "composer_input": {"role": "textbox", "name": "Ask Producer", "bbox": {"x": 1, "y": 2}},
            "submit": {"role": "button", "name": "Generate", "bbox": {"x": 3, "y": 4}},
            "download": {"role": "button", "name": "Download"},
        },
        "states": {"out_of_credits": ["You're out of credits"]},
    }


def test_contract_store_returns_none_on_build_locale_or_viewport_mismatch(tmp_path):
    store = ContractStore(tmp_path / "contract.json")
    store.save(contract())
    assert store.load_or_stale("build-1", "en-US", "1440x960") is not None
    assert store.load_or_stale("build-2", "en-US", "1440x960") is None
    assert store.load_or_stale("build-1", "ko-KR", "1440x960") is None
    assert store.load_or_stale("build-1", "en-US", "1280x800") is None


def test_validate_page_contract_requires_role_and_accessible_name_not_bbox():
    c = contract()
    c["actions"]["submit"]["bbox"] = {"x": 9999, "y": 9999}  # diagnostic only: moved pixels must not drift-fail
    missing = validate_page_contract(Page({("textbox", "Ask Producer"), ("button", "Generate"), ("button", "Download")}), c)
    assert missing == []
    missing = validate_page_contract(Page({("textbox", "Ask Producer"), ("button", "Download")}), c)
    assert missing == ["submit"]


def test_redact_schema_removes_tokens_cookies_authorization_and_emails():
    raw = {
        "headers": {"authorization": "Bearer secret", "cookie": "sid=secret", "x-safe": "ok"},
        "body": {"access_token": "secret", "refresh_token": "secret", "nested": {"id_token": "secret", "note": "mail me@example.com"}},
        "url": "https://x.test/conversation/abc123?access_token=secret",
    }
    red = redact_schema(raw)
    text = json.dumps(red)
    assert "secret" not in text and "me@example.com" not in text
    assert red["headers"]["x-safe"] == "ok"
    assert red["body"]["nested"]["note"] == "mail <redacted-email>"


def test_network_contract_keeps_method_path_and_key_tree_only():
    from gemflow.providers.flow_music.recon import network_entry

    entry = network_entry(
        "POST",
        "https://wb.flowmusic.app/conversation/019abc/messages",
        {"authorization": "Bearer secret", "content-type": "application/json"},
        {"prompt": "hello", "token": "secret", "files": [{"id": "u1", "name": "x.mp3"}]},
    )
    assert entry["method"] == "POST"
    assert entry["path"] == "/conversation/{id}/messages"
    assert "authorization" not in json.dumps(entry).lower()
    assert "secret" not in json.dumps(entry)
    assert entry["request_keys"] == {"files": [{"id": "string", "name": "string"}], "prompt": "string", "token": "string"}
