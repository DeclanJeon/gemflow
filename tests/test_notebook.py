"""WO-07: NotebookLM pipeline (intent parsing, nlm argv, resumable advance with a fake nlm)."""

import json
import re
from pathlib import Path

import pytest

from gemflow import notebook as nb
from tests.support import S

NB_ID = "11111111-1111-4111-8111-111111111111"
ART_ID = "22222222-2222-4222-8222-222222222222"


# ---- intent ------------------------------------------------------------------------
@pytest.mark.parametrize("text,kind", [
    ("이 소재로 흑백만화를 만들어줘", "comic"), ("make a manga about this", "comic"),
    ("팟캐스트 만들어줘", "audio"), ("turn this into a podcast", "audio"),
    ("슬라이드로 정리해줘", "slides"), ("발표자료 만들어", "slides"),
    ("인포그래픽 만들어줘", "infographic"), ("브리핑 보고서 써줘", "report"),
    ("퀴즈 만들어줘", "quiz"), ("플래시카드로 만들어줘", "flashcards"),
    ("마인드맵 그려줘", "mindmap"), ("데이터 표로 정리해줘", "data-table"),
    ("설명 영상 개요 만들어줘", "video"),
])
def test_intent_picks_the_artifact(text, kind):
    assert nb.parse_intent(text).kind == kind


def test_intent_unknown_returns_none():
    assert nb.parse_intent("오늘 날씨 어때") is None


def test_black_and_white_comic_steers_focus_and_options():
    i = nb.parse_intent("이 소재로 흑백 만화를 세로로 한 페이지만 만들어줘")
    assert i.kind == "comic" and i.options["orientation"] == "portrait" and i.options["length"] == "one_page"
    assert "black-and-white" in i.focus.lower() and "no color" in i.focus.lower()
    c = nb.parse_intent("컬러 수채화풍 만화 길게")
    assert c.options["style"] == "watercolor" and c.options["length"] == "long" and "black-and-white" not in c.focus.lower()


def test_podcast_variants():
    assert nb.parse_intent("팟캐스트를 토론 형식으로 짧게").options == {"format": "debate", "length": "short"}
    assert nb.parse_intent("팟캐스트 만들어줘").options == {"format": "deep_dive", "length": "default"}


# ---- argv --------------------------------------------------------------------------
def test_create_argv_per_kind():
    assert nb.create_argv("comic", NB_ID, {"style": "kawaii", "length": "one_page", "orientation": "portrait"},
                          "흑백", "ko") == ["nlm", "comic", "create", NB_ID, "--style", "kawaii", "--length", "one_page",
                                           "--orientation", "portrait", "--language", "ko", "--focus", "흑백", "--confirm",
                                           "--json"]
    a = nb.create_argv("audio", NB_ID, {"format": "brief", "length": "short"}, "", "ko")
    assert a[:4] == ["nlm", "audio", "create", NB_ID] and "--format" in a and "--focus" not in a
    assert nb.create_argv("data-table", NB_ID, {}, "가격 비교", "ko")[3:5] == [NB_ID, "가격 비교"]
    assert nb.create_argv("mindmap", NB_ID, {}, "", "ko")[:3] == ["nlm", "mindmap", "create"]
    assert nb.create_argv("quiz", NB_ID, {"count": 5}, "x", "ko").count("--count") == 1


def test_download_argv_and_extension():
    assert nb.download_argv("comic", NB_ID, ART_ID, Path("/o/c.pdf")) == [
        "nlm", "download", "comic", NB_ID, "--output", "/o/c.pdf", "--id", ART_ID, "--no-progress"]
    assert nb.EXT["audio"] == ".m4a" and nb.EXT["comic"] == ".pdf" and nb.EXT["report"] == ".md"
    assert "--format" in nb.download_argv("quiz", NB_ID, ART_ID, Path("/o/q.json"))


# ---- advance with a fake nlm -----------------------------------------------------------
class FakeNlm:
    def __init__(self, statuses=("in_progress", "completed"), usage_left=100, fail_create=False):
        self.calls, self.statuses, self.usage_left, self.fail_create = [], list(statuses), usage_left, fail_create

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        a = " ".join(argv[1:3])
        if a == "usage --json" or argv[1] == "usage":
            return 0, json.dumps({"windows": [{"window": "rolling", "percent_remaining": self.usage_left,
                                               "resets_at": "2026-12-09T14:31:34+00:00"}]}), ""
        if argv[1:3] == ["notebook", "create"]:
            return 0, json.dumps({"id": NB_ID, "title": argv[3]}), ""
        if argv[1:3] == ["source", "add"]:
            return 0, json.dumps({"source_id": "s1"}), ""
        if argv[2] == "create":
            if self.fail_create:
                return 1, "", "boom"
            return 0, json.dumps({"artifact_id": ART_ID, "status": "in_progress"}), ""
        if argv[1:3] == ["studio", "status"]:
            st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return 0, json.dumps([{"id": ART_ID, "artifact_id": ART_ID, "type": "comic", "status": st}]), ""
        if argv[1] == "download":
            out = Path(argv[argv.index("--output") + 1])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"%PDF")
            return 0, "", ""
        return 1, "", "unexpected " + " ".join(argv)


