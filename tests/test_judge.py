import json
import os
from pathlib import Path

import pytest
from PIL import Image

from gemflow import evaluate as ev
from gemflow.judge import GeminiJudge, JudgeConfig


def make_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (255, 0, 0)).save(path)
    return path


class Interaction:
    def __init__(self, text, usage=None):
        self.output_text = text
        self.usage = usage


class FakeInteractions:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeClient:
    def __init__(self, response):
        self.interactions = FakeInteractions(response)


def test_judge_config_defaults_to_disabled_and_validates_types():
    cfg = JudgeConfig.from_mapping(None)
    assert cfg.enabled is False and cfg.model == "gemini-3.8-flash"
    assert cfg.min_score == 0.7
    enabled = JudgeConfig.from_mapping({"enabled": True, "min_score": 0.8, "rubric": "prompt fidelity"})
    assert enabled.enabled is True and enabled.min_score == 0.8 and enabled.rubric == "prompt fidelity"
    with pytest.raises(ValueError, match="min_score"):
        JudgeConfig.from_mapping({"enabled": True, "min_score": 2})
    with pytest.raises(ValueError, match="enabled"):
        JudgeConfig.from_mapping({"enabled": "yes"})


def test_suite_preserves_judge_config_in_roundtrip():
    suite = ev.EvalSuite.from_dict({
        "name": "judge-suite",
        "judge": {"enabled": True, "model": "gemini-3.8-flash", "min_score": 0.8, "rubric": "quality"},
        "cases": [{"id": "img", "kind": "image", "prompt": "cat"}],
        "variants": [{"name": "base", "request": {}}],
    })
    assert suite.judge.enabled is True and suite.judge.min_score == 0.8
    assert ev.EvalSuite.from_dict(suite.to_dict()) == suite


def test_gemini_judge_reports_error_when_api_key_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    judge = GeminiJudge(JudgeConfig(enabled=True), client_factory=lambda key: FakeClient(Interaction("{}")))
    result = judge.evaluate(kind="image", files=[make_png(tmp_path / "x.png")], prompt="cat", expect={})
    assert result["status"] == "error" and "API key" in result["detail"]


def test_gemini_judge_sends_media_and_parses_structured_score(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    response = Interaction(json.dumps({"score": 0.91, "passed": True, "rationale": "prompt matches"}),
                           usage={"total_input_tokens": 10})
    client = FakeClient(response)
    judge = GeminiJudge(JudgeConfig(enabled=True, min_score=0.7), client_factory=lambda key: client)
    result = judge.evaluate(kind="image", files=[make_png(tmp_path / "x.png")], prompt="cat", expect={})
    assert result["status"] == "pass" and result["score"] == 0.91 and result["passed"] is True
    assert result["model"] == "gemini-3.8-flash" and result["usage"]["total_input_tokens"] == 10
    body = client.interactions.calls[0]
    assert body["model"] == "gemini-3.8-flash"
    assert body["response_format"]["mime_type"] == "application/json"
    media = [p for p in body["input"] if p.get("type") == "image"]
    assert media and media[0]["mime_type"] == "image/png" and media[0]["data"]


def test_gemini_judge_low_score_is_fail_even_if_model_passed_true(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    response = Interaction(json.dumps({"score": 0.4, "passed": True, "rationale": "weak"}))
    judge = GeminiJudge(JudgeConfig(enabled=True, min_score=0.7), client_factory=lambda key: FakeClient(response))
    result = judge.evaluate(kind="image", files=[make_png(tmp_path / "x.png")], prompt="cat", expect={})
    assert result["status"] == "fail" and result["passed"] is False


def test_gemini_judge_skips_oversized_media_without_api_call(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    f = tmp_path / "big.mp4"
    f.write_bytes(b"x" * 32)
    client = FakeClient(Interaction("{}"))
    cfg = JudgeConfig(enabled=True, max_inline_bytes=8)
    judge = GeminiJudge(cfg, client_factory=lambda key: client)
    result = judge.evaluate(kind="video", files=[f], prompt="city", expect={})
    assert result["status"] == "skipped" and "20" not in result["detail"]
    assert client.interactions.calls == []


def test_run_suite_applies_judge_and_low_score_fails_case(tmp_path):
    image = make_png(tmp_path / "artifacts" / "img" / "base" / "img.png")

    class LowJudge:
        def evaluate(self, *, kind, files, prompt, expect):
            assert files == [image]
            return {"status": "fail", "score": 0.2, "passed": False, "rationale": "not a cat", "model": "fake"}

    suite = ev.EvalSuite.from_dict({
        "name": "judge-run",
        "cases": [{"id": "img", "kind": "image", "prompt": "cat", "expect": {"extensions": [".png"]}}],
        "variants": [{"name": "base", "request": {}}],
    })
    report = ev.run_suite(suite, tmp_path / "eval", artifacts=tmp_path / "artifacts", judge=LowJudge())
    row = report["rows"][0]
    assert row["status"] == "fail"
    assert row["judge"]["score"] == 0.2
    assert any(c["name"] == "judge" and c["status"] == "fail" for c in row["checks"])
    assert report["judge"]["status"] == "enabled"


def test_run_suite_preserves_deterministic_result_when_judge_errors(tmp_path):
    make_png(tmp_path / "artifacts" / "img" / "base" / "img.png")

    class ErrorJudge:
        def evaluate(self, *, kind, files, prompt, expect):
            return {"status": "error", "detail": "quota", "model": "fake"}

    suite = ev.EvalSuite.from_dict({
        "name": "judge-error",
        "cases": [{"id": "img", "kind": "image", "prompt": "cat", "expect": {"extensions": [".png"]}}],
        "variants": [{"name": "base", "request": {}}],
    })
    report = ev.run_suite(suite, tmp_path / "eval", artifacts=tmp_path / "artifacts", judge=ErrorJudge())
    row = report["rows"][0]
    assert row["status"] == "pass"
    assert row["judge"]["status"] == "error"
    assert any(c["name"] == "judge" and c["status"] == "skipped" for c in row["checks"])


def test_gemini_judge_reads_api_key_from_gemflow_config_env(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("GEMFLOW_HOME", str(tmp_path / "home"))
    config = tmp_path / "home" / "config"
    config.mkdir(parents=True)
    (config / ".env").write_text("GEMINI_API_KEY=from-dotenv\n", encoding="utf-8")
    seen = []

    def factory(key):
        seen.append(key)
        return FakeClient(Interaction(json.dumps({"score": 0.9, "passed": True, "rationale": "ok"})))

    judge = GeminiJudge(JudgeConfig(enabled=True), client_factory=factory)
    result = judge.evaluate(kind="image", files=[make_png(tmp_path / "x.png")], prompt="cat", expect={})
    assert seen == ["from-dotenv"]
    assert result["status"] == "pass"
