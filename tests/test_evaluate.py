import json
from pathlib import Path

import pytest
from PIL import Image

from gemflow import evaluate as ev


def png(path: Path, size=(64, 64), alpha=False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not alpha:
        Image.new("RGB", size, (20, 120, 200)).save(path)
        return path
    im = Image.new("RGBA", size, (20, 120, 200, 255))
    for y in range(size[1] // 2):
        for x in range(size[0]):
            im.putpixel((x, y), (0, 0, 0, 0))
    im.save(path)
    return path


def suite_dict():
    return {
        "name": "image-routing-regression",
        "cases": [
            {"id": "transparent-logo", "kind": "image", "prompt": "투명 배경 로고",
             "request": {"aspect": "1:1", "transparent": True},
             "expect": {"extensions": [".png"], "alpha_required": True, "min_transparent_pct": 1}},
            {"id": "wide-video", "kind": "video", "prompt": "네온 도시",
             "request": {"aspect": "16:9", "duration": 8},
             "expect": {"extensions": [".mp4"], "min_duration": 7}},
        ],
        "variants": [
            {"name": "before", "request": {"model": "nano2"}},
            {"name": "after", "request": {"model": "nano3"}},
        ],
    }


def test_suite_validation_and_roundtrip():
    s = ev.EvalSuite.from_dict(suite_dict())
    assert s.name == "image-routing-regression" and len(s.cases) == 2 and len(s.variants) == 2
    assert ev.EvalSuite.from_dict(s.to_dict()) == s
    with pytest.raises(ValueError, match="id"):
        ev.EvalSuite.from_dict({"name": "x", "cases": [{"id": "../bad", "kind": "image", "prompt": "p"}],
                                "variants": [{"name": "v"}]})
    with pytest.raises(ValueError, match="kind"):
        ev.EvalSuite.from_dict({"name": "x", "cases": [{"id": "a", "kind": "text", "prompt": "p"}],
                                "variants": [{"name": "v"}]})
    with pytest.raises(ValueError, match="알 수 없는 request"):
        ev.EvalSuite.from_dict({"name": "x", "cases": [{"id": "a", "kind": "image", "prompt": "p",
                                                         "request": {"surprise": True}}],
                                "variants": [{"name": "v"}]})


def test_load_suite_reads_json(tmp_path):
    f = tmp_path / "suite.json"
    f.write_text(json.dumps(suite_dict(), ensure_ascii=False))
    assert ev.load_suite(f).cases[0].id == "transparent-logo"
    with pytest.raises(ValueError):
        ev.load_suite(tmp_path / "missing.json")


def test_plan_matrix_combines_cases_and_variants_and_merges_request():
    rows = ev.plan_matrix(ev.EvalSuite.from_dict(suite_dict()))
    assert len(rows) == 4
    first = rows[0]
    assert first["case_id"] == "transparent-logo" and first["variant"] == "before"
    assert first["request"]["aspect"] == "1:1" and first["request"]["transparent"] is True
    assert first["request"]["model"] == "nano2"
    assert rows[1]["request"]["model"] == "nano3"


def test_image_alpha_artifact_passes(tmp_path):
    f = png(tmp_path / "logo.png", alpha=True)
    result = ev.evaluate_artifact("image", [f], {"extensions": [".png"], "alpha_required": True,
                                                  "min_transparent_pct": 1, "width": 64, "height": 64})
    assert result["status"] == "pass"
    assert all(c["status"] in {"pass", "skipped"} for c in result["checks"])
    evidence = json.dumps(result["evidence"])
    assert "width" in evidence and "alpha" in evidence


def test_wrong_extension_and_missing_file_fail(tmp_path):
    f = png(tmp_path / "logo.png")
    result = ev.evaluate_artifact("image", [f], {"extensions": [".webp"]})
    assert result["status"] == "fail"
    assert any(c["name"] == "extensions" and c["status"] == "fail" for c in result["checks"])
    empty = ev.evaluate_artifact("image", [], {"extensions": [".png"]})
    assert empty["status"] == "fail" and empty["checks"][0]["name"] == "files"


def test_audio_duration_is_skipped_without_ffprobe(tmp_path, monkeypatch):
    f = tmp_path / "song.mp3"
    f.write_bytes(b"mp3")
    monkeypatch.setattr(ev.shutil, "which", lambda name: None)
    result = ev.evaluate_artifact("music", [f], {"extensions": [".mp3"], "min_duration": 10})
    assert result["status"] == "skipped"
    assert any(c["name"] == "ffprobe" and c["status"] == "skipped" for c in result["checks"])


def test_artifacts_mode_evaluates_existing_layout_without_submitter(tmp_path):
    artifacts = tmp_path / "artifacts"
    png(artifacts / "transparent-logo" / "before" / "logo.png", alpha=True)
    calls = []
    out = tmp_path / "eval"
    report = ev.run_suite(ev.EvalSuite.from_dict({
        "name": "one", "cases": [suite_dict()["cases"][0]], "variants": [{"name": "before", "request": {}}],
    }), out, submitter=lambda *a: calls.append(a), artifacts=artifacts)
    assert report["state"] == "done" and report["summary"]["pass"] == 1 and calls == []
    data = json.loads((out / "results.json").read_text())
    assert data["rows"][0]["status"] == "pass"
    assert "transparent-logo" in (out / "report.md").read_text()


def test_dry_run_does_not_call_submitter_and_writes_reports(tmp_path):
    calls = []
    report = ev.run_suite(ev.EvalSuite.from_dict(suite_dict()), tmp_path / "eval",
                          submitter=lambda *a: calls.append(a), execute=False)
    assert report["state"] == "dry-run" and len(report["rows"]) == 4 and calls == []
    assert (tmp_path / "eval" / "results.json").is_file()
    assert (tmp_path / "eval" / "report.md").is_file()


def test_execute_needs_approval_is_held_not_quality_failure(tmp_path):
    def submitter(req, case, variant):
        return {"status": "needs_approval", "detail": "paid api approval required", "files": []}

    one = ev.EvalSuite.from_dict({"name": "one", "cases": [suite_dict()["cases"][0]],
                                  "variants": [{"name": "v", "request": {}}]})
    report = ev.run_suite(one, tmp_path / "eval", submitter=submitter, execute=True)
    assert report["rows"][0]["status"] == "held"
    assert "approval" in report["rows"][0]["detail"]
    assert report["summary"]["held"] == 1 and report["summary"]["fail"] == 0


def test_execute_success_copies_files_and_evaluates(tmp_path):
    src = png(tmp_path / "source.png", alpha=True)

    def submitter(req, case, variant):
        assert req.kind == "image" and req.model == "nano2"
        return {"status": "succeeded", "files": [str(src)], "route": "flow:main",
                "sidecar": {"provider": "flow", "billing": "subscription", "model": "nano2", "route": "flow:main"}}

    case = dict(suite_dict()["cases"][0])
    case["expect"]["sidecar_keys"] = ["provider", "billing", "model", "route"]
    one = ev.EvalSuite.from_dict({"name": "one", "cases": [case], "variants": [{"name": "before", "request": {"model": "nano2"}}]})
    report = ev.run_suite(one, tmp_path / "eval", submitter=submitter, execute=True)
    row = report["rows"][0]
    assert row["status"] == "pass" and row["route"] == "flow:main"
    copied = Path(row["files"][0])
    assert copied.is_file() and copied.parent.parent.parent == tmp_path / "eval" / "cases"


def test_llm_judge_interface_is_present_but_not_configured(tmp_path):
    judge = ev.NotConfiguredJudge()
    result = judge.evaluate(kind="image", files=[png(tmp_path / "x.png")], prompt="cat", expect={})
    assert result["status"] == "not_configured"
    assert isinstance(judge, ev.Judge)


def test_execute_copies_and_reads_real_sidecar_next_to_generated_file(tmp_path):
    src = png(tmp_path / "source.png", alpha=True)
    src.with_name(src.name + ".json").write_text(json.dumps({
        "provider": "flow", "billing": "subscription", "model": "nano3", "route": "flow:main",
    }), encoding="utf-8")

    def submitter(req, case, variant):
        return {"status": "succeeded", "files": [str(src)], "route": "flow:main"}

    case = dict(suite_dict()["cases"][0])
    case["expect"]["sidecar_keys"] = ["provider", "billing", "model", "route"]
    one = ev.EvalSuite.from_dict({"name": "one", "cases": [case], "variants": [{"name": "v", "request": {}}]})
    report = ev.run_suite(one, tmp_path / "eval", submitter=submitter, execute=True)
    row = report["rows"][0]
    assert row["status"] == "pass"
    copied = Path(row["files"][0])
    assert copied.with_name(copied.name + ".json").is_file()


def test_artifacts_mode_reads_sidecar_next_to_artifact(tmp_path):
    artifacts = tmp_path / "artifacts"
    f = png(artifacts / "transparent-logo" / "before" / "logo.png", alpha=True)
    f.with_name(f.name + ".json").write_text(json.dumps({"provider": "flow", "billing": "subscription"}), encoding="utf-8")
    case = dict(suite_dict()["cases"][0])
    case["expect"]["sidecar_keys"] = ["provider", "billing"]
    one = ev.EvalSuite.from_dict({"name": "one", "cases": [case], "variants": [{"name": "before", "request": {}}]})
    report = ev.run_suite(one, tmp_path / "eval", artifacts=artifacts)
    assert report["rows"][0]["status"] == "pass"


def test_video_fps_expectation_is_evaluated(tmp_path, monkeypatch):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"mp4")
    monkeypatch.setattr(ev, "_ffprobe", lambda path: {"format": {"duration": "8.0"},
        "streams": [{"codec_type": "video", "width": 1280, "height": 720, "avg_frame_rate": "30/1"}]})
    result = ev.evaluate_artifact("video", [f], {"min_fps": 30})
    assert result["status"] == "pass"
    assert any(c["name"] == "min_fps" and c["status"] == "pass" for c in result["checks"])


def test_audio_sample_rate_is_included_in_evidence(tmp_path, monkeypatch):
    f = tmp_path / "song.mp3"
    f.write_bytes(b"mp3")
    monkeypatch.setattr(ev, "_ffprobe", lambda path: {"format": {"duration": "30.0"},
        "streams": [{"codec_type": "audio", "sample_rate": "44100"}]})
    result = ev.evaluate_artifact("music", [f], {"min_duration": 10})
    assert result["evidence"]["sample_rate"] == 44100


def test_suite_rejects_bad_request_types_with_validation_error():
    base = {"name": "x", "variants": [{"name": "v"}]}
    for request, msg in [
        ({"refs": "one.png"}, "refs"),
        ({"characters": "hero"}, "characters"),
        ({"count": "2"}, "count"),
        ({"transparent": "yes"}, "transparent"),
    ]:
        with pytest.raises(ValueError, match=msg):
            ev.EvalSuite.from_dict({**base, "cases": [{"id": "a", "kind": "image", "prompt": "p", "request": request}]})


def test_suite_rejects_unknown_expect_keys_instead_of_ignoring_typos():
    with pytest.raises(ValueError, match="알 수 없는 expect"):
        ev.EvalSuite.from_dict({"name": "x", "variants": [{"name": "v"}],
            "cases": [{"id": "a", "kind": "image", "prompt": "p", "expect": {"min_transparent_percent": 1}}]})


def test_audio_sample_rate_expectations_are_evaluated(tmp_path, monkeypatch):
    f = tmp_path / "song.mp3"
    f.write_bytes(b"mp3")
    monkeypatch.setattr(ev, "_ffprobe", lambda path: {"format": {"duration": "30.0"},
        "streams": [{"codec_type": "audio", "sample_rate": "44100"}]})
    result = ev.evaluate_artifact("music", [f], {"sample_rate": 44100, "min_sample_rate": 44100})
    assert result["status"] == "pass"
    assert any(c["name"] == "sample_rate" and c["status"] == "pass" for c in result["checks"])
