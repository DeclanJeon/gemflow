"""Tests for per-project Flow isolation (registry + .flow-project.json + guards)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from gemflow import flow_projects
from gemflow.domain import GenRequest, UiDrift
from gemflow.providers.flow_web.driver import FlowWebProvider
from gemflow.providers.gemini_web.driver import GeminiWebProvider
from tests.support import S


def test_normalize_project_key_validation():
    assert flow_projects.normalize_project_key("my-series_01") == "my-series_01"
    u = "3D9E9F61-24E8-4735-B73A-50E9307FC7EB"
    assert flow_projects.normalize_project_key(u) == u.lower()
    for bad in ("", "  ", "../escape", "a/b", "bad key", "-leading"):
        with pytest.raises(ValueError):
            flow_projects.normalize_project_key(bad)


def test_legacy_txt_seeds_default_without_polluting_named_projects(gemflow_home):
    legacy = flow_projects.legacy_project_file("alice")
    legacy_id = "11111111-1111-1111-1111-111111111111"
    legacy.write_text(legacy_id, encoding="utf-8")

    reg = flow_projects.load_registry("alice")
    assert reg["default"] == {"id": legacy_id, "title": "gemflow"}

    named_id = "22222222-2222-2222-2222-222222222222"
    flow_projects.record_project("alice", "series-alpha", named_id, title="series-alpha")

    reg2 = flow_projects.load_registry("alice")
    assert reg2["default"]["id"] == legacy_id
    assert reg2["series-alpha"] == {"id": named_id, "title": "series-alpha"}
    assert legacy.read_text(encoding="utf-8").strip() == legacy_id


def test_anchor_lookup_walks_up_and_syncs_uuid(tmp_path, gemflow_home):
    root = tmp_path / "work" / "project-a"
    nested = root / "scenes" / "ep01"
    nested.mkdir(parents=True)
    anchor_file = flow_projects.write_anchor(root, "project-a")

    key, apath, adata = flow_projects.resolve_project(None, start=nested)
    assert key == "project-a"
    assert apath == anchor_file
    assert adata["project_key"] == "project-a"

    # Explicit different --project overrides anchor and does NOT reuse anchor_path
    k2, ap2, ad2 = flow_projects.resolve_project("project-b", start=nested)
    assert k2 == "project-b"
    assert ap2 is None
    assert ad2 is None

    # Recording UUID with matching anchor updates both registry and anchor file
    uid = "33333333-3333-3333-3333-333333333333"
    flow_projects.record_project("alice", "project-a", uid, title="project-a", anchor_path=anchor_file)
    assert json.loads(anchor_file.read_text(encoding="utf-8"))["flow_project_id"] == uid
    assert flow_projects.load_registry("alice")["project-a"]["id"] == uid


def test_domain_allows_project_on_image_and_video_but_not_music():
    GenRequest(kind="image", prompt="x", project="series-a").validate()
    GenRequest(kind="video", prompt="x", project="series-a").validate()
    with pytest.raises(ValueError):
        GenRequest(kind="music", prompt="x", project="series-a").validate()
    with pytest.raises(ValueError):
        GenRequest(kind="video", prompt="x", thinking="high").validate()


def test_provider_capability_guards_for_project():
    fw = FlowWebProvider(S(accounts=["alice"]))
    gw = GeminiWebProvider(S(accounts=["alice"]))
    assert fw.unsupported_reason(GenRequest(kind="image", prompt="x", project="series-a")) is None
    assert fw.unsupported_reason(GenRequest(kind="video", prompt="x", project="series-a")) is None
    assert fw.unsupported_reason(GenRequest(kind="image", prompt="x", project="../bad")) is not None
    # gemini_web must NEVER accept a project-scoped request (prevents fallback contamination)
    assert gw.unsupported_reason(GenRequest(kind="image", prompt="x", project="series-a")) is not None
    assert gw.unsupported_reason(GenRequest(kind="video", prompt="x", project="series-a")) is not None


class _FakeLocator:
    def __init__(self, count=0, value="", text=""):
        self._count = count
        self._value = value
        self._text = text

    def locator(self, *_a, **_kw):
        return self

    @property
    def first(self):
        return self

    def count(self):
        return self._count

    def input_value(self):
        return self._value

    def inner_text(self):
        return self._text


def test_open_project_verifies_title_and_fails_closed_on_mismatch(gemflow_home, monkeypatch):
    uid = "44444444-4444-4444-4444-444444444444"
    flow_projects.record_project("alice", "drama-s1", uid, title="drama-s1")

    fw = FlowWebProvider(S(accounts=["alice"]))
    h = MagicMock()
    page = MagicMock()
    page.url = f"https://flow.google.com/project/{uid}"
    monkeypatch.setattr(fw, "_body", lambda _p: "ok")
    monkeypatch.setattr(fw, "_dismiss_overlays", lambda _p, _h: None)
    monkeypatch.setattr(fw, "_composer", lambda _p: _FakeLocator(count=1))

    # Mismatched title -> fail closed!
    page.locator = lambda sel: _FakeLocator(count=1, value="other-unrelated-project") if "수정 가능한 텍스트" in sel else _FakeLocator(count=1)
    out = fw._open_project(page, h, "alice", req_project="drama-s1")
    assert isinstance(out, UiDrift)
    assert "불일치" in out.detail

    # Matching title -> succeed!
    page.locator = lambda sel: _FakeLocator(count=1, value="drama-s1") if "수정 가능한 텍스트" in sel else _FakeLocator(count=1)
    assert fw._open_project(page, h, "alice", req_project="drama-s1") is None


def test_open_project_explicit_uuid_fails_closed_instead_of_creating_new(gemflow_home, monkeypatch):
    uid = "55555555-5555-5555-5555-555555555555"
    fw = FlowWebProvider(S(accounts=["alice"]))
    h = MagicMock()
    page = MagicMock()
    page.url = "https://flow.google.com/"  # redirected / missing
    monkeypatch.setattr(fw, "_body", lambda _p: "home")
    monkeypatch.setattr(fw, "_dismiss_overlays", lambda _p, _h: None)
    monkeypatch.setattr(fw, "_composer", lambda _p: _FakeLocator(count=0))

    out = fw._open_project(page, h, "alice", req_project=uid)
    assert isinstance(out, UiDrift)
    assert uid in out.detail


def test_cli_video_auto_binds_anchor_project_to_prevent_fallback_leak(tmp_path, gemflow_home, monkeypatch):
    from click.testing import CliRunner
    from gemflow import cli

    flow_projects.write_anchor(tmp_path, "anchored-drama")
    captured = {}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_run", lambda req, *_a, **_kw: captured.setdefault("req", req))

    res = CliRunner().invoke(cli.main, ["video", "test shot"])
    assert res.exit_code == 0, res.output
    assert captured["req"].project == "anchored-drama"
