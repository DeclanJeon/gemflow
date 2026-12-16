# gemflow Self-Update & Google Flow Expansion Design

**Date:** 2026-12-16
**Status:** Approved (Approach A — Hybrid)

## 1. Intent & Why

Users want two capabilities in `gemflow`:
1. **`gemflow update`**: Update `gemflow` itself from GitHub (`DeclanJeon/gemflow`) with a single command, optionally syncing the bundled `gflow-cli` and restarting the shared `mcp-gemflow.service`.
2. **Full `flow.google.com` feature coverage**: Expose the newly added `flow.google.com` features directly through `gemflow` (CLI, MCP, and multi-account profile resolution), rather than only image `t2i/i2i/upscale/extract` and video `t2v/i2v/r2v`.

## 2. Goals, Non-Goals, Anti-Goals

### Goals
- `gemflow update` works cleanly for both:
  - **Editable git checkout** (`git fetch`/`git pull --ff-only` + `uv pip install -e .`, refusing when working tree is dirty).
  - **Standard `uv tool` install** (GitHub latest non-prerelease Release tag, falling back to `main` when no releases exist).
- Optional `--check` (read-only), `--with-gflow/--no-gflow` (default on), `--restart/--no-restart` (restarts `mcp-gemflow.service` only if active and updated), and `--ref <tag|branch>`.
- Native `gemflow` CLI + MCP + multi-account support for `flow.google.com` features available via `gflow-cli 0.119.0`:
  - **Image**: `image svg`, `image layers`, `image upload`
  - **Video**: `video edit`, `video extend`, `video upscale`
  - **Character / Voice**: `character` (`create`, `list`, `show`, `rm`, `voices`), `voice tts`
  - **Scene / Instructions / Credits**: `scene` (`create`, `show`), `instructions` (`list`, `add`, `enable`, `disable`, `rm`, `toggle-mode`), `credits`
- Register the new `gflow` CLI contracts in `providers/flow.py:CONTRACT` so `gemflow updater` continues to verify and roll back breaking `gflow-cli` releases.
- Follow up with a read-only recon of `flow.google.com` to identify any web-only Flow Tools/applets not yet in `gflow-cli` and expose them via a generalized `flow-sdk` applet client.

### Non-Goals
- Do not touch or revert the 7 existing uncommitted files in the working tree.
- Do not spend Veo credits or paid API quota during automated tests or recon.
- Do not duplicate `gflow-cli` browser automation for features `gflow-cli` already drives reliably.

### Anti-Goals
- `gemflow update` must never discard or overwrite uncommitted local changes.
- Updating must never silently break `mcp-gemflow.service` or leave concurrent updates racing (protected by file lock).

## 3. Approaches Considered

- **Approach A (Selected — Hybrid):** Wrap `gflow-cli 0.119.0`'s verified `flow.google.com` commands in a dedicated `gemflow.flow_ops` module (reusing `gflow_bin`, `gflow_env`, `classify`, `job_gate`, and multi-account profile resolution), register them in `CONTRACT`, and use direct browser/SDK drivers only for `flow.google.com` web-only features not in `gflow-cli`.
  - *Tradeoff:* Lowest maintenance cost when Flow UI/RPC changes, immediate multi-account/CLI/MCP parity.
- **Approach B (Rejected — All-Playwright in `gemflow`):** Drive all `flow.google.com` features directly from `gemflow`'s own Playwright code without `gflow-cli`.
  - *Tradeoff:* Full control, but duplicates `gflow-cli` and creates high DOM/RPC maintenance burden.

## 4. Architecture & Module Boundaries

1. **`src/gemflow/self_update.py`** — `SelfUpdater` class:
   - Detects install mode (`editable-git` vs `uv-tool`).
   - Checks GitHub (`DeclanJeon/gemflow`) latest release tag or `main` commit SHA.
   - Executes safe update under `self-updater.lock`.
   - Optionally delegates to `Updater.run()` for `gflow-cli` and restarts `mcp-gemflow.service` if active.
2. **`src/gemflow/flow_ops.py`** — `FlowOps` class:
   - Executes `gflow` subcommands via `runner`, parses `--json` output, classifies failures via `providers.flow.classify`, resolves `account -> gflow_profile`, and serializes mutating/browser calls under `job_gate`.
   - Clean methods for `image_svg`, `image_layers`, `image_upload`, `video_edit`, `video_extend`, `video_upscale`, `character_*`, `voice_tts`, `scene_*`, `instructions_*`, `credits`.
3. **`src/gemflow/providers/flow.py`** — Add new `gflow` commands to `CONTRACT`.
4. **`src/gemflow/cli.py`** — Add `update`, `image-svg`, `image-layers`, `image-upload`, `video-edit`, `video-extend`, `video-upscale`, `character` group, `voice-tts`, `scene` group, `instructions` group, `credits`.
5. **`src/gemflow/mcp_server.py`** — Add corresponding `gemflow_*` MCP tools.
6. **Phase 3 (Recon & Web-only expansion)** — Read-only recon on `flow.google.com` Tools/applets and Flow Music surfaces; generalize `extract.py`'s `AppletSession` for any newly discovered web-only tools.
