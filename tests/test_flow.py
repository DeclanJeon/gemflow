import json
from pathlib import Path

import pytest

from tests.support import S
from gemflow.config import Settings
from gemflow.domain import (AuthRequired, Blocked, GenRequest, QuotaExhausted, Success, Transient,
                            UiDrift, Unsupported)
from gemflow.providers.flow import CONTRACT, FlowProvider, classify

FX = Path(__file__).parent / "fixtures" / "gflow"


def fx(name, out_dir=None):
    text = (FX / name).read_text()
    if out_dir:
        text = text.replace("__OUT__", str(out_dir))
    return text


class Runner:
    def __init__(self, code, stdout):
        self.code, self.stdout, self.calls = code, stdout, []

    def __call__(self, argv, env, timeout):
        if argv[1:] == ["models", "--json"]:
            return 0, _catalog([]), ""
        self.calls.append((argv, env))
        return self.code, self.stdout, ""


@pytest.mark.parametrize("name,cls", [
    ("rate_limit.json", QuotaExhausted), ("waf.json", Blocked), ("auth.json", AuthRequired),
    ("drift.json", UiDrift), ("bad_parameter.json", UiDrift), ("locked.json", Unsupported),
])
def test_classify_errors(name, cls):
    data = json.loads(fx(name))
    assert isinstance(classify(data["error"]["exit_code"], fx(name)), cls)


def test_unknown_output_is_drift():
    out = classify(99, fx("unknown_type.json"))
    assert isinstance(out, UiDrift) and "해석 불가" in out.detail
    out2 = classify(1, "Traceback (most recent call last): boom")
    assert isinstance(out2, UiDrift) and "해석 불가" in out2.detail


def test_charged_maybe_never_transient():
    out = classify(42, fx("network_maybe.json"))
    assert isinstance(out, UiDrift) and "charged" in out.detail


def test_ok_image_success(tmp_path):
    (tmp_path / "m1.png").write_bytes(b"png")
    r = Runner(0, fx("ok_image.json", tmp_path))
    p = FlowProvider(S(), runner=r)
    out = p.generate(GenRequest(kind="image", prompt="cat", aspect="1:1"), "alice", tmp_path)
    assert isinstance(out, Success) and out.files == [tmp_path / "m1.png"]
    assert out.meta["warnings"] == [{"type": "aspect_mismatch"}]
    argv, env = r.calls[0]
    assert argv[1:4] == ["image", "t2i", "cat"]
    assert argv[argv.index("--profile") + 1] == "alice"
    assert "--json" in argv and argv[argv.index("--aspect") + 1] == "1:1"
    assert env["GFLOW_CLI_EXIT_CODES"] == "2" and env["GFLOW_CLI_UPDATE_CHECK"] == "0"


def test_i2i_and_pro(tmp_path):
    (tmp_path / "m1.png").write_bytes(b"png")
    r = Runner(0, fx("ok_image.json", tmp_path))
    FlowProvider(S(), runner=r).generate(
        GenRequest(kind="image", prompt="cat", refs=("a.png", "b.png"), pro=True), "bob", tmp_path)
    argv = r.calls[0][0]
    assert argv[1:4] == ["image", "i2i", "cat"]
    assert argv.count("--ref") == 2 and argv[argv.index("--model") + 1] == "nano-pro"


def test_video_t2v_and_i2v(tmp_path):
    (tmp_path / "v1.mp4").write_bytes(b"mp4")
    r = Runner(0, fx("ok_video.json", tmp_path))
    p = FlowProvider(S(flow_max_credits=50), runner=r)
    out = p.generate(GenRequest(kind="video", prompt="sea", duration=8, aspect="16:9"), "alice", tmp_path)
    assert isinstance(out, Success) and out.files == [tmp_path / "v1.mp4"]
    argv = r.calls[0][0]
    assert argv[1:4] == ["video", "t2v", "sea"]
    assert argv[argv.index("--max-credits") + 1] == "50" and argv[argv.index("--duration") + 1] == "8"
    p.generate(GenRequest(kind="video", prompt="sea", refs=("f.png",)), "alice", tmp_path)
    argv = r.calls[1][0]
    assert argv[1:3] == ["video", "i2v"] and argv[argv.index("--initial-frame") + 1] == "f.png"


