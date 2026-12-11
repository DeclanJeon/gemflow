import asyncio
import json
from pathlib import Path

from click.testing import CliRunner
from PIL import Image

from gemflow import cli, mcp_server


def suite_file(tmp_path: Path) -> Path:
    f = tmp_path / "suite.json"
    f.write_text(json.dumps({
        "name": "surface",
        "cases": [{"id": "img", "kind": "image", "prompt": "cat", "request": {"aspect": "1:1"},
                   "expect": {"extensions": [".png"]}}],
        "variants": [{"name": "base", "request": {}}],
    }, ensure_ascii=False))
    return f


def test_cli_eval_validate_plan_and_dry_run_do_not_touch_service(tmp_path, monkeypatch):
    f = suite_file(tmp_path)
    monkeypatch.setattr(cli, "_service", lambda: (_ for _ in ()).throw(AssertionError("service touched")))
    r = CliRunner().invoke(cli.main, ["eval", "validate", str(f), "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["valid"] is True
    r = CliRunner().invoke(cli.main, ["eval", "plan", str(f), "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["rows"][0]["case_id"] == "img"
    out = tmp_path / "eval"
    r = CliRunner().invoke(cli.main, ["eval", "run", str(f), "--out", str(out), "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["state"] == "dry-run"
    assert (out / "results.json").is_file()


def test_cli_eval_validate_rejects_bad_json(tmp_path):
    f = tmp_path / "bad.json"
    f.write_text("{")
    assert CliRunner().invoke(cli.main, ["eval", "validate", str(f)]).exit_code != 0


def test_cli_eval_execute_marks_needs_approval_as_held(tmp_path, monkeypatch):
    f = suite_file(tmp_path)

    class Res:
        status = "needs_approval"
        files = []
        detail = "paid approval"
        route = None
        job_id = "job1"

    class Svc:
        def submit(self, req, account=None):
            return Res()

    monkeypatch.setattr(cli, "_service", lambda: Svc())
    out = tmp_path / "eval"
    r = CliRunner().invoke(cli.main, ["eval", "run", str(f), "--out", str(out), "--execute", "--json"])
    assert r.exit_code == 0
    report = json.loads(r.output)
    assert report["rows"][0]["status"] == "held" and report["summary"]["fail"] == 0


def test_cli_eval_artifacts_mode(tmp_path):
    f = suite_file(tmp_path)
    target = tmp_path / "artifacts" / "img" / "base"
    target.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(target / "img.png")
    r = CliRunner().invoke(cli.main, ["eval", "run", str(f), "--out", str(tmp_path / "eval"),
                                      "--artifacts", str(tmp_path / "artifacts"), "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["summary"]["pass"] == 1


def test_cli_eval_judge_flag_uses_opted_in_judge(tmp_path, monkeypatch):
    import gemflow.judge as judge_mod

    class FakeJudge:
        def __init__(self, config):
            self.config = config

        def evaluate(self, *, kind, files, prompt, expect):
            return {"status": "pass", "score": 0.9, "passed": True, "rationale": "ok", "model": self.config.model}

    monkeypatch.setattr(judge_mod, "GeminiJudge", FakeJudge)
    f = suite_file(tmp_path)
    target = tmp_path / "artifacts" / "img" / "base"
    target.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(target / "img.png")
    r = CliRunner().invoke(cli.main, ["eval", "run", str(f), "--out", str(tmp_path / "eval"),
                                      "--artifacts", str(tmp_path / "artifacts"), "--judge",
                                      "--judge-model", "gemini-test", "--json"])
    assert r.exit_code == 0, r.output
    report = json.loads(r.output)
    assert report["judge"]["status"] == "enabled"
    assert report["rows"][0]["judge"]["model"] == "gemini-test"


def test_cli_eval_suite_enabled_judge_runs_without_cli_flag(tmp_path, monkeypatch):
    import gemflow.judge as judge_mod

    class FakeJudge:
        def __init__(self, config):
            self.config = config

        def evaluate(self, *, kind, files, prompt, expect):
            return {"status": "pass", "score": 0.9, "passed": True, "rationale": "ok", "model": self.config.model}

    monkeypatch.setattr(judge_mod, "GeminiJudge", FakeJudge)
    data = json.loads(suite_file(tmp_path).read_text())
    data["judge"] = {"enabled": True, "model": "suite-model"}
    f = tmp_path / "suite-judge.json"
    f.write_text(json.dumps(data))
    target = tmp_path / "artifacts" / "img" / "base"
    target.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(target / "img.png")
    r = CliRunner().invoke(cli.main, ["eval", "run", str(f), "--out", str(tmp_path / "eval"),
                                      "--artifacts", str(tmp_path / "artifacts"), "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["rows"][0]["judge"]["model"] == "suite-model"


def test_mcp_eval_judge_arguments_are_forwarded(tmp_path, monkeypatch):
    import gemflow.judge as judge_mod

    class FakeJudge:
        def __init__(self, config):
            self.config = config

        def evaluate(self, *, kind, files, prompt, expect):
            return {"status": "pass", "score": 0.9, "passed": True, "rationale": "ok", "model": self.config.model}

    monkeypatch.setattr(judge_mod, "GeminiJudge", FakeJudge)
    suite = json.loads(suite_file(tmp_path).read_text())
    target = tmp_path / "artifacts" / "img" / "base"
    target.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(target / "img.png")
    run = json.loads(asyncio.run(mcp_server.gemflow_eval_run(
        suite, str(tmp_path / "eval"), artifacts=str(tmp_path / "artifacts"), judge=True, judge_model="mcp-model")))
    assert run["rows"][0]["judge"]["model"] == "mcp-model"


def test_cli_campaign_plan_and_build_dry_run_do_not_touch_service(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_service", lambda: (_ for _ in ()).throw(AssertionError("service touched")))
    spec = tmp_path / "campaign.json"
    r = CliRunner().invoke(cli.main, ["campaign", "plan", "AI 음악 앱 런칭", "--out", str(spec)])
    assert r.exit_code == 0 and json.loads(spec.read_text())["assets"]
    r = CliRunner().invoke(cli.main, ["campaign", "build", str(spec), "--out", str(tmp_path / "out"), "--dry-run", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["state"] == "dry-run"


def test_cli_site_plan_and_build_dry_run_do_not_touch_service(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_service", lambda: (_ for _ in ()).throw(AssertionError("service touched")))
    spec = tmp_path / "site.json"
    r = CliRunner().invoke(cli.main, ["site", "plan", "AI 음악 앱", "--sections", "4", "--out", str(spec)])
    assert r.exit_code == 0 and len(json.loads(spec.read_text())["sections"]) == 4
    r = CliRunner().invoke(cli.main, ["site", "build", str(spec), "--out", str(tmp_path / "out"), "--dry-run", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["state"] == "dry-run"


def test_cli_stitch_list_create_generate_and_get_screen_use_client(tmp_path, monkeypatch):
    class FakeStitch:
        def list_projects(self):
            return {"projects": [{"name": "projects/123", "title": "demo"}]}

        def create_project(self, title):
            assert title == "demo project"
            return {"name": "projects/123", "title": title}

        def generate_screen(self, project, prompt, device_type="DESKTOP", model_id=None, design_system=None):
            assert project == "123" and prompt == "landing"
            return {"screen": {"name": "projects/123/screens/abc", "htmlCode": {"fileContentBase64": "PGh0bWw+", "mimeType": "text/html"}}}

        def get_screen(self, screen_name):
            assert screen_name == "projects/123/screens/abc"
            return {"screen": {"name": screen_name, "htmlCode": {"fileContentBase64": "PGh0bWw+", "mimeType": "text/html"}}}

    monkeypatch.setattr(cli, "_stitch_client", lambda: FakeStitch())
    runner = CliRunner()
    r = runner.invoke(cli.main, ["stitch", "list-projects", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["projects"][0]["name"] == "projects/123"
    r = runner.invoke(cli.main, ["stitch", "create-project", "--title", "demo project", "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["name"] == "projects/123"
    out = tmp_path / "screen"
    r = runner.invoke(cli.main, ["stitch", "generate", "--project-id", "123", "--prompt", "landing", "--out", str(out), "--json"])
    assert r.exit_code == 0, r.output
    assert (out / "screen.html").read_bytes() == b"<html>"
    assert json.loads(r.output)["screen_name"] == "projects/123/screens/abc"
    out2 = tmp_path / "screen2"
    r = runner.invoke(cli.main, ["stitch", "get-screen", "--screen-name", "projects/123/screens/abc", "--out", str(out2), "--json"])
    assert r.exit_code == 0 and (out2 / "screen.html").is_file()


def test_cli_stitch_reports_config_error_without_traceback(monkeypatch):
    from gemflow.stitch import StitchConfigError

    def broken():
        raise StitchConfigError("missing key")

    monkeypatch.setattr(cli, "_stitch_client", broken)
    r = CliRunner().invoke(cli.main, ["stitch", "list-projects"])
    assert r.exit_code != 0 and "missing key" in r.output and "Traceback" not in r.output


def test_mcp_stitch_tools_are_listed_and_forwarded(tmp_path, monkeypatch):
    class FakeStitch:
        def list_projects(self):
            return {"projects": []}

        def create_project(self, title):
            return {"name": "projects/1", "title": title}

        def generate_screen(self, project, prompt, device_type="DESKTOP", model_id=None, design_system=None):
            return {"screen": {"name": "projects/1/screens/s", "htmlCode": {"fileContentBase64": "eA==", "mimeType": "text/html"}}}

        def get_screen(self, screen_name):
            return {"screen": {"name": screen_name}}

    monkeypatch.setattr(mcp_server, "_stitch_client", lambda: FakeStitch())
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {"gemflow_stitch_list_projects", "gemflow_stitch_create_project", "gemflow_stitch_generate", "gemflow_stitch_get_screen"} <= names
    listed = json.loads(asyncio.run(mcp_server.gemflow_stitch_list_projects()))
    assert listed["projects"] == []
    made = json.loads(asyncio.run(mcp_server.gemflow_stitch_create_project("x")))
    assert made["name"] == "projects/1"
    generated = json.loads(asyncio.run(mcp_server.gemflow_stitch_generate("1", "landing", str(tmp_path / "s"))))
    assert generated["screen_name"] == "projects/1/screens/s"
    assert (tmp_path / "s" / "screen.html").is_file()
    got = json.loads(asyncio.run(mcp_server.gemflow_stitch_get_screen("projects/1/screens/s", str(tmp_path / "g"))))
    assert got["screen_name"] == "projects/1/screens/s"


def test_cli_pomelli_campaign_dry_run_and_execute(tmp_path, monkeypatch):
    runner = CliRunner()
    r = runner.invoke(cli.main, ["pomelli", "campaign", "AI music app launch", "--out", str(tmp_path / "p"), "--json"])
    assert r.exit_code == 0 and json.loads(r.output)["status"] == "dry-run"
    assert not (tmp_path / "p" / "pomelli-report.json").exists()

    def fake_runner(req, out_dir):
        assert req.execute is True and req.aspect == "9:16"
        return {"status": "succeeded", "campaign_title": "AI launch", "detail": "captured"}

    monkeypatch.setattr(cli, "_pomelli_runner", lambda: fake_runner)
    r = runner.invoke(cli.main, ["pomelli", "campaign", "AI music app launch", "--aspect", "9:16",
                                 "--out", str(tmp_path / "p"), "--execute", "--json"])
    assert r.exit_code == 0, r.output
    report = json.loads(r.output)
    assert report["status"] == "succeeded"
    assert (tmp_path / "p" / "pomelli-report.json").is_file()


def test_cli_pomelli_campaign_error_exits_nonzero(tmp_path, monkeypatch):
    def failing_runner(req, out_dir):
        return {"status": "error", "detail": "timeout"}

    monkeypatch.setattr(cli, "_pomelli_runner", lambda: failing_runner)
    r = CliRunner().invoke(cli.main, ["pomelli", "campaign", "AI music app launch",
                                      "--out", str(tmp_path / "p"), "--execute", "--json"])
    assert r.exit_code == 1
    assert json.loads(r.output)["status"] == "error"


def test_mcp_pomelli_campaign_dry_run_and_execute(tmp_path, monkeypatch):
    dry = json.loads(asyncio.run(mcp_server.gemflow_pomelli_campaign("AI music app launch", str(tmp_path / "p"))))
    assert dry["status"] == "dry-run"

    def fake_runner(req, out_dir):
        return {"status": "succeeded", "campaign_title": "AI launch"}

    monkeypatch.setattr(mcp_server, "_pomelli_runner", lambda: fake_runner)
    run = json.loads(asyncio.run(mcp_server.gemflow_pomelli_campaign(
        "AI music app launch", str(tmp_path / "p"), aspect="1:1", execute=True)))
    assert run["status"] == "succeeded"
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert "gemflow_pomelli_campaign" in names


def test_mcp_orchestration_tools_are_listed():
    names = {t.name for t in asyncio.run(mcp_server.server.list_tools())}
    assert {"gemflow_eval_validate", "gemflow_eval_plan", "gemflow_eval_run",
            "gemflow_campaign_plan", "gemflow_campaign_build",
            "gemflow_site_plan", "gemflow_site_build"} <= names


def test_mcp_eval_plan_validate_and_dry_run(tmp_path):
    suite = json.loads(suite_file(tmp_path).read_text())
    valid = json.loads(asyncio.run(mcp_server.gemflow_eval_validate(suite)))
    assert valid["valid"] is True
    planned = json.loads(asyncio.run(mcp_server.gemflow_eval_plan(suite)))
    assert planned["rows"][0]["case_id"] == "img"
    run = json.loads(asyncio.run(mcp_server.gemflow_eval_run(suite, str(tmp_path / "eval"))))
    assert run["state"] == "dry-run"
    bad = json.loads(asyncio.run(mcp_server.gemflow_eval_validate({"name": "x", "cases": [], "variants": []})))
    assert bad["status"] == "error"


def test_mcp_campaign_and_site_plan_and_dry_build(tmp_path):
    cplan = json.loads(asyncio.run(mcp_server.gemflow_campaign_plan("AI 음악 앱 런칭")))
    assert cplan["spec"]["assets"]
    cdry = json.loads(asyncio.run(mcp_server.gemflow_campaign_build(cplan["spec"], str(tmp_path / "c"), dry_run=True)))
    assert cdry["state"] == "dry-run"
    badc = json.loads(asyncio.run(mcp_server.gemflow_campaign_build({"title": "x", "assets": []}, str(tmp_path / "c"), dry_run=True)))
    assert badc["status"] == "error"

    splan = json.loads(asyncio.run(mcp_server.gemflow_site_plan("AI 음악 앱", sections=4)))
    assert len(splan["spec"]["sections"]) == 4
    sdry = json.loads(asyncio.run(mcp_server.gemflow_site_build(splan["spec"], str(tmp_path / "s"), dry_run=True)))
    assert sdry["state"] == "dry-run"
    bads = json.loads(asyncio.run(mcp_server.gemflow_site_build({"title": "x", "sections": []}, str(tmp_path / "s"), dry_run=True)))
    assert bads["status"] == "error"
