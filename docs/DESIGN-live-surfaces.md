# 설계: live 표면 보강 (LLM judge · Stitch API · Pomelli/Flow Music UI)

작성 2026-12-11 · 상태: v0.5.1 계약 수정 완료, Pomelli creative 최종 완료는 서버 pending 상태로 미검증

## 결정 한 줄

**공식 API가 있는 표면은 API를 쓰고, 공식 API가 없는 표면은 role+accessible-name 계약을 통과한 UI 자동화만 연다. 모든 외부 생성·크레딧 사용은 명시 실행 옵션과 기존 승인 경계를 유지한다.**

## 배경

v0.4.0은 오케스트레이션 코어와 fail-closed 표면을 넣었다. 후속 작업의 목적은 남은 세 가지를 실제 사용 가능한 수준으로 올리는 것이다.

1. deterministic eval에 선택적 multimodal LLM judge 추가
2. Stitch를 공식 MCP API로 연결
3. Pomelli/Flow Music 고급 작업을 UI recon 기반으로 실행 가능하게 확장

## 원칙

1. 공식 API가 있으면 브라우저를 흉내 내지 않는다. Stitch는 `https://stitch.googleapis.com/mcp`를 사용한다.
2. API 키는 환경변수 또는 `~/.config/gemflow/.env`에서만 읽고 저장소·리포트에 기록하지 않는다.
3. LLM judge는 기본 비활성화다. `--judge` 또는 suite의 `judge.enabled=true`가 있을 때만 호출한다.
4. UI 표면은 계약이 없거나 drift면 클릭하지 않고 `UiDrift`를 반환한다.
5. 생성/다운로드 테스트와 실제 계정 내 객체 생성은 사용자의 명시 승인 없이 수행하지 않는다.
6. 결과물과 provenance sidecar는 기존 pipeline 규칙을 따른다.

## LLM judge

### 스펙

```json
{
  "name": "image-quality",
  "judge": {
    "enabled": true,
    "model": "gemini-3.8-flash",
    "min_score": 0.7,
    "rubric": "프롬프트 일치, 시각/청각 완성도, 사용 가능성을 평가"
  },
  "cases": []
}
```

CLI:

```bash
gemflow eval run suite.json --out DIR --execute --judge
gemflow eval run suite.json --artifacts DIR --judge --judge-model gemini-3.8-flash
```

- judge는 deterministic 검사 후에 실행한다.
- 파일이 없거나 deterministic `held`면 실행하지 않는다.
- 결과는 `score`, `passed`, `rationale`, `model`, `usage`를 포함한다.
- 점수가 `min_score` 미만이면 해당 case는 fail로 본다.
- judge 호출 실패는 deterministic 결과를 덮지 않고 `judge_error`로 남긴다.
- 인라인 미디어 크기 상한은 20MB로 둔다. 초과 시 judge는 `skipped`다.

## Stitch

공식 MCP 도구를 사용한다.

- 인증: `STITCH_API_KEY` 또는 `STITCH_ACCESS_TOKEN`
- 선택: `STITCH_PROJECT_ID` 또는 `--project-id`
- 명령:
  - `gemflow stitch list-projects`
  - `gemflow stitch create-project --title TITLE`
  - `gemflow stitch generate --project-id ID --prompt PROMPT --out DIR [--device-type desktop] [--model-id MODEL]`
  - `gemflow stitch get-screen --screen-name projects/.../screens/... --out DIR`

`generate`는 생성 후 HTML/screenshot을 받으면 `out`에 저장하고 provenance JSON을 남긴다. 타임아웃/네트워크 오류는 재생성하지 않고 `get_screen` 폴링으로 복구한다.

## Pomelli

공식 API가 없으므로 브라우저 계약 표면으로 둔다.

- 기본 명령은 dry-run/계획이다.
- `--execute`가 있을 때만 브라우저에서 campaign brief를 입력하고 `Generate Brief`를 누른다.
- 브라우저 프로필은 기존 Google/Gemini 로그인 프로필을 재사용하거나 명시된 Pomelli 프로필을 사용한다.
- 결과 저장은 페이지에 나타난 캠페인 제목/본문/링크를 JSON으로 기록하는 수준에서 시작하고, 다운로드 가능한 asset 계약은 후속 recon으로 확장한다. `Add creative` 또는 썸네일 존재만으로는 완료로 보지 않고, 진행 문구/disabled Share가 남아 있으면 pending으로 유지한다.
- 공유/게시/외부 채널 연결 버튼은 절대 자동 클릭하지 않는다.

## Flow Music 고급 작업

기존 `operation()`은 계약 검증만 했다. 이번에는 operation별 안전한 실행 경로를 추가한다.

- `stems`: 기존 곡의 More options → Split stems 경로를 recon 후 활성화
- `music_video`: 기존 곡의 Create video 경로를 recon 후 활성화. live 카드명은 `Simple`, `Modern`, `Player`, `Social video`, `Music video`다.
- `extend`, `cover`, `edit`: 메뉴/작곡 인터페이스 계약을 확보한 범위에서만 활성화
- 대상 곡은 제목 또는 artifact sidecar로 지정한다.
- 어떤 operation도 role+accessible-name이 없으면 클릭하지 않는다.
- 생성 크레딧이 들어갈 수 있는 최종 제출은 `--execute`가 있는 명령에서만 발생한다.

## 테스트

- judge: structured JSON 파싱, 파일 타입 매핑, 크기 초과 skip, 점수 미달 fail, API 오류 격리, 기본 비활성화
- Stitch: MCP 응답 파싱, auth 헤더, create/generate/get/download 결과 저장, 타임아웃 복구 계획
- Pomelli: 요청 검증, dry-run, selector 계약, fail-closed 결과
- Flow Music: operation dispatch, target 매칭, 메뉴 계약 검증, 미승인 실행 차단
- CLI/MCP 표면 및 전체 회귀
