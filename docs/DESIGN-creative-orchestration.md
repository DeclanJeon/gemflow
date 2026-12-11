# 설계: 생성 오케스트레이션 확장 (Flow Music 고급 작업 · deterministic eval · campaign/site pipeline)

작성 2026-12-11 · 상태: 승인됨 · 첫 구현 반영

## 0. 결정 한 줄

**Pomelli/Stitch를 바로 흉내 내거나 무리하게 UI 자동화하지 않고, gemflow 안에 “캠페인/사이트/평가/음악 고급 작업”을 선언형 스펙 + 재개 가능한 실행기 + fail-closed 어댑터로 추가한다.**

첫 구현은 무과금으로 검증 가능한 로직이 중심이다. 실제 생성은 기존 provider(`flow_music`, `flow`, `gemini_web`)와 승인 게이트를 그대로 거치고, eval과 pipeline은 `--execute` 또는 `build` 명령 없이는 아무 생성도 하지 않는다.

## 1. 배경과 범위 선택

### 고려한 접근

| 접근 | 장점 | 문제 | 판단 |
|---|---|---|---|
| A. 코어 오케스트레이션 우선 | 기존 provider/승인/계보 구조를 재사용하고 테스트 가능 | Pomelli/Stitch와 완전히 같지는 않음 | **선택** |
| B. Flow Music 실기능 live recon 우선 | 실제 고급 음악 기능을 빨리 써볼 수 있음 | UI를 모르면 클릭할 수 없고, 생성 크레딧 소모 위험 | 후속 단계 |
| C. Pomelli/Stitch 직통 자동화 | Labs 경험과 가장 유사 | 공식 API 부재, UI drift, 범위 과다 | 제외 |
| D. 문서/스키마만 | 빠름 | 사용자가 쓸 기능이 없음 | 제외 |

사용자 선택: **코어 오케스트레이션 우선**, eval은 **무과금 deterministic 우선**.

## 2. 목표 / 비목표

### 목표

1. Flow Music 고급 작업을 위한 명령·도메인·UI 계약 확장점을 추가한다.
2. 모델/프롬프트/라우팅 변경 전후를 비교하는 deterministic eval harness를 추가한다.
3. 마케팅 콘텐츠 축을 `campaign` pipeline으로 추가한다.
4. UI/사이트 축을 `site` pipeline으로 추가한다.
5. 계획/검증/dry-run은 생성·과금이 없고, 실제 생성은 명시 명령에서만 일어난다.
6. 모든 결과에 JSON 계보를 남기고, 기존 승인 게이트를 우회하지 않는다.

### 비목표

1. Pomelli/Stitch의 실제 웹 UI를 이번 단계에서 자동화하지 않는다.
2. Stax 실제 서비스를 자동화하지 않는다. 필요한 개념만 내부 harness로 만든다.
3. LLM judge를 기본 실행하지 않는다. 이번에는 deterministic evaluator만 실행하고 judge는 인터페이스만 둔다.
4. Flow Music의 cover/replace/extend/stems/music-video를 학습되지 않은 상태에서 억지로 클릭하지 않는다.
5. 유료 API 호출을 자동 승인하지 않는다.

## 3. 모듈 구조

```text
src/gemflow/
  music_ops.py          # Flow Music 고급 작업 요청/상태/파일 계보
  evaluate.py           # eval dataset/suite/runner/deterministic evaluators/report
  campaign.py           # 마케팅 콘텐츠 spec + 계획 + 재개 가능한 build
  site.py               # UI/사이트 spec + 계획 + static site build
  surface_adapters.py   # Pomelli/Stitch/Flow Music advanced용 공통 어댑터 인터페이스
```

기존 `Service`는 이 모듈들의 진입점만 갖는다. 라우터는 그대로 두고, pipeline 안에서는 기존 `Service.submit()`을 호출해 동일한 계정 우선순위·quota·승인·usage 기록을 사용한다.

## 4. Flow Music 고급 작업 계약

### 4.1 사용자 표면

