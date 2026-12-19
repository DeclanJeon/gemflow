# 설계: Flow Music 음악 경로 개편

작성 2026-12-08 · 상태: 구현 반영됨 (live recon은 로그인된 계정에서 별도 실행)

> **2026-12-19 이후 참고**: 이 문서의 이미지 경로 예시는 음악 개편 당시 상태다. 현재 기본 이미지 경로는 Gemini 에이전트 우선 → Flow 폴백이며, 영상 기본은 Flow 우선 → Gemini 에이전트 폴백이다. 음악 라우팅 결론은 그대로다.

## 0. 결정 한 줄

**이미지·영상은 Google Flow(`flow.google.com`, gflow), 음악은 Google Flow Music(`flowmusic.app`)을 쓰고, 구독 fallback은 Gemini 웹(`gemini.google.com`)으로 둔다. 음악의 과금 Lyria API 경로는 제거한다.**

사용자 결정:

- 생성 transport: **UI-first로 구현하고, 이후 hybrid fast path를 feature flag로 확장**한다.
- 음악 최종 fallback: **Gemini 웹까지 실패하면 종료한다. Lyria API는 완전히 제거한다.**

## 1. 현재 상태와 바뀌는 점

이 문서 작성 당시 저장소에는 이미지·영상의 Flow 우선 라우팅이 들어와 있었다(현재는 이미지만 Gemini 에이전트 우선).

```text
현재:
music = lyria(과금 API, 승인 필요) -> gemini_web
image = flow -> gemini_web -> aistudio(승인)
video = flow -> gemini_web -> aistudio(승인)

목표:
music = flow_music -> gemini_web
image = flow -> gemini_web -> aistudio(승인)
video = flow -> gemini_web -> aistudio(승인)
```

즉 이번 개편의 핵심은 새 `flow_music` provider 추가와 음악 라우팅 정리다. 이미지·영상 라우팅은 유지한다.

작업트리에는 이번 설계와 무관한 미커밋 Flow `r2v` 변경이 있다. 구현 중 그 변경을 되돌리거나 섞지 않는다.

## 2. 목표 / 비목표

### 목표

1. `gemflow music`이 Flow Music을 1순위로 사용한다.
2. Flow Music이 한도·미지원·차단이면 Gemini 웹으로 내려간다.
3. Gemini 웹까지 실패하면 `held` 또는 해당 오류로 종료한다. 과금 API 호출은 없다.
4. Flow Music UI의 CTA, 입력창, 생성 버튼, 다운로드 경로, 오류 문구를 사전학습해 실행 시 탐색 시간과 오클릭 위험을 줄인다.
5. 인증 토큰·쿠키·계정 이메일을 저장소나 로그에 남기지 않는다.

### 비목표

1. Flow Music 내부 API를 첫 구현부터 직접 호출하지 않는다. hybrid는 2단계 feature flag다.
2. useapi.net 같은 서드파티 API를 사용하지 않는다. 계정 refresh token을 외부에 맡기지 않는다.
3. Flow Music의 음악 영상 생성, Spaces, playlist publishing, stem split, cover/extend/replace는 초기 범위가 아니다.
4. 이미지·영상 provider의 동작을 새로 설계하지 않는다.

## 3. Flow Music 표면 조사 결과

공개 페이지와 프런트엔드 번들 기준:

- 공식 public API는 없다.
- 웹 앱은 Supabase auth(`sb.flowmusic.app`)와 내부 백엔드(`wb.flowmusic.app`)를 사용한다.
- Google 계정 OAuth로 로그인한다.
- 무료 플랜은 daily top-up credits를 제공한다.
- 한 번 생성에 A/B 2개 후보가 만들어질 수 있다.
- 다운로드 형식은 MP3/WAV/M4A를 지원한다.
- 번들에서 확인한 상태·기능 단서: `You're out of credits`, `Upload audio file`, `Upload image file`, `Toggle session songs`, `Download`, `Get stems`, `Split stems`, `Create video`.
- 내부 endpoint 단서: `/conversation/create`, `/conversation`, `/messages/<id>/stream`, `/download/audio/<clip_id>`. 이것은 hybrid 후보만을 위한 참고 정보이며 첫 구현에서는 직접 쓰지 않는다.

