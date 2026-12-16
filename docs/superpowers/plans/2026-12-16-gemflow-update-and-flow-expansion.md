# gemflow Self-Update & Google Flow Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `gemflow update` (GitHub self-update + optional `gflow` sync + `mcp-gemflow.service` restart) and expose `flow.google.com`'s new `gflow-cli 0.119.0` capabilities natively across `gemflow` CLI and MCP, followed by a read-only `flow.google.com` web recon.

**Architecture:** Isolate self-updating in `src/gemflow/self_update.py` and the extended Flow operations in `src/gemflow/flow_ops.py` so `providers/flow.py` and `service.py` stay focused. Wire thin CLI commands in `src/gemflow/cli.py` and MCP tools in `src/gemflow/mcp_server.py`.

**Tech Stack:** Python 3.12, Click, httpx, MCPServer, pytest, `gflow-cli>=0.119.0`.

**Spec:** `docs/superpowers/specs/2026-12-16-gemflow-update-and-flow-expansion-design.md`

## Global Constraints
- Never modify or discard the 7 pre-existing uncommitted files unless strictly required (none of them need modification for Phases 1–2).
- Never spend Flow Veo credits or paid API quota in tests.
- All new `gflow` CLI invocations must use `--json`, `gflow_bin.resolve(settings)`, `gflow_env()`, and `providers.flow.classify`.
- All new `gflow` commands must be covered by `providers/flow.py:CONTRACT`.

## Review Focus
- `gemflow update` on a dirty editable git repo must refuse cleanly without running `git pull`.
- `gemflow update` when GitHub has no releases (404 on `/releases/latest`) must fall back to `main` cleanly.
- `gemflow update` must not restart `mcp-gemflow.service` if the service is inactive or if nothing was updated (unless `--restart` is forced).
- `FlowOps` must fail cleanly with structured `{"status": "failed", ...}` when no accounts are configured, when local input files are missing, or when `gflow` returns non-zero JSON error.
- `FlowOps` must serialize mutating Flow calls through `job_gate` so concurrent calls do not collide on browser profiles.

---

### Task 1: `SelfUpdater` (`src/gemflow/self_update.py`) + Unit Tests

**Files:**
- Create: `src/gemflow/self_update.py`
- Create: `tests/test_self_update.py`

**Interfaces:**
- Produces: `SelfUpdater(settings, store, http=None, runner=subprocess_runner, repo_dir=None, gflow_updater=None)` with `.detect_mode()`, `.check(ref=None) -> dict`, `.run(check_only=False, with_gflow=True, restart_mcp=True, ref=None) -> dict`

- [ ] **Step 1: Write failing tests in `tests/test_self_update.py`** covering:
  - `detect_mode()` for editable git checkout vs `uv-tool`
  - `check()` with GitHub release vs 404 fallback to `main` commit
  - `run()` in `editable-git` mode: dirty worktree refuses (`result == "dirty-worktree"`), already up-to-date (`result == "up-to-date"`), clean fast-forward pull + `uv pip install -e .` (`result == "updated"`)
  - `run()` in `uv-tool` mode: installs latest release tag or `main` via `uv tool install --force git+https://github.com/DeclanJeon/gemflow.git@<ref>`
  - `with_gflow=True` invokes `gflow_updater.run()` and attaches result
  - `restart_mcp=True` restarts `mcp-gemflow.service` only when active and updated
- [ ] **Step 2: Run `uv run pytest tests/test_self_update.py -v`** -> verify FAIL
- [ ] **Step 3: Implement `src/gemflow/self_update.py`**
- [ ] **Step 4: Run `uv run pytest tests/test_self_update.py -v`** -> verify PASS

---

### Task 2: Wire `gemflow update` CLI Command

**Files:**
- Modify: `src/gemflow/cli.py`
- Modify: `tests/test_self_update.py`

- [ ] **Step 1: Add CLI tests for `gemflow update --check --json` and `gemflow update --no-gflow --json`**
- [ ] **Step 2: Add `@main.command("update")` in `src/gemflow/cli.py`** with `--check`, `--with-gflow/--no-gflow`, `--restart/--no-restart`, `--ref`, `--json`
- [ ] **Step 3: Run `uv run pytest tests/test_self_update.py -v`** -> verify PASS

---

### Task 3: `FlowOps` (`src/gemflow/flow_ops.py`) + `CONTRACT` Updates + Unit Tests

**Files:**
- Create: `src/gemflow/flow_ops.py`
- Modify: `src/gemflow/providers/flow.py` (`CONTRACT`)
- Create: `tests/test_flow_ops.py`

