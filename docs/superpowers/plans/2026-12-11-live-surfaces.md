# Live Surfaces Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** v0.4.0의 fail-closed 표면을 공식 Stitch API, opt-in LLM judge, 계약 기반 Pomelli/Flow Music 실행 경로로 보강한다.

**Architecture:** Stitch는 공식 MCP HTTP 클라이언트로 연결하고 judge는 google-genai Interactions API를 사용한다. 공식 API가 없는 Pomelli/Flow Music은 기존 Playwright persistent profile과 role+accessible-name 계약을 재사용한다.

**Tech Stack:** Python 3.12, pytest, google-genai, MCP Python client, Playwright.

**Spec:** `docs/DESIGN-live-surfaces.md`

## Global Constraints

- 비밀값·이메일·쿠키를 저장소에 커밋하지 않는다.
- dry-run/plan/validate는 외부 생성을 하지 않는다.
- UI 자동화는 계약 mismatch에서 클릭하지 않는다.
- 실제 외부 생성 live validation은 별도 사용자 승인 후에만 한다.
- TDD: production code 전에 failing test를 작성하고 실패를 확인한다.

## Review Focus

- API/MCP 응답이 structuredContent가 아니라 JSON text일 때도 파싱되어야 한다.
- judge 입력 파일이 크거나 지원하지 않는 MIME이면 조용히 실패하면 안 된다.
- Stitch 생성 타임아웃은 중복 생성을 유발할 수 있으므로 자동 retry를 금지한다.
- Pomelli/Flow Music의 버튼 텍스트가 locale/build에 따라 달라지면 클릭하지 않아야 한다.
- 명시 `--judge`/`--execute` 없이 외부 호출이 발생하면 안 된다.

---

### Task 1: Gemini multimodal judge

**Files:**
- Create: `src/gemflow/judge.py`
- Modify: `src/gemflow/evaluate.py`, `src/gemflow/cli.py`, `src/gemflow/mcp_server.py`
- Test: `tests/test_judge.py`, `tests/test_evaluate.py`, CLI/MCP tests

**Interfaces:**
- Produces: `GeminiJudge.judge(case, files, evidence) -> dict`, `JudgeConfig.from_mapping(data)`
- Consumes: existing `EvalCase`, `Evidence`

- [ ] Write failing tests for judge disabled, structured output parsing, score failure, missing API key, oversized media skip.
- [ ] Run focused tests and verify failures.
- [ ] Implement `JudgeConfig`, `GeminiJudge`, and runner integration.
- [ ] Add `--judge`/`--judge-model` CLI and MCP arguments.
- [ ] Run focused tests, then full suite.
- [ ] Commit.

### Task 2: Stitch official MCP client

**Files:**
- Create: `src/gemflow/stitch.py`
- Modify: `src/gemflow/cli.py`, `src/gemflow/mcp_server.py`, `src/gemflow/surface_adapters.py`
- Test: `tests/test_stitch.py`, CLI/MCP tests

**Interfaces:**
- Produces: `StitchClient.call_tool(name,args)`, `create_project`, `generate_screen`, `get_screen`, artifact saving helpers.

- [ ] Write failing tests for auth headers, result parsing, project ID normalization, artifact extraction, no retry after generate timeout.
- [ ] Run focused tests and verify failures.
- [ ] Implement direct Streamable HTTP MCP client.
- [ ] Add CLI/MCP surfaces and adapter integration.
- [ ] Run focused tests, then full suite.
- [ ] Commit.

### Task 3: Pomelli campaign surface

**Files:**
- Create: `src/gemflow/pomelli.py`
- Modify: `src/gemflow/cli.py`, `src/gemflow/mcp_server.py`, `src/gemflow/surface_adapters.py`
- Test: `tests/test_pomelli.py`

**Interfaces:**
- Produces: `PomelliCampaignRequest`, `plan_campaign`, `run_campaign` returning Outcome-like dictionaries.

- [ ] Write failing tests for dry-run, missing execute, invalid brief, contract missing, share/export blocked actions.
- [ ] Implement browser contract validation and brief submission behind `--execute`.
- [ ] Add CLI/MCP surfaces.
- [ ] Run tests and commit.

### Task 4: Flow Music operation execution contracts

**Files:**
- Modify: `src/gemflow/providers/flow_music/provider.py`, `src/gemflow/providers/flow_music/selectors.toml`, `src/gemflow/music_ops.py`
- Test: `tests/test_flowmusic_ops.py`, CLI tests

**Interfaces:**
- Consumes: `MusicOpRequest`
- Produces: operation dispatcher helpers returning `Outcome`.

- [ ] Write failing tests for target validation, disabled execute, contract-gated actions, operation-specific required controls.
- [ ] Recon existing UI without generation; persist only redacted role/name contract data.
- [ ] Implement safest operations first (`stems`, `music_video`) and leave unsupported operations fail-closed until contract is complete.
- [ ] Run tests and commit.

### Task 5: docs, release metadata, final verification

**Files:**
- Modify: `README.md`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`, `docs/GUIDE.md`

- [ ] Document opt-in judge, Stitch credentials, Pomelli/Flow Music approval boundaries.
- [ ] Run `uv run pytest -q`, compileall, diff check, CLI dry-run smokes.
- [ ] Commit, merge only after user approval, then push only after user approval.