이 값들은 정적 번들 조사 결과다. 실제 selector와 동작은 로그인된 live recon으로 검증해야 한다.

## 4. 라우팅 규칙

`config.toml`의 `order`가 정본이라는 기존 원칙을 유지한다.

```toml
[order]
music = ["flow_music", "gemini_web"]
image = ["gemini_web", "flow"]
video = ["flow", "gemini_web"]

[metered]
image = "aistudio"
video = "aistudio"
# music metered fallback 없음
```

계정 확장 규칙도 기존과 같다. 등록된 계정이 `main`, `work`라면:

```text
music:
flow_music:main -> flow_music:work -> gemini_web:main -> gemini_web:work
```

fallback 조건은 기존 Router 정책을 따른다.

| 결과 | 동작 |
|---|---|
| `QuotaExhausted` | 같은 kind의 다음 route로 진행 |
| `Unsupported` | 다음 route로 진행 |
| `Blocked` | 그 route key만 차단하고 다음 route 진행 |
| `AuthRequired` | 중단. 사람이 로그인해야 한다 |
| `UiDrift` | 중단. 화면이 바뀐 상태에서 다음 버튼을 억지로 누르지 않는다 |
| `ContentRefused` | 중단 |
| `Transient` | provider 내부 1회 재시도 후 실패하면 중단 |

한도 키는 자연스럽게 `flow_music:<account>:music`이 된다. Flow Music 크레딧 소진이 Gemini 웹 음악 한도를 막지 않는다.

## 5. Provider 구조

새 패키지:

```text
src/gemflow/providers/flow_music/
  __init__.py
  driver.py       # generation flow
  auth.py         # login/import/status
  browser.py      # profile, lock, pacing, watchdog
  selectors.toml  # static baseline selectors/state phrases
  state.py        # outcome classification
  recon.py        # UI/network contract learning
  contract.py     # contract load/validate/versioning
```

`Service.default()`에 `flow_music` provider를 추가하고, CLI/MCP의 `via` 선택지에도 추가한다.

```python
class FlowMusicProvider:
    name = "flow_music"
    billing = "subscription"
```

초기 지원 범위:

- `kind == "music"`만 지원한다.
- 텍스트 프롬프트 기반 생성만 지원한다.
- `refs`가 있으면 초기에는 `Unsupported`를 반환해 Gemini 웹으로 내려간다. 이후 오디오/이미지 업로드를 별도 단계로 지원한다.
- `--clip`은 길이 보장 API가 아니라 “짧은 곡 요청”으로 해석한다. 프롬프트에 짧은 길이를 명시하고, 실제 길이는 결과 메타데이터에 기록한다. 정확한 30초가 필요하면 후속 단계에서 로컬 trim을 검토한다.
- `req.model`은 UI에서 실제 모델 선택이 확인되기 전까지 제한적으로만 허용한다. 지원하지 않는 모델이면 `Unsupported`로 fallback한다. 모델을 조용히 무시하지 않는다.

## 6. 인증과 프로필

Flow Music은 Gemini 웹과 로그인 저장 방식이 다르다. Google OAuth를 거쳐도 Flow Music 자체의 Supabase 세션/localStorage가 필요하므로, Gemini 프로필 복사만으로는 충분하지 않을 수 있다.

설계:

```text
~/.local/share/gemflow/profiles-flowmusic/<account>/
```

- Gemini 프로필과 분리해 서로의 잠금·캐시·실험 상태를 오염시키지 않는다.
- `gemflow auth import --surface flow_music --account NAME`는 gflow 프로필을 초기 복사본으로 사용해 Google 로그인 단계를 줄인다.
- 이후 Flow Music OAuth/동의 화면이 남아 있으면 `gemflow auth login --surface flow_music --account NAME`로 한 번 완료한다.
- 최초 동의 대화상자는 사람이 한 번 승인한다. 이는 useapi 문서에서도 권장하는 초기화 절차와 같은 성격이다.
- `auth status --surface flow_music`은 로그인 여부, 계정 식별자, 플랜/크레딧 표시 가능 여부를 읽는다. 이메일은 상태 출력 외 파일에 저장하지 않는다.

