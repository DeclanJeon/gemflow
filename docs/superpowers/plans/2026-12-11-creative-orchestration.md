# Creative Orchestration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add deterministic eval, campaign/site orchestration, and fail-closed Flow Music advanced-operation surfaces without bypassing gemflow's routing, approval, or UI-contract rules.

**Architecture:** Keep generation behind existing `Service.submit()` and add pure orchestration modules with injectable generators/submitters for tests. CLI and MCP are thin wrappers. Flow Music advanced work is a validated operation surface that returns fail-closed outcomes until role+accessible-name controls are learned by recon.

**Tech Stack:** Python 3.12, click, pytest, Pillow, optional ffprobe, existing gemflow Service/Router/Store.

**Spec:** `docs/DESIGN-creative-orchestration.md`

## Global Constraints

- `plan`, `validate`, `dry-run` never generate or spend.
- No path auto-approves `needs_approval`.
- No secrets, cookies, tokens, account emails, or credential-shaped values in specs/reports/logs.
- UI automation stays fail-closed: role+accessible-name contract required; no blind clicks.
- Use existing project style: small typed modules, JSON reports, Korean CLI copy.
- Do not touch the user's uncommitted `src/gemflow/providers/flow_music/selectors.toml` timeout edit in the main checkout. This worktree starts from committed `music = 420`.

## Review Focus

1. Invalid asset/section ids could become unsafe file paths — validate them as `[A-Za-z0-9_-]+`; test path-like ids are rejected.
2. ffprobe may be absent — media evaluators must return `skipped`, not fail the whole suite; test with monkeypatched missing binary.
3. A held or failed generation must stop a campaign/site build without deleting completed assets; test progress and resume.
4. HTML copy/prompts can contain markup — escape all user-controlled strings; test script injection does not render.
5. Advanced Flow Music operations could accidentally spend credits — no browser method is invoked from CLI/MCP yet; test that validation and unsupported/fail-closed outcomes happen before any driver method.

---

### Task 1: deterministic eval core

**Files:**
- Create: `src/gemflow/evaluate.py`
- Test: `tests/test_evaluate.py`

**Interfaces:**
- Consumes: `GenRequest`, `Kind` from `gemflow.domain`; `Service.submit` only through injection at CLI/MCP boundary.
- Produces:
  - `EvalSuite.from_dict(d: dict) -> EvalSuite`
  - `EvalSuite.to_dict() -> dict`
  - `load_suite(path: Path) -> EvalSuite`
  - `plan_matrix(suite: EvalSuite) -> list[dict]`
  - `evaluate_artifact(kind: str, files: list[Path], expect: dict, sidecar: dict | None = None) -> dict`
  - `run_suite(suite: EvalSuite, out_dir: Path, submitter=None, execute: bool = False, artifacts: Path | None = None) -> dict`

- [ ] **Step 1: Write failing tests**

Cover: valid/invalid suites; plan matrix has case×variant rows; dry validation does not call submitter; artifact-only evaluation passes a real generated PNG with alpha; missing extension fails; missing ffprobe is skipped; held submitter result is reported as held; `results.json` and `report.md` are written.

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_evaluate.py -q`
Expected: fail because `gemflow.evaluate` does not exist.

- [ ] **Step 3: Implement eval core**

Implement dataclasses `EvalCase`, `EvalVariant`, `EvalSuite`; strict validation; deterministic evaluators for common file metadata, image dimensions/alpha through Pillow, audio/video metadata through optional ffprobe; artifact-only and execute modes; JSON+Markdown report writers.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_evaluate.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add src/gemflow/evaluate.py tests/test_evaluate.py && git commit -m "feat(eval): deterministic generation regression harness"`

### Task 2: campaign pipeline core

**Files:**
- Create: `src/gemflow/campaign.py`
- Test: `tests/test_campaign.py`

**Interfaces:**
- Consumes: `GenRequest`; injected generator with parallax-style signature `generate(req: GenRequest) -> list[Path]`.
- Produces:
  - `CampaignSpec.from_dict(d: dict) -> CampaignSpec`
  - `plan_campaign(brief: str, channels: list[str] | None = None) -> CampaignSpec`
  - `asset_request(spec, asset) -> GenRequest`
  - `build_campaign(spec, out_dir, generate, dry_run=False) -> dict`
  - `service_generator(svc, account=None) -> Callable[[GenRequest], list[Path]]`

- [ ] **Step 1: Write failing tests**

Cover spec validation, deterministic scaffold, request conversion for image/video/music, dry-run, fake build copies artifacts and writes `progress.json`, `campaign-report.json`, `index.html`; failure stops later assets; existing completed assets are skipped on rerun.

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_campaign.py -q`
Expected: module missing.

- [ ] **Step 3: Implement campaign core**

Implement spec/model, deterministic scaffold, ordered resumable build, per-asset state, simple contact-sheet HTML, no implicit text generation.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_campaign.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add src/gemflow/campaign.py tests/test_campaign.py && git commit -m "feat(campaign): resumable marketing asset pipeline"`

### Task 3: site pipeline core

**Files:**
- Create: `src/gemflow/site.py`
- Test: `tests/test_site.py`

**Interfaces:**
- Consumes: injected generator with `generate(req: GenRequest) -> list[Path]`.
- Produces:
  - `SiteSpec.from_dict(d: dict) -> SiteSpec`
  - `plan_site(brief: str, sections: int = 4) -> SiteSpec`
  - `section_request(spec, section) -> GenRequest | None`
  - `build_site(spec, out_dir, generate, dry_run=False) -> dict`
  - `render_site_html(spec, section_assets) -> str`
  - `service_generator(svc, account=None)`