def test_failed_video_charged_maybe_is_drift(tmp_path):
    out = FlowProvider(S(), runner=Runner(1, fx("fail_video.json"))).generate(
        GenRequest(kind="video", prompt="x"), "alice", tmp_path)
    assert isinstance(out, UiDrift)


def test_unsupported_shapes():
    p = FlowProvider(S(), runner=Runner(0, "{}"))
    assert p.unsupported_reason(GenRequest(kind="music", prompt="x"))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", refs=("a", "b")))
    assert p.unsupported_reason(GenRequest(kind="video", prompt="x", aspect="1:1"))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x", count=5))
    assert p.unsupported_reason(GenRequest(kind="image", prompt="x")) is None


def test_ok_but_missing_file_is_drift(tmp_path):
    out = FlowProvider(S(), runner=Runner(0, fx("ok_image.json", tmp_path / "nope"))).generate(
        GenRequest(kind="image", prompt="x"), "alice", tmp_path)
    assert isinstance(out, UiDrift)


def test_contract_names():
    assert "--profile" in CONTRACT[("image", "t2i")] and "--max-credits" in CONTRACT[("video", "t2v")]


def test_real_gflow_success_documents_parse(tmp_path):
    """Fixtures were produced by gflow 0.111.0's own json_output builders (no generation, no spend)."""
    (tmp_path / "m1.png").write_bytes(b"png")
    (tmp_path / "v1.mp4").write_bytes(b"mp4")
    img = FlowProvider(S(), runner=Runner(0, fx("real_image_ok.json", tmp_path))).generate(
        GenRequest(kind="image", prompt="x"), "alice", tmp_path)
    assert isinstance(img, Success) and img.files == [tmp_path / "m1.png"] and img.meta["gflow_route"] == "ui" and img.meta["project_id"] == "proj"
    vid = FlowProvider(S(), runner=Runner(0, fx("real_video_ok.json", tmp_path))).generate(
        GenRequest(kind="video", prompt="x"), "alice", tmp_path)
    assert isinstance(vid, Success) and vid.files == [tmp_path / "v1.mp4"] and vid.meta["quoted_credits"] == 10


def test_video_model_is_pinned_not_the_accounts_ui_selection():
    p = FlowProvider(S(), runner=Runner(0, "{}"))
    for req in (GenRequest(kind="video", prompt="x"), GenRequest(kind="video", prompt="x", refs=("f.png",))):
        argv = p.argv(req, "alice", Path("/o"))
        assert argv[argv.index("--model") + 1] == "omni-1.2-flash"
    custom = FlowProvider(S(flow_video_model="veo-lite"), runner=Runner(0, "{}"))
    argv = custom.argv(GenRequest(kind="video", prompt="x"), "alice", Path("/o"))
    assert argv[argv.index("--model") + 1] == "veo-lite"


def test_contract_requires_video_model_option():
    assert "--model" in CONTRACT[("video", "t2v")] and "--model" in CONTRACT[("video", "i2v")]


def test_model_override_reaches_gflow_argv(tmp_path):
    (tmp_path / "m.png").write_bytes(b"png")
    r = Runner(0, fx("ok_image.json", tmp_path))
    p = FlowProvider(S(), runner=r)
    p.generate(GenRequest(kind="image", prompt="cat", model="nano-pro"), "alice", tmp_path)
    argv, _ = r.calls[0]
    assert argv[argv.index("--model") + 1] == "nano-pro"


def _catalog(image_models):
    return json.dumps({"image": {"models": image_models}, "video": {"models": []}})


class CatalogRunner:
    def __init__(self, catalog, stdout):
        self.catalog, self.stdout, self.calls = catalog, stdout, []

    def __call__(self, argv, env, timeout):
        self.calls.append((argv, env))
        if argv[1:] == ["models", "--json"]:
            return 0, self.catalog, ""
        return 0, self.stdout, ""