## 7. UI 사전학습(recon) 설계

### 7.1 왜 좌표만 쓰지 않는가

버튼 좌표는 반응형 레이아웃, 언어, 폰트, 배너, 계정 실험군에 따라 바뀐다. 따라서 정본은 accessibility 정보다.

우선순위:

1. `role + accessible name`
2. 안정적인 `data-*` 또는 aria 속성
3. CSS selector
4. 좌표·스크린샷 해시는 진단/검증 메타데이터

### 7.2 저장 위치와 cache key

```text
data/flowmusic-contract.json  # MVP: 고정 locale/viewport 환경에서는 단일 계약 파일
```

cache key:

- Next.js `buildId`
- locale
- viewport
- feature flags가 확인되면 그 값
- contract schema version

buildId가 바뀌면 실행 전 validation이 실패하거나 stale 표시를 하고, 자동 재학습은 하지 않는다. 재학습은 명시 명령으로만 한다.

```bash
gemflow flowmusic recon --account main
gemflow flowmusic doctor --account main
```

`recon`은 생성하지 않는다. 다만 실제 composer DOM은 세션이 필요할 수 있으므로, 빈 세션 생성이 필요하면 사용자에게 그 사실을 명시하고 승인받는다. 생성 크레딧은 쓰지 않는다.

### 7.3 학습 대상

최소 action graph:

```text
landing/session entry
  -> create song / new session CTA
  -> composer input
  -> submit/generate
  -> generation progress
  -> session songs panel
  -> song card/variant
  -> per-song More options menu
  -> Download submenu
  -> format 선택(mp3 기본)
```

상태 표현:

```text
auth required
out of credits
generation running
generation failed
content refusal
session too long
read-only session
upload/consent dialog
network/server error
```

각 항목에 저장하는 값:

```json
{
  "role": "button",
  "name": "Send message",
  "css": "button...",
  "enabled": true,
  "visible": true,
  "bbox": {"x": 0, "y": 0, "width": 0, "height": 0},
  "text_hash": "...",
  "confidence": "high|medium|low"
}
```

### 7.4 네트워크 계약 학습

hybrid를 대비해 recon은 네트워크 트래픽의 **스키마만** 기록한다.

기록 가능:

- method, path template
- request/response JSON key tree
- status code
- content-type
- 생성 상태 전이 순서

기록 금지:

- Authorization header
- access/refresh token
- cookie 값
- 계정 이메일/사용자 id
- 실제 프롬프트나 가사
- presigned URL 전체

네트워크 계약은 fast path 구현 전까지 실행에 사용하지 않는다.

## 8. 생성 시퀀스(UI-first)

```text
1. profile lock 획득
2. pacing 적용
3. persistent Chrome 열기
4. /session?t=true 또는 새 세션 진입
5. contract validation (1~2초)
6. composer input에 prompt 입력
7. submit
8. streaming/progress 완료 대기
9. session songs/카드에서 생성된 clip의 `More options for <title>` 식별
10. `Download` submenu에서 mp3 선택
11. 파일 검증(확장자/크기/재생 가능 여부)
12. sidecar metadata와 함께 artifact 저장
```

한 번에 A/B 2곡이 생성되면 **둘 다 다운로드**한다. 추가 생성 비용이 아니라 이미 만들어진 결과의 다운로드이므로 사용자 선택권을 없애지 않는다. `compose --music-prompt`처럼 단일 파일이 필요한 경로는 첫 파일을 기본으로 쓰고, 다른 variant는 사용자가 직접 선택할 수 있다.

기본 다운로드 형식은 MP3로 한다. WAV/M4A는 후속 옵션으로 연다.

## 9. 레이턴시 전략

UI-first 단계에서도 다음을 통해 지연을 줄인다.

