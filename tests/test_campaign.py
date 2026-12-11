import json
from pathlib import Path

import pytest
from PIL import Image

from gemflow import campaign as cp
from gemflow.domain import GenRequest


def media_file(path: Path, kind: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "image":
        Image.new("RGB", (64, 64), (200, 80, 40)).save(path)
    else:
        path.write_bytes(kind.encode())
    return path


def spec_dict():
    return {
        "title": "신제품 런칭",
        "brand": {"name": "Lumen", "tone": "차분하고 프리미엄", "audience": "크리에이터", "colors": ["#112233", "#f5f0e8"]},
        "assets": [
            {"id": "feed-1", "type": "image", "channel": "instagram-feed", "aspect": "1:1",
             "prompt": "제품 영웅컷", "copy": "새로운 시작"},
            {"id": "reel-1", "type": "video", "channel": "instagram-reel", "aspect": "9:16", "duration": 8,
             "prompt": "제품이 빛나는 짧은 컷", "copy": "지금 공개"},
            {"id": "bgm-1", "type": "music", "channel": "background", "prompt": "미니멀 electronic pop", "clip": True},
        ],
    }


def spec():
    return cp.CampaignSpec.from_dict(spec_dict())


class FakeGen:
    def __init__(self, tmp: Path, fail_at=None):
        self.tmp = tmp
        self.fail_at = fail_at
        self.requests = []

    def __call__(self, req: GenRequest):
        n = len(self.requests)
        self.requests.append(req)
        if self.fail_at is not None and n == self.fail_at:
            raise cp.CampaignError("생성 실패")
        ext = {"image": ".png", "video": ".mp4", "music": ".mp3"}[req.kind]
        return [media_file(self.tmp / f"gen{n}{ext}", req.kind)]


def test_spec_validation_and_roundtrip():
    s = spec()
    assert s.title == "신제품 런칭" and s.brand.name == "Lumen" and len(s.assets) == 3
    assert cp.CampaignSpec.from_dict(s.to_dict()) == s
    for bad, msg in [
        ({**spec_dict(), "assets": []}, "asset"),
        ({**spec_dict(), "assets": [{**spec_dict()["assets"][0], "id": "../feed"}]}, "id"),
        ({**spec_dict(), "assets": [spec_dict()["assets"][0], spec_dict()["assets"][0]]}, "중복"),
        ({**spec_dict(), "assets": [{**spec_dict()["assets"][0], "type": "text"}]}, "type"),
        ({**spec_dict(), "assets": [{**spec_dict()["assets"][0], "request": {"surprise": True}}]}, "알 수 없는 request"),
    ]:
        with pytest.raises(ValueError, match=msg):
            cp.CampaignSpec.from_dict(bad)


def test_plan_campaign_builds_image_video_music_scaffold():
    s = cp.plan_campaign("AI 음악 앱 런칭")
    assert [a.type for a in s.assets] == ["image", "video", "music"]
    assert s.assets[0].aspect == "1:1" and s.assets[1].aspect == "9:16" and s.assets[2].clip is True
    assert "AI 음악 앱 런칭" in s.assets[0].prompt
    assert all(a.copy for a in s.assets[:2])


def test_asset_request_uses_brand_context_and_type_options():
    s = spec()
    image_req = cp.asset_request(s, s.assets[0])
    assert image_req.kind == "image" and image_req.aspect == "1:1"
    assert "Lumen" in image_req.prompt and "차분하고 프리미엄" in image_req.prompt and "#112233" in image_req.prompt
    video_req = cp.asset_request(s, s.assets[1])
    assert video_req.kind == "video" and video_req.duration == 8 and video_req.aspect == "9:16"
    music_req = cp.asset_request(s, s.assets[2])
    assert music_req.kind == "music" and music_req.clip is True


def test_dry_run_lists_calls_without_generating(tmp_path):
    gen = FakeGen(tmp_path / "generated")
    report = cp.build_campaign(spec(), tmp_path / "out", gen, dry_run=True)
    assert report["state"] == "dry-run" and report["total"] == 3 and gen.requests == []
    assert [c["type"] for c in report["calls"]] == ["image", "video", "music"]
    assert not (tmp_path / "out" / "assets").exists()


def test_build_copies_assets_writes_contact_sheet_and_reports(tmp_path):
    s = cp.CampaignSpec.from_dict({**spec_dict(), "title": "<b>런칭</b>"})
    gen = FakeGen(tmp_path / "generated")
    out = tmp_path / "campaign"
    report = cp.build_campaign(s, out, gen)
    assert report["state"] == "done" and report["generated"] == 3 and report["skipped"] == 0
    for asset in s.assets:
        files = list((out / "assets" / asset.id).iterdir())
        assert files and (out / "assets" / asset.id / ".done.json").is_file()
    html = (out / "index.html").read_text()
    assert "&lt;b&gt;런칭&lt;/b&gt;" in html and "<b>런칭</b>" not in html
    assert "assets/feed-1/gen0.png" in html and "<video" in html and "<audio" in html
    assert json.loads((out / "campaign-report.json").read_text())["state"] == "done"
    progress = json.loads((out / "progress.json").read_text())
    assert progress["state"] == "done" and progress["assets"]["feed-1"]["status"] == "done"
    assert [r.kind for r in gen.requests] == ["image", "video", "music"]


def test_failure_stops_later_assets_and_is_resumable(tmp_path):
    out = tmp_path / "campaign"
    gen = FakeGen(tmp_path / "g1", fail_at=1)
    with pytest.raises(cp.CampaignError):
        cp.build_campaign(spec(), out, gen)
    progress = json.loads((out / "progress.json").read_text())
    assert progress["state"] == "failed" and progress["assets"]["feed-1"]["status"] == "done"
    assert "bgm-1" not in progress["assets"]

    gen2 = FakeGen(tmp_path / "g2")
    report = cp.build_campaign(spec(), out, gen2)
    assert report["state"] == "done" and report["skipped"] == 1 and report["generated"] == 2
    assert len(gen2.requests) == 2
    assert [r.kind for r in gen2.requests] == ["video", "music"]


def test_service_generator_never_approves_and_raises_held():
    class Res:
        status = "needs_approval"
        files = []
        detail = "paid approval"
        exit_code = 20

    class Svc:
        def submit(self, req, via=None, account=None):
            return Res()

    gen = cp.service_generator(Svc())
    with pytest.raises(cp.CampaignHeld, match="paid approval"):
        gen(GenRequest(kind="image", prompt="x"))


def test_request_boolean_options_are_not_overwritten_by_asset_defaults():
    s = cp.CampaignSpec.from_dict({
        "title": "x",
        "assets": [
            {"id": "img", "type": "image", "channel": "feed", "prompt": "p", "request": {"transparent": True}},
            {"id": "bgm", "type": "music", "channel": "bg", "prompt": "p", "request": {"clip": True}},
        ],
    })
    assert cp.asset_request(s, s.assets[0]).transparent is True
    assert cp.asset_request(s, s.assets[1]).clip is True


def test_build_copies_sidecars_without_treating_them_as_media_and_report_records_route(tmp_path):
    def gen(req):
        ext = {"image": ".png", "video": ".mp4", "music": ".mp3"}[req.kind]
        src = media_file(tmp_path / f"source{ext}", req.kind)
        src.with_name(src.name + ".json").write_text(json.dumps({"route": "flow:main", "model": "nano3"}), encoding="utf-8")
        return [src]

    one = cp.CampaignSpec.from_dict({"title": "x", "assets": [
        {"id": "feed", "type": "image", "channel": "feed", "prompt": "p", "copy": "c"},
    ]})
    out = tmp_path / "campaign"
    report = cp.build_campaign(one, out, gen)
    detail = report["assets"]["feed"]
    assert detail["route"] == "flow:main"
    assert detail["files"] == ["assets/feed/source.png"]
    assert (out / "assets" / "feed" / "source.png.json").is_file()
    html = (out / "index.html").read_text()
    assert "source.png.json" not in html
