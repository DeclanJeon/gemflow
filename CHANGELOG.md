# Changelog

## 0.3.0 — 2026-12-10
- `gemflow extract <image|media UUID> [--layers N] [--prompt …]`: Flow's Nano Banana 3 **Image Extract** tool — background plate +
  transparent layer PNGs (+ stacked preview, `layers.json` with media ids and alpha report). Drives the tool's in-page
  `flow-sdk` (`Flow.generate.imageLayers`) from the gflow Chrome profile under gflow's own profile lease. MCP: `gemflow_image_extract`.
- Settings `flow_image_extract_tool`, `flow_tools_project`.

## 0.2.2 — 2026-12-09
- HTTP mode shares ONE `gflow mcp run` process for every agent session and re-exports its tools on `/gflow/mcp`
  (same 35 tool names). Restarts the upstream after a crash and after a gflow upgrade (between calls). `--no-gflow` turns it off.

## 0.2.1 — 2026-12-09
- `gemflow mcp --transport http [--host 127.0.0.1] [--port 18792]`: one shared streamable-HTTP MCP server for every agent
  session (loopback only, DNS-rebinding protection). README documents a systemd user unit.

## 0.2.0 — 2026-12-09

### Breaking
- **Account blocks are gone.** A Flow refusal (`PUBLIC_ERROR_UNUSUAL_ACTIVITY`) used to be stored as a permanent account ban
  that made gemflow skip gflow entirely. Now only that job fails (exit 10) with a wait hint; the next job tries again.
  `gemflow unblock` and the `blocked_accounts` field of `gemflow quota` / `gemflow_quota` were removed.
- **Images and video are Flow-only.** The Gemini-app fallback is no longer in the default `order` for them (music keeps it).
- Default Flow image model is `nano3` (Nano Banana 3) instead of `latest`.

### Added
- Flow image options: `--thinking`, `--project`, `--character`, `--transparent` (alpha-checked RGBA), Flow media UUID refs,
  per-model reference caps (Nano Banana 3: 14), `gemflow upscale` (2k/4k), `meta.media_ids` in the sidecar.
- Flow stability: one automatic headed retry on UI selector drift, per-account submit gap (`flow_submit_gap_s`),
  Nano Banana Pro deprecation warning.
- `gemflow make` / `gemflow studio`: NotebookLM comic, audio, video, slides, infographic, report, quiz, flashcards, mind map,
  data table from one sentence; resumable; local grayscale PDF for black-and-white comics. MCP: `gemflow_make`,
  `gemflow_studio_job`, `gemflow_studio_list`.
- `gemflow parallax plan|build`: Flow transparent layers → WebP → scroll-driven 2.5D site. MCP: `gemflow_parallax_plan|build|status`.
- `pillow` dependency; `gemflow doctor` reports `nlm` and `pdftoppm`.

## 0.1.0
- Initial release: Flow Music, Gemini web and Flow routing with an approval-gated AI Studio fallback.
