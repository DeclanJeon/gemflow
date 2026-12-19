---
name: flow-agent
description: Use when working with flow.google.com, Google Flow Agent, video preproduction to production pipelines, preproduction or series-consistent reference images, 2K or multi-variation images, 60-second multi-shot videos, or Flow project Memory and mode settings.
---

# Google Flow Agent

## Overview

Google Flow Agent (`flow.google.com`) is the default surface for video production, preproduction→production, and preproduction/series/2K/batch images. Simple single standalone images use `gemini.google.com/agent` (`gemflow image`). Contract: [flow-agent-spec.json](references/flow-agent-spec.json).

## When to Use

- Video preproduction → production needing both reference images and video clips.
- Video preproduction images (even when video production happens outside Flow), series/character consistency images, batch variations (`x2~x4`), `2K` resolution, thinking-level control, or special aspect ratios (`21:9`, etc.).
- Video generation requests (default video surface is **Flow Agent**, not `/` direct commands).
- Multi-shot videos up to 60 seconds, narration, Lyria BGM, or motion graphics (`심층적 사고`).
- Targeted shot/media edits or Flow project Memory/Avatar setup.

**When NOT to Use:**
- Simple **single** standalone still images (`count=1`, standard ratio, no preprod/series/2K/thinking) → use `gemflow image` (`gemini.google.com/agent`).
- Standalone music/stems → use `gemflow music` / `gemflow music-stems`.
- Exact start+end frame interpolation (`/animate`) or exact `veo-lite`/`omni` slider pinning → use Flow `/` direct commands.

## Mandatory Routing Check

Before choosing a surface or mode, run the deterministic router from this skill's directory (dynamic account resolution — never hardcode profiles):

```bash
python3 scripts/route_flow_request.py --task image --preprod --json
python3 scripts/route_flow_request.py --scope preprod_to_prod --needs-images --needs-video --json
python3 scripts/route_flow_request.py --task image --json
```

## Quick Decision Matrix

| Request | Surface | Mode / Command |
|---|---|---|
| Video preprod → prod (images + video) | **Flow Agent** (both) | Memory → `표준` images → `@` → video |
| Preprod / series / `2K` / batch / special-ratio images | **Flow Agent** | Memory → `표준` (`Nano Banana 3`) |
| Simple **single** standalone image (`count=1`) | `gemini_web` | `gemflow image` (`gemini.google.com/agent`) |
| Video (single/short/edit) | **Flow Agent** | `표준` (Gemini Hydrogen) |
| Video (multi-shot ≤60s, narration, BGM, research) | **Flow Agent** | `심층적 사고` (Gemini Neon) |
| Exact start+end frame / exact model+seconds | **Flow Direct** | `/animate` or `/video` |
| Standalone music | `gemini_web` / `flow_music` | `gemflow music` |

## Hard Guardrails

1. **Dynamic Active-Subscription Account Only**: Never hardcode personal account names. Resolve the profile dynamically via `--account`, `FLOW_AGENT_ACCOUNT`/`GEMFLOW_ACCOUNT`, `~/.config/gemflow/flow-agent.local.json`, or `~/.config/gemflow/accounts.toml` (`accounts[0]`). Reject unregistered or locally disabled/unsubscribed profiles.
2. **Pre-flight Settings Check**:
   - `일반 > 새 Flow 에이전트 사용`: must be **ON**.
   - `일반 > 무음 동영상 반환`: if the video needs dialogue, narration, SFX, or BGM, verify this switch is **OFF** (it may default to ON and strip audio).
   - `에이전트 > 생성하기 전에 확인`: keep **`항상`** by default to prevent accidental credit drain; avoid deprecated `Nano Banana Pro` (sunsets 2026-12-22, use `Nano Banana 3`).
3. **UI & Lock Hygiene**: Dismiss `@` media overlays with `Escape` (not `Backspace`). Respect `~/.local/state/gemflow/locks/gemini-{account}.lock` and never `pkill` an active Chrome session.

## References

- Machine-readable contract: [flow-agent-spec.json](references/flow-agent-spec.json)
- Step-by-step operational playbooks: [flow-agent-playbooks.md](references/flow-agent-playbooks.md)