1. selector를 실행 중에 탐색하지 않고 contract에서 바로 읽는다.
2. 불필요한 onboarding/consent를 auth 단계에서 미리 완료한다.
3. generation 중 3초 고정 polling 대신 상태 변화 기반 대기를 검토한다.
4. 계정별 lock/pacing은 유지하되, 이미 지난 jitter는 다시 기다리지 않는다.
5. buildId validation은 DOM 전체 스캔이 아니라 몇 개 핵심 요소만 확인한다.

hybrid 확장 단계:

```toml
flow_music_transport = "ui"       # 기본
# flow_music_transport = "hybrid" # 검증된 내부 endpoint fast path
```

hybrid fast path는 UI 로그인 세션 안에서만 인증을 얻고, 토큰을 파일·로그·sidecar에 저장하지 않는다. 요청/응답 스키마가 contract와 다르면 즉시 UI 경로로 내려간다. fast path는 브라우저 시작 시간의 일부와 다운로드 탐색 시간을 줄일 수 있지만, 음악 생성 자체 시간은 줄이지 못한다.

## 10. CLI/MCP 표면

`--via`에 `flow_music`을 추가한다.

```bash
gemflow music "잔잔한 피아노 BGM"
gemflow music "30초 느낌의 짧은 로파이" --clip
gemflow music "웅장한 오케스트라" --via flow_music
gemflow routes
```

인증:

```bash
gemflow auth import --account main --surface flow_music
gemflow auth login --account main --surface flow_music
gemflow auth status --account main --surface flow_music
```

운영:

```bash
gemflow flowmusic recon --account main
gemflow flowmusic doctor --account main
```

MCP `gemflow_music`은 같은 provider chain을 따른다. description을 현재의 “Gemini 웹 → Lyria API”에서 “Flow Music → Gemini 웹, 과금 API 없음”으로 수정한다.

## 11. 산출물과 메타데이터

기존 artifact 규칙을 유지한다.

```text
~/gemflow-output/music/<date>/<timestamp>_<job>_<flow_music>_1.mp3
~/gemflow-output/music/<date>/<timestamp>_<job>_<flow_music>_2.mp3
```

sidecar에 추가할 Flow Music 메타데이터:

```json
{
  "provider": "flow_music",
  "session_id": "...",
  "clip_ids": ["...", "..."],
  "variant_count": 2,
  "format": "mp3",
  "model": "확인된 경우만",
  "lyrics": "화면에 표시된 경우만",
  "contract_build_id": "...",
  "duration_s": 0.0,
  "clip_length_requested": true,
  "clip_length_guaranteed": false
}
```

사용량 원장은 `route=flow_music:<account>`, `billing=subscription`으로 기록한다. Flow Music credit 수치를 화면에서 읽을 수 있으면 `meta`에 참고값으로 남기되, 기존 `flow_credits` 필드와 혼동하지 않는다.

## 12. 보안·프라이버시

1. 토큰, 쿠키, Authorization header를 코드·테스트·로그·sidecar·recon 결과에 저장하지 않는다.
2. recon은 schema와 selector만 저장한다.
3. 테스트 fixture에는 실제 계정/이메일을 넣지 않는다.
4. 기존 `test_no_personal_data.py`를 Flow Music 경로와 문자열까지 포함해 확장한다.
5. third-party hosted API는 사용하지 않는다.

## 13. 테스트 계획

단위 테스트:

- 기본 order가 `music = ["flow_music", "gemini_web"]`인지
- `via=flow_music` route가 정확한지
- Flow Music `QuotaExhausted` 시 Gemini 웹 fallback인지
- Flow Music `UiDrift` 시 fallback하지 않고 중단하는지
- 음악 metered fallback이 없는지
- `refs`/미지원 model에서 `Unsupported`인지
- state phrase 분류: credits, auth, error, refusal, capacity
- download 파일 형식 검증

contract 테스트:

- selectors.toml schema validation
- fixture DOM에서 role/name resolution
- buildId mismatch 시 stale/drift 판정
- network schema redaction에서 token/cookie/email이 제거되는지

통합 테스트:

- `gemflow routes` 출력에 `flow_music` 노출
- CLI/MCP `via` 허용값
- compose의 `--music-prompt`가 새 music chain을 타는지
- sidecar metadata 기록