- [ ] **Step 1: Write failing tests**

Cover validation, scaffold, dry-run, fake image generation, responsive escaped HTML, `prefers-reduced-motion`, image copying into `assets/`, report/progress, skip existing assets, no generation for sections without `image_prompt`.

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_site.py -q`
Expected: module missing.

- [ ] **Step 3: Implement site core**

Implement static landing-page pipeline separate from `parallax`, with hero/cards/cta sections and deterministic CSS.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_site.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add src/gemflow/site.py tests/test_site.py && git commit -m "feat(site): static landing page orchestration pipeline"`

### Task 4: eval/campaign/site CLI and MCP surfaces

**Files:**
- Modify: `src/gemflow/cli.py`
- Modify: `src/gemflow/mcp_server.py`
- Test: `tests/test_orchestration_surfaces.py`, update `tests/test_mcp.py` if needed

**Interfaces:**
- CLI:
  - `gemflow eval validate|plan|run`
  - `gemflow campaign plan|build`
  - `gemflow site plan|build`
- MCP:
  - `gemflow_eval_validate`, `gemflow_eval_plan`, `gemflow_eval_run`
  - `gemflow_campaign_plan`, `gemflow_campaign_build`
  - `gemflow_site_plan`, `gemflow_site_build`

- [ ] **Step 1: Write failing tests**

Use CliRunner and direct MCP async calls. Assert dry-run/plan operations do not instantiate service generation; invalid JSON returns usage/error; MCP tools are listed and return structured JSON.

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_orchestration_surfaces.py -q`
Expected: unknown CLI commands / missing MCP tools.

- [ ] **Step 3: Implement CLI and MCP wrappers**

Keep wrappers thin. Real builds use `service_generator(_service())` only when execution is explicitly requested. MCP non-dry builds run in background only if simple synchronous semantics would otherwise block; prefer synchronous for these small orchestration APIs but never auto-approve.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_orchestration_surfaces.py tests/test_mcp.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add src/gemflow/cli.py src/gemflow/mcp_server.py tests/test_orchestration_surfaces.py tests/test_mcp.py && git commit -m "feat(cli,mcp): expose orchestration pipelines and eval"`

### Task 5: Flow Music advanced-operation domain and fail-closed surface

**Files:**
- Create: `src/gemflow/music_ops.py`
- Modify: `src/gemflow/providers/flow_music/driver.py`
- Modify: `src/gemflow/cli.py`
- Modify: `src/gemflow/mcp_server.py`
- Test: `tests/test_music_ops.py`

**Interfaces:**
- Produces:
  - `MusicOpRequest.from_values(operation, target, instruction='', style=None, part=None)`
  - `required_actions(req: MusicOpRequest) -> set[str]`
  - `FlowMusicProvider.operation(req: MusicOpRequest, account=None, out_dir=None) -> Outcome`
- CLI commands: `music-edit`, `music-cover`, `music-extend`, `music-stems`, `music-video`
- MCP tools: same names with `gemflow_` prefix.

- [ ] **Step 1: Write failing tests**

Cover validation per operation; required action mapping; missing contract/action returns `UiDrift` or `Unsupported` before clicks; no browser method runs for CLI validation errors; MCP tools return structured fail-closed JSON.

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_music_ops.py -q`
Expected: module/CLI/MCP missing.

- [ ] **Step 3: Implement operation surface**

Implement dataclass validation, mapping (`edit`/`cover`/`extend`: composer+submit; `stems`: `get_stems`; `music_video`: `create_video`). Add provider method that validates contract and returns `Unsupported` explaining live recon/action execution is not enabled unless the required control is present; do not click generation controls in this task. Expose CLI/MCP with `--json` and no approval bypass.

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_music_ops.py tests/test_flowmusic_driver.py tests/test_flowmusic_contract.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

`git add src/gemflow/music_ops.py src/gemflow/providers/flow_music/driver.py src/gemflow/cli.py src/gemflow/mcp_server.py tests/test_music_ops.py && git commit -m "feat(flow-music): fail-closed advanced operation surface"`

### Task 6: documentation and whole-suite verification

**Files:**
- Modify: `README.md`, `docs/GUIDE.md` if present
- Modify: `docs/DESIGN-creative-orchestration.md` only if implementation deviates
- Test: full suite

- [ ] **Step 1: Write/adjust documentation tests if project has them**

No new docs test infrastructure; use existing no-personal-data and suite checks.

- [ ] **Step 2: Update user-facing docs**

Document safe commands, dry-run defaults, artifact formats, and limitations (Pomelli/Stitch adapters not automated, LLM judge not configured, advanced Flow Music operations fail closed until recon/execution contract exists).

- [ ] **Step 3: Run whole suite**

Run: `uv run pytest -q`
Expected: all tests pass; report pre-existing warnings separately.

- [ ] **Step 4: Review diff**

Run `git status`, `git diff main...HEAD`, and scan reports/html for secrets or personal data.

- [ ] **Step 5: Commit docs**

`git add README.md docs/GUIDE.md docs/DESIGN-creative-orchestration.md docs/superpowers/plans/2026-12-11-creative-orchestration.md && git commit -m "docs: creative orchestration usage and limits"`
