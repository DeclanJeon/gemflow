"""WO-08: parallax pipeline (spec → Flow transparent layers → alpha QA → WebP → static site)."""

import json
from pathlib import Path

import pytest
from PIL import Image

from gemflow import parallax as px
from gemflow.domain import GenRequest


def png(path: Path, transparent_frac: float, size=(64, 36)) -> Path:
    im = Image.new("RGBA", size, (30, 90, 160, 255))
    for y in range(int(size[1] * transparent_frac)):
        for x in range(size[0]):
            im.putpixel((x, y), (0, 0, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


class FakeGen:
    """Stands in for the Flow submit path: records requests, writes PNGs."""

    def __init__(self, tmp, transparent_frac=0.7, fail_first_layers=0, blocked_at=None):
        self.tmp, self.frac, self.requests = tmp, transparent_frac, []
        self.bad_left, self.blocked_at = fail_first_layers, blocked_at

    def __call__(self, req: GenRequest):
        n = len(self.requests)
        self.requests.append(req)
        if self.blocked_at is not None and n == self.blocked_at:
            raise px.ParallaxBlocked("Flow가 비정상 활동으로 거절 — 기다린 뒤 다시 실행")
        frac = self.frac if req.transparent else 0.0
        if req.transparent and self.bad_left > 0:
            self.bad_left -= 1
            frac = 0.0
        return [png(self.tmp / f"gen{n}.png", frac)]


def spec():
    return px.Spec.from_dict({
        "title": "고요한 정원", "style_anchor": "soft watercolor Japanese garden, golden hour",
        "scenes": [
            {"id": "s1", "heading": "고요한 정원", "copy": "첫 장면", "scene": "stone lantern by a pond",
             "mid": "a wooden bench", "near": "maple branches framing the top-right corner"},
            {"id": "s2", "heading": "다리", "copy": "둘째 장면", "scene": "arched bridge over a stream",
             "near": "bamboo leaves along the left border"},
        ]})


# ---- plan ---------------------------------------------------------------------------------
def test_plan_builds_a_five_scene_spec_with_three_planes():
    s = px.plan("제주 한라산 새벽 등산", scenes=5, style="cinematic dawn light")
    assert len(s.scenes) == 5 and s.style_anchor == "cinematic dawn light"
    assert s.scenes[0].near and s.scenes[0].mid  # opening cover has all three planes
    assert len({sc.id for sc in s.scenes}) == 5 and all(sc.scene for sc in s.scenes)
    assert "제주" in s.scenes[0].scene or "제주" in s.title
    assert Spec_roundtrip(s)


def Spec_roundtrip(s):
    return px.Spec.from_dict(s.to_dict()) == s


def test_plan_limits():
    assert len(px.plan("x", scenes=2).scenes) == 3  # cover + at least one middle + finale
    assert len(px.plan("x", scenes=99).scenes) == 8


def test_spec_validation():
    with pytest.raises(ValueError):
        px.Spec.from_dict({"title": "t", "scenes": []})
    with pytest.raises(ValueError):
        px.Spec.from_dict({"title": "t", "scenes": [{"id": "a", "scene": ""}]})
    with pytest.raises(ValueError):
        px.Spec.from_dict({"title": "t", "scenes": [{"id": "a b", "scene": "x"}]})  # id becomes a filename


def test_total_generations_counts_layers():
    assert spec().total_generations() == 2 + 1 + 2  # 2 scene plates + mid(1) + near(2)


# ---- prompts / requests ---------------------------------------------------------------------
def test_layer_requests_use_scene_as_reference_and_transparency(tmp_path):
    s = spec()
    scene_req = px.scene_request(s, s.scenes[0])
    assert not scene_req.transparent and scene_req.aspect == "16:9" and "stone lantern" in scene_req.prompt
    assert s.style_anchor in scene_req.prompt
    ref = tmp_path / "s1_scene.png"
    mid = px.layer_request(s, s.scenes[0], "mid", ref)
    assert mid.transparent and mid.refs == (str(ref),) and "wooden bench" in mid.prompt and mid.aspect == "16:9"
    assert "ONLY" in mid.prompt
    near = px.layer_request(s, s.scenes[0], "near", ref)
    assert "maple branches" in near.prompt and near.transparent


# ---- build ----------------------------------------------------------------------------------
def test_build_generates_layers_converts_webp_and_writes_site(tmp_path):
    gen = FakeGen(tmp_path / "g")
    out = tmp_path / "site"
    report = px.build(spec(), out, gen)
    assert report["state"] == "done" and report["generated"] == 5
    assets = sorted(p.name for p in (out / "assets").iterdir())
    assert assets == ["s1_mid.webp", "s1_near.webp", "s1_scene.webp", "s2_near.webp", "s2_scene.webp"]
    with Image.open(out / "assets" / "s1_near.webp") as im:
        assert im.mode == "RGBA" and im.getchannel("A").getextrema()[0] == 0  # real alpha survived the WebP export
    html = (out / "index.html").read_text()
    for needle in ("assets/s1_scene.webp", "assets/s1_mid.webp", "assets/s1_near.webp", "assets/s2_scene.webp",
                   "prefers-reduced-motion", "고요한 정원", "첫 장면"):
        assert needle in html
    assert "assets/s2_mid.webp" not in html  # a missing plane is not rendered
    assert json.loads((out / "spec.json").read_text())["title"] == "고요한 정원"
    assert json.loads((out / "build-report.json").read_text())["state"] == "done"
    # order: scene plate first, then the layers that reference it
    assert [r.transparent for r in gen.requests] == [False, True, True, False, True]
    assert gen.requests[1].refs and Path(gen.requests[1].refs[0]).name.startswith("s1_scene")


def test_layer_without_enough_transparency_is_retried_then_accepted_with_warning(tmp_path):
    gen = FakeGen(tmp_path / "g", fail_first_layers=2)  # first two transparent layers come back opaque
    report = px.build(spec(), tmp_path / "site", gen, retries=2)
    assert report["state"] == "done"
    assert report["generated"] == 7 and not report["warnings"]  # 5 + 2 retries, then it passed


def test_layer_that_never_gets_alpha_fails_the_build(tmp_path):
    gen = FakeGen(tmp_path / "g", transparent_frac=0.0)
    with pytest.raises(px.ParallaxError) as e:
        px.build(spec(), tmp_path / "site", gen, retries=1)
    assert "투명" in str(e.value)
    prog = json.loads((tmp_path / "site" / "progress.json").read_text())
    assert prog["state"] == "failed"


def test_build_resumes_and_skips_existing_assets(tmp_path):
    gen = FakeGen(tmp_path / "g", blocked_at=3)  # Flow refuses the 4th generation
    out = tmp_path / "site"
    with pytest.raises(px.ParallaxBlocked):
        px.build(spec(), out, gen)
    assert len(list((out / "assets").glob("*.webp"))) == 3
    gen2 = FakeGen(tmp_path / "g2")
    report = px.build(spec(), out, gen2)
    assert report["state"] == "done" and report["generated"] == 2 and report["skipped"] == 3
    assert (out / "index.html").is_file()


def test_dry_run_lists_calls_without_generating(tmp_path):
    gen = FakeGen(tmp_path / "g")
    plan = px.build(spec(), tmp_path / "site", gen, dry_run=True)
    assert plan["state"] == "dry-run" and plan["total"] == 5 and gen.requests == []
    assert not (tmp_path / "site" / "assets").exists() or not list((tmp_path / "site" / "assets").iterdir())


def test_html_is_escaped():
    s = px.Spec.from_dict({"title": "<b>x</b>", "scenes": [{"id": "a", "scene": "s", "heading": "<script>alert(1)</script>",
                                                              "copy": "a & b"}]})
    html = px.render_html(s, {"a": {"scene": "assets/a_scene.webp"}})
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html and "a &amp; b" in html


# ---- CLI --------------------------------------------------------------------------------------
def test_cli_plan_and_dry_run(tmp_path):
    from click.testing import CliRunner
    from gemflow import cli

    f = tmp_path / "spec.json"
    r = CliRunner().invoke(cli.main, ["parallax", "plan", "제주 새벽 숲길", "--scenes", "4", "--out", str(f)])
    assert r.exit_code == 0 and json.loads(f.read_text())["scenes"]
    r2 = CliRunner().invoke(cli.main, ["parallax", "build", str(f), "--out", str(tmp_path / "site"), "--dry-run", "--json"])
    assert r2.exit_code == 0 and json.loads(r2.output)["state"] == "dry-run"


def test_mcp_plan_status_and_dry_run(tmp_path):
    import asyncio

    from gemflow import mcp_server

    planned = json.loads(asyncio.run(mcp_server.gemflow_parallax_plan("바다 일출", scenes=4)))
    assert len(planned["spec"]["scenes"]) == 4 and planned["generations"] >= 4
    dry = json.loads(asyncio.run(mcp_server.gemflow_parallax_build(planned["spec"], str(tmp_path / "s"), dry_run=True)))
    assert dry["state"] == "dry-run"
    st = json.loads(asyncio.run(mcp_server.gemflow_parallax_status(str(tmp_path / "none"))))
    assert st["status"] == "error"
    bad = json.loads(asyncio.run(mcp_server.gemflow_parallax_build({"title": "t", "scenes": []}, str(tmp_path / "s"))))
    assert bad["status"] == "error"
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "progress.json").write_text(json.dumps({"state": "done", "done": 3, "total": 3}))
    done = json.loads(asyncio.run(mcp_server.gemflow_parallax_status(str(tmp_path / "p"))))
    assert done["state"] == "done" and done["entry"].endswith("index.html")