live 테스트:

- `pytest -m live`로만 실행
- 실제 credit을 쓰므로 사용자 승인 후 1회만 실행
- 작은 프롬프트로 생성 → MP3 다운로드 → sidecar 확인

## 14. 단계별 구현 계획

### Phase 1 — UI foundation

- `flow_music` 패키지, auth/profile/lock/pacing
- selectors/state/recon/contract skeleton
- `routes`와 테스트를 먼저 맞춘다
- 생성은 아직 실제로 하지 않음

### Phase 2 — UI generation MVP

- 텍스트 prompt -> song 생성 -> MP3 download
- A/B variant 모두 저장
- quota/auth/drift/error 분류
- Router/CLI/MCP/README 통합
- Lyria music 경로 제거

### Phase 3 — verification hardening

현재 반영된 사항:

- 공개 landing recon으로 실제 baseline selector를 확인했다. composer는 `Chat message`, submit은 `Send message`다.
- 공개 landing에도 composer가 보이므로 로그인 판정은 composer 존재가 아니라 `Log in`/`Sign up` CTA 부재로 해야 한다.
- contract validation은 composer/submit만 사전 필수로 본다. download control은 생성 전에 없을 수 있다.
- 로그인된 live 세션에서 확인한 download 경로는 곡 카드의 `More options for <title>` → `Download` → `MP3`다. Radix submenu의 MP3 항목은 hit-test overlay 때문에 Playwright 일반 click이 막힐 수 있어, 정확히 찾은 menuitem에 한해 DOM click event로 발동한다.
- `--clip`은 정확한 길이 보장이 아니라 짧은 곡 요청으로 처리하며 sidecar에 `clip_length_guaranteed=false`를 남긴다.

남은 사항:

- refs 업로드 지원 여부를 실제 UI 계약을 보고 결정한다.

### Phase 4 — hybrid fast path(선택 feature)

- network contract 검증
- tokenless 설계 검토(토큰 비저장)
- `flow_music_transport = "hybrid"`에서만 활성화
- schema mismatch 시 UI fallback

## 15. 주요 위험과 대응

| 위험 | 대응 |
|---|---|
| Flow Music UI가 자주 바뀜 | role/name 기반 selector + buildId validation + UiDrift 중단 |
| 공식 API가 없음 | UI-first, hybrid는 opt-in |
| 로그인이 Gemini와 다르게 저장됨 | surface별 프로필 분리 + explicit login/import |
| A/B 결과 중 어떤 것을 쓸지 불명확 | 둘 다 저장, downstream은 첫 파일 기본 |
| `--clip` 길이 보장이 약함 | sidecar에 비보장 명시, 필요하면 후속 trim |
| credits를 잘못 읽어 과도 재시도 | quota 문구 학습 + route-kind별 cooldown |
| 잘못된 버튼 클릭 | contract validation 실패 시 절대 진행하지 않음 |

## 16. 남은 제안(추가 확인 없이 기본으로 진행할 항목)

- A/B variant는 둘 다 저장한다.
- 기본 format은 MP3로 한다.
- `--clip`은 UI-first 단계에서 길이 보장이 아니라 짧은 곡 요청으로 처리한다.
- 음악 참조 파일(`refs`)은 첫 MVP에서는 `Unsupported`로 fallback한다.
- Lyria API provider 코드는 공통 AI Studio 이미지/영상 경로와 분리해 음악 기본 chain에서만 제거한다. 코드 자체를 바로 삭제할지는 구현 단계에서 테스트 영향을 보고 결정한다.


## 17. 구현 메모(2026-12-08)

- Phase 1/2는 구현됐고 Phase 3의 공개 landing recon 보정까지 반영됐다.
- 기본 테스트 271개가 통과한다.
- live recon/generate는 실제 로그인된 Flow Music 계정이 필요하다. 이 단계는 크레딧 사용 가능성과 계정 동의가 있으므로 자동 배치에서 실행하지 않았다.
- network contract는 저장하더라도 현재 생성 경로에서는 사용하지 않는다. hybrid는 아직 구현하지 않았다.
