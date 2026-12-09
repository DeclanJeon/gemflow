"""Flow 'Image Extract' (Nano Banana 3 layer decomposition) through the Flow applet SDK."""

import json
from pathlib import Path

import pytest
from PIL import Image

from gemflow import extract as ex
from tests.support import S

UUID = "85f74110-da37-4e48-8f64-45fa4918515d"


def png(path: Path, color, transparent_top=0.0, size=(64, 36)) -> Path:
    im = Image.new("RGBA", size, color)
    for y in range(int(size[1] * transparent_top)):
        for x in range(size[0]):
            im.putpixel((x, y), (0, 0, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


class FakeApplet:
    """Stands in for the Flow applet session: upload → decompose → URLs."""

    def __init__(self, tmp: Path, n_layers=3, fail=None):
        self.tmp, self.n, self.fail = tmp, n_layers, fail
        self.uploads, self.decomposed = [], []

    def upload(self, b64: str, mime: str, name: str) -> str:
        self.uploads.append((len(b64), mime, name))
        return "src-media"

    def decompose(self, media_id: str, prompt: str | None) -> dict:
        if self.fail:
            raise ex.ExtractError(self.fail)
        self.decomposed.append((media_id, prompt))
        return {"layers": [f"layer-{i}" for i in range(self.n)], "workflowId": "wf", "collectionId": "col"}

    def url(self, media_id: str) -> str:
        return f"https://flow-content.google/image/{media_id}"


def fake_fetch(tmp: Path):
    def fetch(url: str, dest: Path) -> Path:
        i = int(url.rsplit("-", 1)[1])
        if i == 0:
            return png(dest, (40, 80, 120, 255))  # opaque background plate
        return png(dest, (200, 50 * i, 30, 255), transparent_top=0.6)

    return fetch


def test_extract_saves_layers_preview_and_sidecar(tmp_path):
    src = png(tmp_path / "in.png", (10, 20, 30, 255))
    applet = FakeApplet(tmp_path)
    res = ex.extract(applet, src, tmp_path / "out", fetch=fake_fetch(tmp_path))
    names = [Path(f).name for f in res["files"]]
    assert names == ["00_background.png", "01_layer.png", "02_layer.png"]
    assert Path(res["preview"]).is_file() and Path(res["sidecar"]).is_file()
    side = json.loads(Path(res["sidecar"]).read_text())
    assert side["source_media_id"] == "src-media" and side["workflow_id"] == "wf" and len(side["layers"]) == 3
    assert side["layers"][0]["alpha"]["has_alpha"] is True and side["layers"][1]["alpha"]["transparent_pct"] > 50
    assert applet.uploads[0][1] == "image/png" and applet.decomposed == [("src-media", None)]


def test_layer_count_and_custom_prompt():
    assert ex.decompose_prompt(None, None) is None  # Flow's own default decomposition
    p = ex.decompose_prompt(None, 4)
    assert "4" in p and "background" in p.lower() and "transparent" in p.lower()
    assert ex.decompose_prompt("하늘, 산, 집, 사람으로 나눠줘", 4).startswith("하늘, 산, 집, 사람으로 나눠줘")
    with pytest.raises(ValueError):
        ex.decompose_prompt(None, 1)


def test_flow_media_uuid_skips_upload(tmp_path):
    applet = FakeApplet(tmp_path)
    res = ex.extract(applet, UUID, tmp_path / "out", fetch=fake_fetch(tmp_path))
    assert applet.uploads == [] and applet.decomposed[0][0] == UUID and len(res["files"]) == 3


def test_missing_input_and_bad_type(tmp_path):
    with pytest.raises(ex.ExtractError):
        ex.extract(FakeApplet(tmp_path), tmp_path / "nope.png", tmp_path / "out", fetch=fake_fetch(tmp_path))
    (tmp_path / "x.txt").write_text("hi")
    with pytest.raises(ex.ExtractError):
        ex.extract(FakeApplet(tmp_path), tmp_path / "x.txt", tmp_path / "out", fetch=fake_fetch(tmp_path))


def test_decompose_failure_is_reported(tmp_path):
    src = png(tmp_path / "in.png", (10, 20, 30, 255))
    with pytest.raises(ex.ExtractError) as e:
        ex.extract(FakeApplet(tmp_path, fail="Layer decomposition is not enabled"), src, tmp_path / "out",
                   fetch=fake_fetch(tmp_path))
    assert "enabled" in str(e.value)


def test_no_layers_is_an_error(tmp_path):
    src = png(tmp_path / "in.png", (10, 20, 30, 255))
    with pytest.raises(ex.ExtractError):
        ex.extract(FakeApplet(tmp_path, n_layers=0), src, tmp_path / "out", fetch=fake_fetch(tmp_path))


def test_tool_url_and_settings():
    s = S()
    assert s.flow_image_extract_tool == "619edd60-ed09-4302-a567-2acbd7a59006"
    assert ex.tool_url("p1", s.flow_image_extract_tool) == (
        "https://flow.google.com/project/p1/tool/619edd60-ed09-4302-a567-2acbd7a59006?fromViewSource=tools")


def test_service_extract_uses_gate_pace_and_session(tmp_path, monkeypatch):
    from gemflow import service as svc_mod

    paced, opened = [], []
    src = png(tmp_path / "in.png", (10, 20, 30, 255))

    class FakeSession:
        def __init__(self, settings, account):
            opened.append(account)

        def __enter__(self):
            return FakeApplet(tmp_path)

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(ex, "AppletSession", FakeSession)
    monkeypatch.setattr(ex, "_fetch", fake_fetch(tmp_path))
    from tests.test_service import make

    svc, _ = make(tmp_path)
    svc.settings.output_dir = tmp_path / "out"
    res = svc.extract(str(src), layers=3, pacer=lambda a, lo, hi: paced.append(a))
    assert res["status"] == "succeeded" and len(res["files"]) == 3 and opened == ["alice"] and paced == ["alice"]
    bad = svc.extract(str(tmp_path / "missing.png"), pacer=lambda *a: None)
    assert bad["status"] == "failed" and "찾을 수 없" in bad["detail"]


def test_cli_extract(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from gemflow import cli

    calls = []

    class Svc:
        def extract(self, image, prompt=None, layers=None, account=None, out_dir=None):
            calls.append((image, prompt, layers, account))
            return {"status": "succeeded", "files": ["/o/00_background.png"], "preview": "/o/preview.png"}

    monkeypatch.setattr(cli, "_service", lambda: Svc())
    r = CliRunner().invoke(cli.main, ["extract", UUID, "--layers", "4", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["status"] == "succeeded" and calls[0][2] == 4


def test_session_uses_the_gflow_profile_path():
    p = ex.gflow_profile_dir("alice")
    assert p.name == "profile_alice" and "gflow-cli" in str(p)


def test_session_refuses_missing_gflow_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "gflow_profile_dir", lambda name: tmp_path / f"profile_{name}")
    with pytest.raises(ex.ExtractError) as e:
        ex.AppletSession(S(), "ghost").__enter__()
    assert "gflow 프로필 없음" in str(e.value)