**Interfaces:**
- Produces: `FlowOps(settings, runner=subprocess_runner, use_gate=True)` with:
  - `image_svg(prompt, *, image=None, refs=(), aspect=None, embed=False, project=None, account=None, out_dir=None) -> dict`
  - `image_layers(source, *, prompt=None, project=None, account=None, out_dir=None) -> dict`
  - `image_upload(path, *, project=None, account=None) -> dict`
  - `video_edit(source, prompt, *, refs=(), model="omni-1.2", aspect=None, resolution=None, count=1, max_credits=None, project=None, account=None, out_dir=None, out_file=None) -> dict`
  - `video_extend(source, prompt, *, duration=None, refs=(), max_credits=None, project=None, account=None) -> dict`
  - `video_upscale(media_id, *, scale=None, project=None, account=None, out_dir=None) -> dict`
  - `character_create(project, name, *, face_prompt=None, image=None, body_image=None, body_prompt=None, voice=None, personality=None, model="nano2", format_prompt=False, account=None) -> dict`
  - `character_list(project, *, account=None) -> dict`
  - `character_show(project, *, char_id=None, name=None, account=None) -> dict`
  - `character_rm(project, *, char_id=None, name=None, account=None) -> dict`
  - `character_voices() -> dict`
  - `voice_tts(text, out_file, *, provider="edge", voice=None, rate="+0%", pitch="+0Hz") -> dict`
  - `scene_create(project, clip_refs, *, out_file=None, force=False, account=None) -> dict`
  - `scene_show(project, scene_id, *, account=None) -> dict`
  - `instructions_list(project, *, account=None) -> dict`
  - `instructions_add(project, title, text, *, refs=(), disabled=False, account=None) -> dict`
  - `instructions_enable(project, *, title=None, card_id=None, account=None) -> dict`
  - `instructions_disable(project, *, title=None, card_id=None, account=None) -> dict`
  - `instructions_rm(project, *, title=None, card_id=None, account=None) -> dict`
  - `instructions_toggle_mode(project, *, on: bool, account=None) -> dict`
  - `credits(*, account=None) -> dict`

- [ ] **Step 1: Write failing tests in `tests/test_flow_ops.py`** covering argv building, JSON success parsing, error classification, missing accounts, missing local files, and `CONTRACT` entries.
- [ ] **Step 2: Run `uv run pytest tests/test_flow_ops.py -v`** -> verify FAIL
- [ ] **Step 3: Implement `src/gemflow/flow_ops.py` and update `CONTRACT` in `src/gemflow/providers/flow.py`**
- [ ] **Step 4: Run `uv run pytest tests/test_flow_ops.py tests/test_updater.py -v`** -> verify PASS

---

### Task 4: Wire Flow Expansion into `cli.py` and `mcp_server.py`

**Files:**
- Modify: `src/gemflow/cli.py`
- Modify: `src/gemflow/mcp_server.py`
- Modify: `tests/test_flow_ops.py`

- [ ] **Step 1: Add CLI and MCP smoke tests in `tests/test_flow_ops.py`**
- [ ] **Step 2: Add CLI commands/groups in `src/gemflow/cli.py`**:
  - `image-svg`, `image-layers`, `image-upload`
  - `video-edit`, `video-extend`, `video-upscale`
  - `character` (`create`, `list`, `show`, `rm`, `voices`)
  - `voice-tts`
  - `scene` (`create`, `show`)
  - `instructions` (`list`, `add`, `enable`, `disable`, `rm`, `toggle-mode`)
  - `credits`
- [ ] **Step 3: Add MCP tools in `src/gemflow/mcp_server.py`**:
  - `gemflow_image_svg`, `gemflow_image_layers`, `gemflow_image_upload`
  - `gemflow_video_edit`, `gemflow_video_extend`, `gemflow_video_upscale`
  - `gemflow_character`, `gemflow_voice_tts`, `gemflow_scene`, `gemflow_instructions`, `gemflow_credits`
- [ ] **Step 4: Run full test suite `uv run pytest -q`** -> verify all tests pass

---

### Task 5: Live Read-Only Recon of `flow.google.com` & Verification

- [x] **Step 1: Run `gemflow update --check --json` and `gemflow updater run`** (verify real `CONTRACT` check against installed `gflow 0.119.0`!)
- [x] **Step 2: Run read-only recon on `flow.google.com`** to inspect available Flow Tools/applets and report any web-only capabilities not yet in `gflow-cli` (results in `docs/FLOW-TOOLS-RECON-2026-12-16.md`).
- [x] **Step 3: Restart `mcp-gemflow.service` if needed and verify live MCP tool list.**

---

### Task 6: Generic Flow Tools Applet Client (`src/gemflow/flow_tools.py`)

**Files:**
- Create: `src/gemflow/flow_tools.py`
- Create: `tests/test_flow_tools.py`
- Modify: `src/gemflow/cli.py` (`flow-tool list`, `flow-tool run`)
- Modify: `src/gemflow/mcp_server.py` (`gemflow_flow_tool`)

- [x] **Step 1: Implement catalog of 13 Flow Tools (12 recon tools + Image Extract), `resolve_tool` / `resolve_op`.**
- [x] **Step 2: Implement `FlowToolSession` + `PlaywrightToolApplet` (flow-sdk `Flow.generate.*`, upload, media download).**
- [x] **Step 3: Implement `build_options`, `save_outputs`, `run_generate` pure logic and tests.**
- [x] **Step 4: Wire `flow-tool list` / `flow-tool run` CLI and `gemflow_flow_tool` MCP tool; full test suite passes.**
- [x] **Step 5: Live zero-cost smoke test (`--op text`) on `image-extract` and `image-editor` applets succeeded; MCP server exposes `gemflow_flow_tool`.**
