# Flow Music Routing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route music generation through Google Flow Music first, Gemini web second, with no metered music fallback, while keeping image/video on Flow first.

**Architecture:** Add a `flow_music` browser provider modeled on `gemini_web` and informed by gflow's profile/lease discipline. Use UI-first generation with a versioned recon contract for low-latency, low-risk selector resolution; reserve network-contract capture for a later hybrid mode.

**Tech Stack:** Python 3.12, Playwright persistent Chrome profiles, Click CLI, SQLite job store, pytest.

**Spec:** `docs/DESIGN-flowmusic-routing.md`

## Global Constraints

- Preserve all pre-existing uncommitted r2v behavior; do not revert `src/gemflow/providers/flow.py`, `domain.py`, `cli.py`, `mcp_server.py`, or `tests/test_flow.py` changes.
- No tokens, cookies, Authorization headers, account emails, or real user IDs in repo, tests, logs, sidecars, or recon output.
- `music` has no metered fallback. `image`/`video` metered AI Studio fallback remains unchanged.
- Selector identity order: role + accessible name, stable aria/data attrs, CSS; coordinates only diagnostic.
- Live generation tests stay `pytest.mark.live` and are never run in the default suite.

## Review Focus

- A prompt that looks like an error/quota phrase must not be misclassified unless it appears in app UI state, not the user input.
- A/B variants: both already-generated clips should download without extra generation.
- Profile collision: Flow Music must not share Gemini web locks/profiles.
- UI drift must stop instead of clicking uncertain controls or falling through silently.
- Token/schema capture must redact secrets even if network payloads contain them.

---

### Task 1: Routing contract for `flow_music`

**Files:**
- Modify: `src/gemflow/config.py`
- Modify: `src/gemflow/service.py`
- Modify: `src/gemflow/cli.py`
- Modify: `src/gemflow/mcp_server.py`
- Test: `tests/test_flowmusic.py`, `tests/test_lyria.py`, `tests/test_router.py`

**Interfaces:**
- Produces: provider key `flow_music`; default music order `["flow_music", "gemini_web"]`; no `metered["music"]` default.

- [ ] **Step 1: Write failing tests** covering default order, route planning, CLI/MCP acceptance of `--via flow_music`, and music ending held after Gemini quota exhaustion.
- [ ] **Step 2:** Run focused tests and verify missing provider/config behavior fails.
- [ ] **Step 3:** Implement config/service/CLI/MCP surface with a placeholder provider registry entry only after provider exists in Task 2; use a minimal stub import boundary that keeps tests honest.
- [ ] **Step 4:** Run focused tests green.
- [ ] **Step 5:** Commit routing surface.

### Task 2: Flow Music state classification and browser profile foundation

**Files:**
- Create: `src/gemflow/providers/flow_music/__init__.py`
- Create: `src/gemflow/providers/flow_music/browser.py`
- Create: `src/gemflow/providers/flow_music/selectors.toml`
- Create: `src/gemflow/providers/flow_music/state.py`
- Test: `tests/test_flowmusic_state.py`

**Interfaces:**
- Produces: `profile_dir(account)`, `profile_lock(account, wait_s)`, `launch(pw, account, headless=False)`, `config()`, `classify(text,url,now)`.

- [ ] **Step 1:** Write failing tests for quota/auth/blocked/refusal/error/capacity classification and profile path/lock separation from Gemini.
- [ ] **Step 2:** Verify tests fail for missing module/behavior.
- [ ] **Step 3:** Implement browser/profile helpers by adapting `gemini_web/browser.py` with separate `profiles-flowmusic` and lock/pace names.
- [ ] **Step 4:** Implement `selectors.toml` baseline and state classifier.
- [ ] **Step 5:** Run tests green and commit.

### Task 3: Recon contract capture and validation

**Files:**
- Create: `src/gemflow/providers/flow_music/contract.py`
- Create: `src/gemflow/providers/flow_music/recon.py`
- Test: `tests/test_flowmusic_contract.py`

**Interfaces:**
- Consumes: `config()` from Task 2.
- Produces: `ContractStore.load_or_stale(build_id, locale, viewport)`, `redact_schema(value)`, `validate_page_contract(page)`.

- [ ] **Step 1:** Write failing tests for cache-key mismatch, required-action validation, bbox metadata being non-authoritative, and token/cookie/email redaction.
- [ ] **Step 2:** Verify failure.
- [ ] **Step 3:** Implement contract schema/storage/redaction and DOM recon helpers. Do not store auth headers or network values; store only methods/path templates/key trees.
- [ ] **Step 4:** Run tests green and commit.

### Task 4: Flow Music UI generation provider

**Files:**
- Create: `src/gemflow/providers/flow_music/driver.py`
- Test: `tests/test_flowmusic_driver.py`

**Interfaces:**
- Consumes: browser/state/contract interfaces from Tasks 2-3.
- Produces: `FlowMusicProvider.name == "flow_music"`, `billing == "subscription"`, `unsupported_reason(req)`, `generate(req, account, out_dir)`.

- [ ] **Step 1:** Write failing tests using fake page objects for unsupported refs/model, prompt augmentation for `--clip`, success with two downloaded variants, out-of-credits classification, and UI drift fail-closed behavior.
- [ ] **Step 2:** Verify failure.
- [ ] **Step 3:** Implement UI-first provider: profile lock/pacing, contract validation, create/open session, prompt input, submit, await completion, download MP3 variants, validate extensions.
- [ ] **Step 4:** Run focused tests green.
- [ ] **Step 5:** Run full non-live suite and commit.

### Task 5: Auth/recon commands, docs, and integration cleanup

**Files:**
- Modify: `src/gemflow/cli.py`
- Modify: `src/gemflow/providers/gemini_web/auth.py` only if shared helpers are unavoidable
- Create/Modify: `src/gemflow/providers/flow_music/auth.py`
- Modify: `README.md`, `docs/DESIGN-flowmusic-routing.md`
- Test: `tests/test_flowmusic_cli.py`, `tests/test_no_personal_data.py` if needed

**Interfaces:**
- Produces: `gemflow auth login|import|status --surface flow_music`; `gemflow flowmusic recon|doctor`.

- [ ] **Step 1:** Write failing CLI tests for surface option, recon command wiring, and routes output/docs-facing expectations.
- [ ] **Step 2:** Verify failure.
- [ ] **Step 3:** Implement auth import/login/status and recon/doctor commands without printing emails by default; update README usage/routing.
- [ ] **Step 4:** Run full suite green.
- [ ] **Step 5:** Commit and run final whole-branch review package.