`gemflow music`은 기존 생성 명령을 유지한다. 고급 작업은 별도 명령으로 분리해 프롬프트 인자 충돌을 피한다.

```bash
gemflow music-edit <song-ref> "베이스를 더 펀치하게"
gemflow music-cover <song-ref> --style "acoustic folk"
gemflow music-extend <song-ref> --part outro
gemflow music-stems <song-ref>
gemflow music-video <song-ref> "네온 도시를 걷는 가수"
```

`music-video`는 하이픈이 있는 별도 CLI 명령이다. MCP 이름도 같은 규칙으로 추가한다.

### 4.2 내부 모델

```python
MusicOperation = Literal["edit", "cover", "extend", "stems", "music_video"]

@dataclass(frozen=True)
class MusicOpRequest:
    operation: MusicOperation
    target: str              # 로컬 파일, Flow Music song id, 기존 gemflow artifact 경로
    instruction: str = ""    # edit/video prompt
    style: str | None = None # cover
    part: str | None = None  # extend/replace 대상
```

첫 단계에서 provider는 이 요청을 받을 수 있는 **UI 계약 검증 계층**을 갖는다.

- 계약에 필요한 role+accessible-name이 없으면 `UiDrift` 또는 `Unsupported`로 종료한다.
- 학습되지 않은 버튼을 추측 클릭하지 않는다.
- 생성/다운로드가 없는 recon은 계속 무과금이다.
- 추후 live recon으로 확보된 controls만 실제 동작으로 연결한다.

이번 단계의 핵심은 “명령 표면과 안전한 확장점”이다. 실제 브라우저 실행 경로는 fail-closed 상태로 들어가고, live recon을 통과한 액션만 활성화한다.

## 5. deterministic eval harness

### 5.1 데이터 모델

```json
{
  "name": "image-routing-regression",
  "cases": [
    {
      "id": "transparent-logo",
      "kind": "image",
      "prompt": "투명 배경 로고",
      "request": {"transparent": true, "aspect": "1:1"},
      "expect": {"min_files": 1, "extensions": [".png"], "alpha_required": true}
    }
  ],
  "variants": [
    {"name": "before", "request": {"model": "nano2"}},
    {"name": "after", "request": {"model": "nano3"}}
  ]
}
```

### 5.2 명령

```bash
gemflow eval validate suite.json
gemflow eval plan suite.json
gemflow eval run suite.json --out evals/2026-12-11 --execute
gemflow eval run suite.json --artifacts existing-results/   # 이미 있는 결과만 재채점
```

- `validate`/`plan`: 생성 없음.
- `run --execute`: 실제 `Service.submit()` 호출. `needs_approval`이 오면 승인하지 않고 해당 case를 `held`로 기록한다.
- `--artifacts`: 새 생성 없이 기존 파일을 재채점한다.

### 5.3 deterministic evaluator

공통:
- 파일 존재, 크기 0 아님, 확장자, 개수
- sidecar의 provider/billing/model/cost_status/route 유무(`expect.sidecar_required`/`expect.sidecar_keys`로 명시)

이미지:
- Pillow로 크기·모드 확인
- aspect 허용 오차 안인지
- `transparent` 요청이면 alpha channel과 transparent_pct 최소값

음악:
- 확장자(mp3/wav/m4a), 파일 크기
- ffprobe가 있으면 duration과 sample rate, 없으면 `skipped`

영상:
- ffprobe가 있으면 duration, width/height, fps, 없으면 `skipped`

결과:

```text
<out>/
  results.json      # machine-readable 정본
  report.md         # 사람이 읽는 비교표
  cases/<case>/<variant>/...
```

판정은 `pass/fail/held/skipped`만 사용한다. LLM judge는 `Judge` protocol과 `judge: not_configured` 메타데이터만 남긴다.

## 6. 마케팅 콘텐츠 축: campaign pipeline

### 6.1 스펙