def test_latest_image_model_uses_nano_banana_3_when_gflow_supports_it(tmp_path):
    (tmp_path / "m.png").write_bytes(b"png")
    catalog = _catalog([
        {"name": "NARWHAL", "label": "Nano Banana 2.1", "aliases": ["nano2"]},
        {"name": "NB3", "label": "Nano Banana 3", "aliases": ["nano3"]},
    ])
    r = CatalogRunner(catalog, fx("ok_image.json", tmp_path))
    p = FlowProvider(S(flow_image_model="latest"), runner=r)
    p.generate(GenRequest(kind="image", prompt="cat"), "alice", tmp_path)
    assert r.calls[0][0][1:] == ["models", "--json"]
    argv, _ = r.calls[1]
    assert argv[argv.index("--model") + 1] == "nano3"


def test_latest_image_model_falls_back_to_nano_banana_2_1_until_gflow_supports_3(tmp_path):
    (tmp_path / "m.png").write_bytes(b"png")
    catalog = _catalog([
        {"name": "NARWHAL", "label": "Nano Banana 2.1", "aliases": ["nano2"]},
        {"name": "GEM_PIX_2", "label": "Nano Banana Pro", "aliases": ["nano-pro"]},
        {"name": "HARBOR_SEAL", "label": "Nano Banana 2 Lite", "aliases": ["nano2-lite"]},
    ])
    r = CatalogRunner(catalog, fx("ok_image.json", tmp_path))
    p = FlowProvider(S(flow_image_model="latest"), runner=r)
    p.generate(GenRequest(kind="image", prompt="cat"), "alice", tmp_path)
    argv, _ = r.calls[1]
    assert argv[argv.index("--model") + 1] == "nano2"


def test_pinned_flow_image_model_does_not_query_the_catalog(tmp_path):
    (tmp_path / "m.png").write_bytes(b"png")
    r = CatalogRunner(_catalog([]), fx("ok_image.json", tmp_path))
    p = FlowProvider(S(flow_image_model="nano-pro"), runner=r)
    p.generate(GenRequest(kind="image", prompt="cat"), "alice", tmp_path)
    assert len(r.calls) == 1
    argv, _ = r.calls[0]
    assert argv[argv.index("--model") + 1] == "nano-pro"


def test_request_model_survives_store_roundtrip():
    req = GenRequest(kind="video", prompt="p", model="veo-lite")
    assert GenRequest.from_json(req.to_json()).model == "veo-lite"
    assert GenRequest.from_json('{"kind": "video", "prompt": "p"}').model is None


def test_video_r2v_argv_and_model_caps(tmp_path):
    (tmp_path / "v1.mp4").write_bytes(b"mp4")
    r = Runner(0, fx("ok_video.json", tmp_path))
    p = FlowProvider(S(), runner=r)
    req = GenRequest(
        kind="video", prompt="4-shot comic", refs=("c1.png", "c2.png", "c3.png", "c4.png"),
        aspect="9:16", duration=15, model="omni-1.2-flash", ref_mode="r2v",
    )
    out = p.generate(req, "alice", tmp_path)
    assert isinstance(out, Success)
    argv = r.calls[0][0]
    assert argv[1:4] == ["video", "r2v", "4-shot comic"]
    assert argv.count("--ref") == 4
    assert argv[argv.index("--duration") + 1] == "15"

    # veo-lite cap is 3 refs
    veo_req = GenRequest(kind="video", prompt="x", refs=("a", "b", "c", "d"), model="veo-lite", ref_mode="r2v")
    assert isinstance(p.generate(veo_req, "alice", tmp_path), Unsupported)

    # veo-quality rejects r2v
    qual_req = GenRequest(kind="video", prompt="x", refs=("a",), model="veo-quality", ref_mode="r2v")
    assert isinstance(p.generate(qual_req, "alice", tmp_path), Unsupported)


def test_cli_video_rejects_initial_frame_with_ref(tmp_path):
    from click.testing import CliRunner
    from gemflow.cli import main

    f = tmp_path / "a.png"
    f.write_bytes(b"png")
    res = CliRunner().invoke(main, ["video", "hello", "--initial-frame", str(f), "--ref", str(f)])
    assert res.exit_code != 0
    assert "동시에 사용할 수 없음" in res.output