def make_studio(tmp_path, nlm, **kw):
    s = S(output_dir=tmp_path / "out")
    return nb.Studio(s, runner=nlm, state_dir=tmp_path / "state", sleep=lambda x: None, **kw)


def test_make_runs_all_phases_and_downloads(tmp_path):
    nlm = FakeNlm()
    st = make_studio(tmp_path, nlm)
    job = st.start(nb.StudioRequest(kind="comic", title="수학 이야기", texts=["피타고라스 정리를 설명하는 소재"],
                                    focus="black-and-white manga", options={"length": "one_page"}))
    job = st.run_to_completion(job["id"], poll_s=0, timeout_s=60)
    assert job["phase"] == "done" and job["status"] == "succeeded"
    assert job["notebook_id"] == NB_ID and job["artifact_id"] == ART_ID
    assert Path(job["files"][0]).is_file() and job["files"][0].endswith(".pdf")
    verbs = [" ".join(c[1:3]) for c in nlm.calls]
    assert verbs.index("notebook create") < verbs.index("source add") < verbs.index("comic create") < verbs.index("download comic")


def test_existing_notebook_skips_creation(tmp_path):
    nlm = FakeNlm()
    st = make_studio(tmp_path, nlm)
    job = st.start(nb.StudioRequest(kind="comic", notebook_id=NB_ID))
    st.run_to_completion(job["id"], poll_s=0, timeout_s=60)
    assert not any(c[1:3] == ["notebook", "create"] for c in nlm.calls)
    assert not any(c[1:3] == ["source", "add"] for c in nlm.calls)  # nothing to add either


def test_advance_is_resumable_and_does_not_recreate(tmp_path):
    nlm = FakeNlm(statuses=["in_progress"])
    st = make_studio(tmp_path, nlm)
    job = st.start(nb.StudioRequest(kind="comic", texts=["x"]))
    j1 = st.advance(job["id"])
    assert j1["phase"] == "generating" and j1["status"] == "running"
    creates = sum(1 for c in nlm.calls if c[2] == "create" and c[1] == "comic")
    j2 = st.advance(job["id"])  # still generating: only polls
    assert j2["phase"] == "generating" and sum(1 for c in nlm.calls if c[2] == "create" and c[1] == "comic") == creates == 1
    nlm.statuses = ["completed"]
    assert st.advance(job["id"])["phase"] == "done"


def test_low_usage_stops_before_creating(tmp_path):
    nlm = FakeNlm(usage_left=0)
    st = make_studio(tmp_path, nlm)
    job = st.start(nb.StudioRequest(kind="comic", texts=["x"]))
    j = st.run_to_completion(job["id"], poll_s=0, timeout_s=10)
    assert j["status"] == "failed" and "사용량" in j["detail"] and not any(c[2] == "create" for c in nlm.calls[1:])


def test_create_failure_marks_job_failed_with_detail(tmp_path):
    st = make_studio(tmp_path, FakeNlm(fail_create=True))
    job = st.start(nb.StudioRequest(kind="comic", texts=["x"]))
    j = st.run_to_completion(job["id"], poll_s=0, timeout_s=10)
    assert j["status"] == "failed" and "boom" in j["detail"]


def test_failed_artifact_status_fails_the_job(tmp_path):
    st = make_studio(tmp_path, FakeNlm(statuses=["failed"]))
    job = st.start(nb.StudioRequest(kind="comic", texts=["x"]))
    assert st.run_to_completion(job["id"], poll_s=0, timeout_s=10)["status"] == "failed"


def test_make_from_text_builds_request(tmp_path):
    req, note = nb.request_from_text("이 소재로 흑백만화 만들어줘", texts=["본문"], urls=["https://a.com"])
    assert req.kind == "comic" and req.texts == ["본문"] and req.urls == ["https://a.com"] and note == ""
    req2, note2 = nb.request_from_text("흑백만화 만들어줘")  # no source: the sentence itself becomes the source
    assert req2.texts and "요청문" in note2
    with pytest.raises(ValueError):
        nb.request_from_text("오늘 날씨", texts=["x"])
    assert nb.request_from_text("뭐든", kind="audio", texts=["x"])[0].kind == "audio"


# ---- CLI / MCP surface ---------------------------------------------------------------------
def _studio_with(tmp_path, nlm):
    return make_studio(tmp_path, nlm)