```json
{
  "title": "신제품 런칭",
  "brand": {"name": "...", "tone": "...", "audience": "...", "colors": []},
  "assets": [
    {"id": "feed-1", "type": "image", "channel": "instagram-feed", "aspect": "1:1", "prompt": "...", "copy": "..."},
    {"id": "reel-1", "type": "video", "channel": "instagram-reel", "aspect": "9:16", "duration": 8, "prompt": "...", "copy": "..."},
    {"id": "bgm-1", "type": "music", "prompt": "...", "clip": true}
  ]
}
```

`gemflow campaign plan <brief>`은 deterministic scaffold만 만든다. 문구와 프롬프트는 사람이나 에이전트가 다듬는다. LLM인 척 copy를 자동 생성하지 않는다.

`gemflow campaign build spec.json --out DIR [--dry-run]`:

1. 스펙 검증
2. asset 순서대로 기존 `music/image/video` 경로 호출
3. `progress.json`에 상태 저장
4. 성공한 asset은 건너뛰고 재개
5. 하나가 `held/needs_approval/failed`이면 그 이후는 중단
6. 완료 시 `campaign-report.json`과 `index.html`(간단한 검수용 contact sheet) 생성

Pomelli는 첫 단계에서 `PomelliAdapter` 인터페이스로만 존재한다. 실제 구현은 `Unsupported("공식 API 없음 — UI 계약 recon 필요")`를 반환하고, pipeline 자체는 external adapter 없이 동작한다.

## 7. UI/사이트 축: site pipeline

`parallax`는 고급 2.5D 사이트용으로 유지하고, `site`는 더 일반적인 static landing/page 생성 pipeline이다.

```json
{
  "title": "AI 음악 앱",
  "theme": {"mode": "dark", "accent": "#7c5cff", "font": "system"},
  "sections": [
    {"id": "hero", "kind": "hero", "heading": "...", "copy": "...", "image_prompt": "...", "cta": "..."},
    {"id": "features", "kind": "cards", "heading": "...", "items": [{"title": "...", "body": "..."}]}
  ]
}
```

`gemflow site plan <brief>`은 scaffold를 만든다.

`gemflow site build spec.json --out DIR [--dry-run]`:

1. 스펙 검증
2. `image_prompt`가 있는 섹션만 기존 image provider로 생성
3. 생성 이미지와 copy를 정적 `index.html` + `assets/`로 출력
4. HTML escaping, 반응형 layout, `prefers-reduced-motion` 포함
5. `build-report.json`에 사용한 프롬프트·파일·route를 남김

Stitch는 `StitchAdapter` 인터페이스로만 둔다. 실제 외부 자동화는 후속 recon 과제다.

## 8. 안전/비용 규칙

1. `plan`, `validate`, `dry-run`은 생성하지 않는다.
2. pipeline build도 기본은 dry-run처럼 계획을 보여 주고, 실제 실행은 명령을 분리하거나 명시 옵션을 요구한다.
3. 어떤 경로도 기존 `approval`을 자동 승인하지 않는다.
4. 외부 UI adapter는 role+accessible-name 계약이 없으면 실행하지 않는다.
5. 개인정보·토큰·쿠키·이메일을 spec/report/log에 저장하지 않는다.

## 9. 테스트 계획

실행은 생성 없이 가능한 단위 테스트 중심으로 한다.

- Flow Music op request validation, unsupported/fail-closed outcome
- eval suite validation, deterministic evaluator pass/fail/skip, report 생성
- campaign spec validation, dry-run 계획, fake generator 기반 build/resume/중단
- site spec validation, dry-run, fake image generator 기반 HTML/assets/report
- CLI/MCP 표면 테스트

기존 테스트와 충돌하지 않도록 `selectors.toml`의 현재 미커밋 timeout 변경은 그대로 보존한다.

## 10. 첫 구현 순서

1. `evaluate.py` + tests + CLI/MCP
2. `campaign.py` + tests + CLI/MCP
3. `site.py` + tests + CLI/MCP
4. `music_ops.py`/Flow Music 확장 계약 + tests
5. README/GUIDE 업데이트
