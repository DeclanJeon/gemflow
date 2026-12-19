---
name: flow-agent
description: Use when working with flow.google.com, Google Flow Agent, video preproduction to production pipelines, preproduction or series-consistent reference images, 2K or multi-variation images, 60-second multi-shot videos, or Flow project Memory and mode settings.
---

# Google Flow Agent

## Overview

Flow Agent (`flow.google.com`) is the default surface for video production, preproduction→production, and preproduction/series/2K/batch images. Simple single images use `gemini.google.com/agent` (`gemflow image`). Spec: [flow-agent-spec.json](references/flow-agent-spec.json).

## When to Use

- Video preproduction → production (reference images + video clips).
- Preproduction images (even if video production is external), series/character consistency, `x2~x4` batches, `2K`, thinking level, or special aspect ratios (`21:9`, etc.).
- Default video generation, multi-shot ≤60s with narration/Lyria BGM (`심층적 사고`), targeted edits, or Memory/Avatar setup.

**When NOT to Use:**
- Simple **single** standalone image (`count=1`, standard ratio) → `gemflow image`.
- Standalone music/stems → `gemflow music` / `gemflow music-stems`.
- Exact start+end frame (`/animate`) or exact `veo-lite`/`omni` slider → Flow `/` direct commands.

## Mandatory Routing Check

Run the router from this skill's directory before choosing surface, project, or mode:

```bash
python3 scripts/route_flow_request.py --init-project my-series --workspace . --json
python3 scripts/route_flow_request.py --task image --preprod --project my-series --json
python3 scripts/route_flow_request.py --scope preprod_to_prod --needs-images --needs-video --project my-series --json
python3 scripts/route_flow_request.py --task image --json
```

## Quick Decision Matrix

| Request | Surface | Mode / Command |
|---|---|---|
| Video preprod → prod | **Flow Agent** (both) | Memory → `표준` images → `@` → video |
| Preprod / series / `2K` / batch / special ratio | **Flow Agent** | Memory → `표준` (`Nano Banana 3`) |
| Simple **single** image (`count=1`) | `gemini_web` | `gemflow image` |
| Video (single/short/edit) | **Flow Agent** | `표준` (Gemini Hydrogen) |
| Video (multi-shot ≤60s, narration, BGM, research) | **Flow Agent** | `심층적 사고` (Gemini Neon) |
| Exact start+end frame / model+seconds | **Flow Direct** | `/animate` or `/video` |
| Standalone music | `gemini_web` / `flow_music` | `gemflow music` |

## Hard Guardrails

1. **Dynamic Account Only**: Never hardcode profiles. Resolve via `--account`, `FLOW_AGENT_ACCOUNT`/`GEMFLOW_ACCOUNT`, `~/.config/gemflow/flow-agent.local.json`, or `~/.config/gemflow/accounts.toml`. Reject unregistered/disabled accounts.
2. **Project Isolation**: Memory and `@` libraries are project-scoped. Isolate preprod/series/multi-shot with `--project <slug>` or `.flow-project.json` (`flow-projects-{account}.json`). Never use shared `default`; verify UUID + title match on reopen.
3. **Pre-flight Settings**: Keep `일반 > 새 Flow 에이전트 사용` **ON**, `에이전트 > 생성하기 전에 확인` **`항상`**, and avoid `Nano Banana Pro` (sunsets 2026-12-22). For dialogue/narration/BGM, verify `일반 > 무음 동영상 반환` is **OFF**.
4. **UI & Lock**: Close `@` overlays with `Escape`. Respect `~/.local/state/gemflow/locks/gemini-{account}.lock`; never `pkill` active Chrome.

## References

- [flow-agent-spec.json](references/flow-agent-spec.json) · [flow-agent-playbooks.md](references/flow-agent-playbooks.md)
