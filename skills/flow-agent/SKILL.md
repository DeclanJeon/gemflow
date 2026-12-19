---
name: flow-agent
description: Use when working with flow.google.com, Google Flow Agent, video preproduction to production pipelines, 60-second multi-shot videos, Flow project Memory or mode settings, or generating both reference images and videos for a video project.
---

# Google Flow Agent

## Overview

Google Flow Agent (`flow.google.com`) is the default surface for video production and unified video preproduction→production (reference images + video clips in one Flow project). Canonical machine-readable contract: [flow-agent-spec.json](references/flow-agent-spec.json).

## When to Use

- Video preproduction → production needing both reference images (character, location, props) and video clips.
- Video generation requests (default video surface is **Flow Agent**, not `/` direct commands).
- Multi-shot videos up to 60 seconds, narration, Lyria BGM, or motion graphics (`심층적 사고`).
- Targeted shot/media edits, batch variations, or Flow project Memory/Avatar setup.

**When NOT to Use:**
- Standalone still images unrelated to video → use `gemflow image` (`gemini.google.com/agent`).
- Standalone music/stems → use `gemflow music` / `gemflow music-stems`.
- Exact start+end frame interpolation (`/animate`) or exact `veo-lite`/`omni` slider pinning → use Flow `/` direct commands.

## Mandatory Routing Check

Before choosing a surface, account, or mode, run the deterministic router from this skill's directory (it resolves the active account dynamically — never hardcode personal profiles):

```bash
python3 scripts/route_flow_request.py --scope preprod_to_prod --needs-images --needs-video --json
python3 scripts/route_flow_request.py --task video --narration --duration 45 --json
```

## Quick Decision Matrix

| Request | Surface | Mode / Command |
|---|---|---|
| Video preprod → prod (images + video) | **Flow Agent** (both) | Memory → `표준` images → `@` → video |
| Video (single/short/edit) | **Flow Agent** | `표준` (Gemini Hydrogen) |
| Video (multi-shot ≤60s, narration, BGM, research) | **Flow Agent** | `심층적 사고` (Gemini Neon) |
| Exact start+end frame / exact model+seconds | **Flow Direct** | `/animate` or `/video` |
| Standalone image / music | `gemini_web` / `flow_music` | `gemflow image` / `gemflow music` |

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