def test_cli_make_runs_pipeline_and_prints_json(tmp_path, monkeypatch):
    from click.testing import CliRunner
    from gemflow import cli

    st = _studio_with(tmp_path, FakeNlm())
    monkeypatch.setattr(cli, "_studio", lambda: st)
    r = CliRunner().invoke(cli.main, ["make", "이 소재로 흑백만화 만들어줘", "--text", "피타고라스", "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["status"] == "succeeded" and out["files"][0].endswith(".pdf") and out["request"]["kind"] == "comic"
    assert "black-and-white" in out["request"]["focus"]


def test_cli_make_unknown_request_is_a_usage_error(tmp_path, monkeypatch):
    from click.testing import CliRunner
    from gemflow import cli

    monkeypatch.setattr(cli, "_studio", lambda: _studio_with(tmp_path, FakeNlm()))
    r = CliRunner().invoke(cli.main, ["make", "오늘 날씨 어때"])
    assert r.exit_code != 0 and "지원" in r.output


def test_cli_make_no_wait_then_resume(tmp_path, monkeypatch):
    from click.testing import CliRunner
    from gemflow import cli

    nlm = FakeNlm(statuses=["in_progress"])
    st = _studio_with(tmp_path, nlm)
    monkeypatch.setattr(cli, "_studio", lambda: st)
    first = json.loads(CliRunner().invoke(cli.main, ["make", "팟캐스트 만들어줘", "--text", "x", "--no-wait", "--json"]).output)
    assert first["status"] == "running" and first["phase"] == "generating"
    nlm.statuses = ["completed"]
    nlm.calls.clear()
    done = json.loads(CliRunner().invoke(cli.main, ["studio", "resume", first["id"], "--json"]).output)
    assert done["status"] == "succeeded" and not any(c[2] == "create" for c in nlm.calls if len(c) > 2)
    listing = CliRunner().invoke(cli.main, ["studio", "list", "--json"]).output
    assert first["id"] in listing


def test_mcp_make_and_job(tmp_path, monkeypatch):
    import asyncio

    from gemflow import mcp_server

    nlm = FakeNlm(statuses=["in_progress"])
    st = _studio_with(tmp_path, nlm)
    monkeypatch.setattr(mcp_server, "_studio", lambda: st)
    first = json.loads(asyncio.run(mcp_server.gemflow_make("흑백만화 만들어줘", texts=["x"])))
    assert first["status"] == "running" and first["phase"] == "generating" and first["instruction"]
    nlm.statuses = ["completed"]
    done = json.loads(asyncio.run(mcp_server.gemflow_studio_job(first["id"])))
    assert done["status"] == "succeeded" and done["files"]
    bad = json.loads(asyncio.run(mcp_server.gemflow_make("날씨")))
    assert bad["status"] == "error"


# ---- guaranteed black-and-white (the comic focus prompt alone did not keep NotebookLM from using color) ----------
def test_bw_intent_sets_monochrome_flag():
    assert nb.parse_intent("흑백만화 만들어줘").options["bw"] is True
    assert "bw" not in nb.parse_intent("컬러 만화 만들어줘").options


def test_monochrome_pdf_has_no_color(tmp_path):
    import shutil

    from PIL import Image

    if shutil.which("pdftoppm") is None:
        pytest.skip("pdftoppm(poppler) 없음")
    src = tmp_path / "color.pdf"
    pages = [Image.new("RGB", (120, 160), c) for c in ((250, 20, 20), (20, 200, 40))]
    pages[0].save(src, "PDF", save_all=True, append_images=pages[1:])
    dest = nb.to_monochrome_pdf(src, tmp_path / "bw.pdf")
    out = tmp_path / "pg"
    import subprocess

    subprocess.run(["pdftoppm", "-r", "30", "-png", str(dest), str(out)], check=True)
    shots = sorted(tmp_path.glob("pg*.png"))
    assert len(shots) == 2
    for s in shots:
        im = Image.open(s).convert("RGB")
        assert all(max(p) - min(p) < 12 for p in im.getdata())  # gray: R≈G≈B


def test_make_bw_comic_keeps_original_and_adds_bw_file(tmp_path):
    made = []

    def fake_mono(src, dest):
        made.append((src, dest))
        Path(dest).write_bytes(b"%PDF-bw")
        return Path(dest)

    st = make_studio(tmp_path, FakeNlm(), monochrome=fake_mono)
    req, _ = nb.request_from_text("이 소재로 흑백만화 만들어줘", texts=["x"])
    job = st.run_to_completion(st.start(req)["id"], poll_s=0, timeout_s=30)
    assert job["status"] == "succeeded" and len(job["files"]) == 2
    assert job["files"][0].endswith("_bw.pdf") and job["files"][1].endswith(".pdf") and "_bw" not in Path(job["files"][1]).name
    assert made


def test_bw_failure_keeps_color_original_with_warning(tmp_path):
    def boom(src, dest):
        raise RuntimeError("pdftoppm 없음")

    st = make_studio(tmp_path, FakeNlm(), monochrome=boom)
    req, _ = nb.request_from_text("흑백만화 만들어줘", texts=["x"])
    job = st.run_to_completion(st.start(req)["id"], poll_s=0, timeout_s=30)
    assert job["status"] == "succeeded" and len(job["files"]) == 1 and "흑백 변환 실패" in job["detail"]
