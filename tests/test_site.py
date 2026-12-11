import json
from pathlib import Path

import pytest
from PIL import Image

from gemflow import site as st
from gemflow.domain import GenRequest


def png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (96, 54), (20, 40, 90)).save(path)
    return path


def spec_dict():
    return {
        "title": "AI 음악 앱",
        "theme": {"mode": "dark", "accent": "#7c5cff", "font": "system"},
        "sections": [
            {"id": "hero", "kind": "hero", "heading": "AI 음악 앱", "copy": "브랜드 사운드를 몇 분 만에",
             "image_prompt": "neon studio with floating waveforms", "cta": "시작하기"},
            {"id": "features", "kind": "cards", "heading": "기능", "items": [
                {"title": "생성", "body": "음악과 이미지를 만든다"},
                {"title": "검수", "body": "품질을 비교한다"},
            ]},
            {"id": "cta", "kind": "cta", "heading": "지금 시작", "copy": "첫 캠페인을 만들어 보세요", "cta": "무료로 시작"},
        ],
    }


def spec():
    return st.SiteSpec.from_dict(spec_dict())


class FakeGen:
    def __init__(self, tmp: Path, fail_at=None):
        self.tmp = tmp
        self.fail_at = fail_at
        self.requests = []

    def __call__(self, req: GenRequest):
        n = len(self.requests)
        self.requests.append(req)
        if self.fail_at is not None and n == self.fail_at:
            raise st.SiteError("생성 실패")
        return [png(self.tmp / f"gen{n}.png")]


def test_spec_validation_and_roundtrip():
    s = spec()
    assert s.title == "AI 음악 앱" and s.theme.accent == "#7c5cff" and len(s.sections) == 3
    assert st.SiteSpec.from_dict(s.to_dict()) == s
    for bad, msg in [
        ({**spec_dict(), "sections": []}, "section"),
        ({**spec_dict(), "sections": [{**spec_dict()["sections"][0], "id": "../hero"}]}, "id"),
        ({**spec_dict(), "sections": [spec_dict()["sections"][0], spec_dict()["sections"][0]]}, "중복"),
        ({**spec_dict(), "sections": [{**spec_dict()["sections"][0], "kind": "mystery"}]}, "kind"),
    ]:
        with pytest.raises(ValueError, match=msg):
            st.SiteSpec.from_dict(bad)


def test_plan_site_builds_hero_cards_cta_scaffold():
    s = st.plan_site("AI 음악 앱 랜딩", sections=4)
    assert len(s.sections) == 4
    assert s.sections[0].kind == "hero" and s.sections[-1].kind == "cta"
    assert any(sec.kind == "cards" for sec in s.sections)
    assert s.sections[0].image_prompt and "AI 음악 앱" in s.sections[0].heading
    with pytest.raises(ValueError):
        st.plan_site("   ")


def test_section_request_only_for_image_prompt():
    s = spec()
    req = st.section_request(s, s.sections[0])
    assert req is not None and req.kind == "image" and req.aspect == "16:9"
    assert "dark" in req.prompt and "#7c5cff" in req.prompt and "No text" in req.prompt
    assert st.section_request(s, s.sections[1]) is None


def test_dry_run_lists_only_image_calls(tmp_path):
    gen = FakeGen(tmp_path / "gen")
    report = st.build_site(spec(), tmp_path / "out", gen, dry_run=True)
    assert report["state"] == "dry-run" and report["total"] == 1 and gen.requests == []
    assert report["calls"][0]["section"] == "hero"
    assert not (tmp_path / "out" / "assets").exists()


def test_build_generates_copies_and_writes_responsive_escaped_site(tmp_path):
    data = spec_dict()
    data["title"] = "<script>alert(1)</script>"
    data["sections"][0]["copy"] = "a & b"
    s = st.SiteSpec.from_dict(data)
    gen = FakeGen(tmp_path / "gen")
    out = tmp_path / "site"
    report = st.build_site(s, out, gen)
    assert report["state"] == "done" and report["generated"] == 1 and len(gen.requests) == 1
    copied = list((out / "assets").glob("hero*"))
    assert copied and (out / "assets" / "hero.done.json").is_file()
    html = (out / "index.html").read_text()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "<script>alert(1)</script>" not in html
    assert "a &amp; b" in html and "assets/hero.png" in html
    assert "prefers-reduced-motion" in html and "display:grid" in html
    assert json.loads((out / "build-report.json").read_text())["state"] == "done"
    progress = json.loads((out / "progress.json").read_text())
    assert progress["state"] == "done" and progress["sections"]["hero"]["status"] == "done"


def test_failure_stops_and_existing_assets_are_skipped_on_resume(tmp_path):
    data = spec_dict()
    data["sections"].insert(1, {"id": "visual", "kind": "image", "heading": "비주얼", "copy": "",
                                "image_prompt": "abstract product visual"})
    s = st.SiteSpec.from_dict(data)
    out = tmp_path / "site"
    gen = FakeGen(tmp_path / "g1", fail_at=1)
    with pytest.raises(st.SiteError):
        st.build_site(s, out, gen)
    progress = json.loads((out / "progress.json").read_text())
    assert progress["state"] == "failed" and progress["sections"]["hero"]["status"] == "done"

    gen2 = FakeGen(tmp_path / "g2")
    report = st.build_site(s, out, gen2)
    assert report["state"] == "done" and report["skipped"] == 1 and report["generated"] == 1
    assert len(gen2.requests) == 1


def test_service_generator_never_approves_and_raises_held():
    class Res:
        status = "needs_approval"
        files = []
        detail = "paid approval"

    class Svc:
        def submit(self, req, account=None):
            return Res()

    with pytest.raises(st.SiteHeld, match="paid approval"):
        st.service_generator(Svc())(GenRequest(kind="image", prompt="x"))


def test_build_copies_sidecar_and_report_records_prompt_file_route(tmp_path):
    s = st.SiteSpec.from_dict({
        "title": "앱", "theme": {"mode": "dark", "accent": "#7c5cff", "font": "system"},
        "sections": [{"id": "hero", "kind": "hero", "heading": "앱", "image_prompt": "hero visual"}],
    })

    def gen(req):
        src = tmp_path / "source.png"
        Image.new("RGB", (64, 64), (1, 2, 3)).save(src)
        src.with_name(src.name + ".json").write_text(json.dumps({"route": "flow:main", "model": "nano3"}), encoding="utf-8")
        return [src]

    out = tmp_path / "site"
    report = st.build_site(s, out, gen)
    detail = report["sections"]["hero"]
    assert detail["prompt"] == s.sections[0].image_prompt
    assert detail["file"] == "assets/hero.png"
    assert detail["route"] == "flow:main"
    assert (out / "assets" / "hero.png.json").is_file()
