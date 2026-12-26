from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = SKILL_ROOT / "references" / "flow-agent-spec.json"
SCRIPT_PATH = SKILL_ROOT / "scripts" / "route_flow_request.py"


def _make_gemflow_home(tmp_path: Path, accounts: list[str] | None = None, local_cfg: dict | None = None) -> Path:
    home = tmp_path / "gemflow_home"
    cfg_dir = home / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    if accounts is not None:
        (cfg_dir / "accounts.toml").write_text(f"accounts = {json.dumps(accounts)}\n", encoding="utf-8")
    if local_cfg is not None:
        (cfg_dir / "flow-agent.local.json").write_text(json.dumps(local_cfg), encoding="utf-8")
    return home


def run_cli(*args: str, gemflow_home: Path | None = None, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("FLOW_AGENT_ACCOUNT", None)
    env.pop("GEMFLOW_ACCOUNT", None)
    if gemflow_home is not None:
        env["GEMFLOW_HOME"] = str(gemflow_home)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_spec_integrity_and_dynamic_account_resolution():
    data = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    for key in ("schema_version", "meta", "surfaces_and_modes", "settings_contract", "capabilities", "routing_matrix", "ui_contract"):
        assert key in data
    meta = data["meta"]
    assert "required_account" not in meta
    assert "disallowed_accounts" not in meta
    assert meta["account_resolution"]["strategy"] == "dynamic"
    assert meta["project_isolation"]["anchor_file"] == ".flow-project.json"


def test_validate_spec_cli():
    res = run_cli("--validate-spec")
    assert res.returncode == 0, res.stderr
    payload = json.loads(res.stdout)
    assert payload["valid"] is True
    assert payload["strategy"] == "dynamic"
    assert payload["has_project_isolation"] is True


def test_auto_resolves_account_from_accounts_toml(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice", "backup"])
    res = run_cli("--task", "video", "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["account"] == "alice"
    assert d["account_source"] == "accounts.toml"
    assert d["lock_file"].endswith("gemini-alice.lock")
    assert d["project_key"] == "default"


def test_unregistered_account_is_blocked_unless_explicitly_allowed(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    blocked = run_cli("--task", "video", "--account", "bob", "--json", gemflow_home=home)
    assert blocked.returncode != 0
    payload = json.loads(blocked.stdout)
    assert payload["status"] == "blocked"
    assert "bob" in payload["reason"]

    allowed = run_cli("--task", "video", "--account", "bob", "--allow-unregistered", "--json", gemflow_home=home)
    assert allowed.returncode == 0, allowed.stderr
    assert json.loads(allowed.stdout)["account"] == "bob"


def test_env_var_overrides_accounts_toml(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice", "bob"])
    res = run_cli("--task", "video", "--json", gemflow_home=home, extra_env={"FLOW_AGENT_ACCOUNT": "bob"})
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["account"] == "bob"
    assert d["account_source"] == "env:FLOW_AGENT_ACCOUNT"


def test_local_config_default_and_disabled_accounts(tmp_path: Path):
    home = _make_gemflow_home(
        tmp_path,
        accounts=["alice", "expired"],
        local_cfg={
            "default_account": "alice",
            "disabled_accounts": [{"account": "expired", "reason": "subscription cancelled"}],
        },
    )
    ok = run_cli("--task", "video", "--json", gemflow_home=home)
    assert ok.returncode == 0, ok.stderr
    d_ok = json.loads(ok.stdout)
    assert d_ok["account"] == "alice"
    assert d_ok["account_source"] == "flow-agent.local.json"

    blocked = run_cli("--task", "video", "--account", "expired", "--json", gemflow_home=home)
    assert blocked.returncode != 0
    d_blk = json.loads(blocked.stdout)
    assert d_blk["status"] == "blocked"
    assert "subscription cancelled" in d_blk["reason"]


def test_missing_accounts_toml_and_no_override_returns_needs_account(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=None)
    res = run_cli("--task", "video", "--json", gemflow_home=home)
    assert res.returncode != 0
    d = json.loads(res.stdout)
    assert d["status"] == "needs_account"


def test_project_isolation_requires_named_project_for_preprod_series_multishot(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    empty_ws = tmp_path / "empty_ws"
    empty_ws.mkdir()

    for flags in (
        ["--scope", "preprod_to_prod", "--needs-images", "--needs-video"],
        ["--task", "image", "--preprod"],
        ["--task", "image", "--series"],
        ["--task", "video", "--multi-shot"],
    ):
        res = run_cli(*flags, "--workspace", str(empty_ws), "--json", gemflow_home=home)
        assert res.returncode != 0
        assert json.loads(res.stdout)["status"] == "needs_project"

    # Explicit 'default' is blocked for isolated workloads unless allowed
    blk = run_cli("--task", "image", "--preprod", "--project", "default", "--workspace", str(empty_ws), "--json", gemflow_home=home)
    assert blk.returncode != 0
    assert json.loads(blk.stdout)["status"] == "blocked"


def test_init_bind_and_anchor_project_resolution_end_to_end(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    ws = tmp_path / "works" / "drama-s1"
    nested = ws / "ep01"
    nested.mkdir(parents=True)

    init_res = run_cli("--init-project", "drama-s1", "--workspace", str(ws), "--json", gemflow_home=home)
    assert init_res.returncode == 0, init_res.stderr
    assert (ws / ".flow-project.json").is_file()

    uid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    bind_res = run_cli("--bind-project", "drama-s1", "--project-id", uid, "--workspace", str(ws), "--json", gemflow_home=home)
    assert bind_res.returncode == 0, bind_res.stderr
    assert json.loads((ws / ".flow-project.json").read_text(encoding="utf-8"))["flow_project_id"] == uid

    # Running from nested directory auto-picks anchor project + UUID!
    routed = run_cli("--scope", "preprod_to_prod", "--needs-images", "--needs-video", "--workspace", str(nested), "--json", gemflow_home=home)
    assert routed.returncode == 0, routed.stderr
    d = json.loads(routed.stdout)
    assert d["project_key"] == "drama-s1"
    assert d["project_source"] == "anchor:.flow-project.json"
    assert d["flow_project_id"] == uid
    assert d["recommended_url"] == f"https://flow.google.com/project/{uid}"

    listed = run_cli("--list-projects", "--json", gemflow_home=home)
    assert listed.returncode == 0, listed.stderr
    assert json.loads(listed.stdout)["projects"]["drama-s1"]["id"] == uid


def test_preprod_to_prod_routes_both_images_and_videos_to_flow_agent(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli("--scope", "preprod_to_prod", "--needs-images", "--needs-video", "--project", "proj-1", "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["account"] == "alice"
    assert d["project_key"] == "proj-1"
    assert d["image_surface"] == "flow_agent"
    assert d["video_surface"] == "flow_agent"
    assert d["agent_mode"] == "표준"
    assert "project_memory_setup" in d["recommended_steps"]


def test_preprod_to_prod_with_narration_or_long_duration_uses_deep_thinking_and_audio_warning(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli(
        "--scope", "preprod_to_prod", "--needs-images", "--needs-video", "--narration", "--duration", "45",
        "--project", "proj-2", "--json", gemflow_home=home,
    )
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["image_surface"] == "flow_agent"
    assert d["video_surface"] == "flow_agent"
    assert d["agent_mode"] == "심층적 사고"
    assert any("무음 동영상 반환" in w for w in d["warnings"])


def test_default_video_routes_to_flow_agent(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli("--task", "video", "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["primary_surface"] == "flow_agent"
    assert d["agent_mode"] == "표준"


@pytest.mark.parametrize("flag", ["--multi-shot", "--narration", "--research", "--duration 30"])
def test_complex_video_selects_deep_thinking(tmp_path: Path, flag: str):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    extra = ["--project", "proj-c"] if flag == "--multi-shot" else []
    res = run_cli("--task", "video", *flag.split(), *extra, "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["primary_surface"] == "flow_agent"
    assert d["agent_mode"] == "심층적 사고"


def test_exact_start_end_frame_or_direct_override_routes_to_flow_direct(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res1 = run_cli("--task", "video", "--start-frame", "a.png", "--end-frame", "b.png", "--json", gemflow_home=home)
    assert res1.returncode == 0, res1.stderr
    d1 = json.loads(res1.stdout)
    assert d1["primary_surface"] == "flow_direct"
    assert d1["direct_command"] == "/animate"

    res2 = run_cli("--task", "video", "--exact-duration", "--model", "veo-lite", "--json", gemflow_home=home)
    assert res2.returncode == 0, res2.stderr
    d2 = json.loads(res2.stdout)
    assert d2["primary_surface"] == "flow_direct"
    assert d2["direct_command"] == "/video"


def test_preprod_image_only_without_video_routes_to_flow_agent(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli("--task", "image", "--preprod", "--project", "img-preprod", "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["primary_surface"] == "flow_agent"
    assert d["project_key"] == "img-preprod"
    assert d["agent_mode"] == "표준"
    assert "project_memory_setup" in d["recommended_steps"]


def test_series_image_routes_to_flow_agent(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli("--task", "image", "--series", "--project", "series-x", "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["primary_surface"] == "flow_agent"
    assert d["project_key"] == "series-x"
    assert "project_memory_setup" in d["recommended_steps"]


@pytest.mark.parametrize("flags", [
    ["--resolution", "2K"],
    ["--thinking", "high"],
    ["--aspect", "21:9"],
])
def test_2k_thinking_or_special_aspect_image_routes_to_flow_agent(tmp_path: Path, flags: list[str]):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli("--task", "image", *flags, "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["primary_surface"] == "flow_agent"
    assert d["agent_mode"] == "표준"


def test_single_standalone_image_routes_to_gemini_web_agent(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    for extra in ([], ["--count", "1", "--aspect", "16:9"], ["--count", "4"]):  # several images: one message
        res = run_cli("--task", "image", *extra, "--json", gemflow_home=home)
        assert res.returncode == 0, res.stderr
        d = json.loads(res.stdout)
        assert d["primary_surface"] == "gemini_web_agent"
        assert d["fallback_surface"] == "flow_direct"
        assert d["command"] == "gemflow image"


def test_image_direct_or_fixed_model_routes_to_flow_direct(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    for flag in (["--model", "nano3"], ["--direct"]):
        res = run_cli("--task", "image", *flag, "--json", gemflow_home=home)
        assert res.returncode == 0, res.stderr
        d = json.loads(res.stdout)
        assert d["primary_surface"] == "flow_direct"
        assert d["direct_command"] == "/image"


def test_standalone_music_routes_to_gemini_web_then_flow_music(tmp_path: Path):
    home = _make_gemflow_home(tmp_path, accounts=["alice"])
    res = run_cli("--task", "music", "--json", gemflow_home=home)
    assert res.returncode == 0, res.stderr
    d = json.loads(res.stdout)
    assert d["primary_surface"] == "gemini_web_agent"
    assert d["fallback_surface"] == "flow_music"


def test_no_hardcoded_personal_identifiers_in_skill():
    forbidden = [
        "dec" + "lan",
        "pons" + "link",
        "/ho" + "me/",
    ]
    targets = [
        SKILL_ROOT / "SKILL.md",
        SKILL_ROOT / "references" / "flow-agent-spec.json",
        SKILL_ROOT / "references" / "flow-agent-playbooks.md",
        SKILL_ROOT / "scripts" / "route_flow_request.py",
        SKILL_ROOT / "tests" / "test_route_flow_request.py",
    ]
    hits: list[str] = []
    for path in targets:
        text = path.read_text(encoding="utf-8").lower()
        for token in forbidden:
            if token in text:
                hits.append(f"{path.name}: contains {token!r}")
    assert hits == [], "\n".join(hits)
