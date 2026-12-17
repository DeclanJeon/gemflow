# 설계: 미디어 경로 재편 (Flow = 이미지·영상 / Lyria = 음악 / 로컬 = 조립)

작성 2026-12-06 · gflow는 그대로 두고 gemflow 안에서만 경로를 바꾼다.

> **2026-12-17 수정 결정**: 현재 기본 이미지 경로는 이 문서의 원래 결정과 반대로 **Gemini 웹(gemini.google.com) 우선 → Flow(gflow) 폴백**이다. 한 장씩 생성하든 한 번에 여러 장 생성하든 같다. `--model`/`--pro`/`--thinking`/`--transparent`·`--project`·`--character`·Flow 미디어 UUID 참조 같은 Flow 전용 옵션은 처음부터 Flow로 간다. 영상은 계속 **flow.google.com/Flow를 gflow 로직으로 우선** 사용한다. 아래 2026-12-06 표와 매트릭스는 당시 설계 근거로 남긴다.

## 0. 결정 한 줄

**"이미지·영상은 Flow, 음악은 Lyria, 안 되면 Gemini 웹."** (요구사항 그대로)
`order`가 우선순위의 정본이며 provider-major로 해석된다 — 한 공급자를 모든 계정에서 시도한 뒤 다음 공급자로 간다.
Lyria API는 과금 경로이므로 승인 게이트를 통과해야 하고, 키가 없으면 즉시 건너뛰어 Gemini 웹의 Lyria 3(무료)로 내려간다.
무료로만 돌리고 싶으면 `config.toml`에서 `[order] music = ["gemini_web"]`로 바꾸면 된다.

## 1. 왜 이 배치인가 (실측 근거)

| 종류 | Flow | Gemini 앱(구독) | Lyria API | 결론(기본 order) |
|---|---|---|---|---|
| 이미지 | 무료(크레딧 미소모), Nano Banana Pro/2.1, 참조 10장, 비율 5종 | 무료, 1024px PNG | 과금 | **Flow 우선**, 웹 폴백 |
| 영상 | 크레딧 과금이지만 길이 3–15s·해상도·참조·캐릭터·확장 제어 | 10/15초 고정, 1개, 통제 없음 | 과금 | **Flow 우선**, 웹 폴백(용량·차단 시) |
| 음악 | **없음** | Lyria 3, 구독 한도 내 무과금, MP3 44.1kHz(실측 1~2분) | `lyria-3.5` 3분, 곡당 $0.08 | **Lyria API 우선**(승인), Gemini 앱은 무료 폴백 |
| 조립·자막·BGM 믹스 | 없음(Scene Builder는 Flow 안에서만) | 없음 | — | **로컬 `gflow video assemble`** (크레딧 0) |

- AI Studio 웹은 음악 "무료 티어"가 아니다(Lyria는 API 과금 모델). 그래서 무료 음악 경로는 **Gemini 앱 = Lyria 3** 하나로 정리한다.
- Google Vids의 Lyria도 구독에 포함되지만 타임라인 UI 작업이라 자동화 대상이 아니다(사람이 쓸 때만).
- 2026-12-02 실측: Gemini 웹 30초 요청 → 실제 1:00 트랙, 음악 1회 73초 성공, 과금 없음.

## 2. 라우팅 매트릭스 (config.toml `order` / `metered`)

```
kind=image : flow:ACCT → … → gemini_web:ACCT → … → aistudio(승인)
kind=video : flow:ACCT → … → gemini_web:ACCT → … → aistudio(승인)
kind=music : lyria(승인) → gemini_web:ACCT → …          # Lyria API → Gemini 앱 Lyria 3
```
- 계정은 `accounts.toml` 순서 = 우선순위. 차단된 계정은 건너뛰고 다음 계정으로.
- 과금 공급자(`lyria`, `aistudio`)도 `order`에 넣을 수 있다. 자격이 없으면(키 없음) 그 자리에서 아래로 내려간다.
- 확인: `gemflow routes` (생성·과금 없음).
- 같은 kind의 소진·차단만 기록(`route:kind` 키)해 다른 kind를 막지 않는다.
- 과금 경로가 앞에 있어도 **사용 자격이 없으면 아래로 내려간다**(키 없음·모델 미지원). 승인을 **거절**하면 그 job은 보류(held)로 끝나고 Gemini 웹으로 새지 않는다 — 사람의 거절은 존중한다.

## 3. 파이프라인

```
프롬프트 ─┬─ image  ── Flow image t2i/i2i ─┐
          ├─ video  ── Flow video t2v/i2v ─┤   (gflow CLI, --json 계약만 사용)
          │                               ├─ compose: assemble(크레딧 0) ── 최종 MP4
          ├─ music  ── Lyria API(승인) ────┤     ├ --music (BGM)
          │           └ 없으면 Gemini 앱 ───┘     ├ --voiceover (edge/gemini TTS)
          └─ narration ── gflow audio narrate ────┘  └ --duck 로 음악 자동 덕킹
```

## 4. 새로 넣은 것: `gemflow compose`

| 옵션 | 동작 |
|---|---|
| `--music FILE` / `--music-prompt TEXT` | 완성 음악 또는 라우터로 음악 생성(Lyria 우선, 없으면 Gemini 앱) |
| `--voiceover FILE` / `--voiceover-text FILE` | 녹음 파일 또는 `gflow audio narrate`로 즉시 합성(기본 음성 `ko-KR-SunHiNeural`) |
| `--music-volume` `--voiceover-volume` `--clip-volume` `--no-duck` | 믹스 제어(기본 음악 0.3 + 덕킹) |
| `--out-file` | 기본 `~/gemflow-output/compose/compose-<시각>.mp4` |

- 구현: `src/gemflow/compose.py` (테스트 11개, `tests/test_compose.py`)
- **산출물 계보**: 결과 옆에 `<파일>.json` 사이드카를 남긴다 — 입력 클립·음악·내레이션의 sha256/바이트, 클립·음악·보이스 볼륨과 덕킹, 실제 gflow 명령, 소요 시간. 과금 기록이 아니라 **재현 기록**이며 jobs/usage에는 넣지 않는다(0크레딧 로컬 작업).
- 의존성: `gflow-cli[chain]`(PyAV) + `[tts]`(edge-tts) — 조립·내레이션이 로컬이므로 필수
- 실패는 `ComposeError`로 모아 stderr 꼬리만 보여준다. Flow 크레딧은 절대 쓰지 않는다.

## 5. 안전장치 (Flow를 정본으로 쓰기 위한 조건)

1. **WAF 거부는 누적된다** — `PUBLIC_ERROR_UNUSUAL_ACTIVITY`가 한 번 뜨면 그 프로필은 `blocked`로 남고, `gemflow unblock <route>`는 사람이 확인한 뒤에만.
2. **크레딧 상한** — `flow_max_credits`(기본 100)로 사전 견적 초과 제출을 막는다.
3. **제출 지터** — `submit_jitter_s`(5–15초)로 폭주를 피한다.
4. **폴백 유지** — Flow가 막히면 gemini_web이 즉시 이어받는다(오늘 118건이 이 경로로 성공).
5. **프로필 잠금** — `profile-locked`는 `Unsupported`로 처리해 다음 경로로 넘긴다.
6. **무음 원본** — BGM을 얹을 영상은 Flow 프로젝트 설정의 *Return silent videos*를 켜거나, compose에서 `--clip-volume 0`으로 원음을 죽인다.

## 5.1 모델 지정

`--model`은 요청 단위로 모델을 고정한다(job digest에 포함 → 같은 요청 중복 제거도 모델별).
- Flow 별칭: `veo-lite`(= Veo 3.1 Lite) · `veo-fast` · `veo-quality` · `omni-1.2-flash` · `nano2` · `nano-pro` · `nano2-lite`
- API 모델 id: `lyria-3.5` · `lyria-3-clip-preview` · `gemini-nano-banana-3` · `gemini-3-pro-image` · `gemini-omni-1.2-flash`
- 실측(2026-12-06): `veo-lite` 8초 720p = **5 크레딧**, 24fps h264+aac, 워터마크 없음.

Flow 이미지의 기본값 `flow_image_model="latest"`는 생성 직전 `gflow models --json`을 읽어 gflow가 실제로 지원하는 가장 높은 numbered non-Lite Nano Banana 별칭을 고른다. gflow가 아직 Nano Banana 3 이상을 노출하지 않으면 `nano2`를 사용한다(현재 Flow에서 Nano Banana 2.1을 가리킴). 고정값 또는 요청별 `--model`이 있으면 카탈로그를 조회하지 않는다.

## 6. 다음 단계 (아직 안 함)

- `compose`도 job으로 기록(현재는 store 밖에서 끝남) → `gemflow jobs`/`usage`에 조립 이력 노출.
- 씬 단위 manifest: 여러 클립 + 씬 순서 + 자막을 한 파일(`movie.toml` 유사)로 선언 → `gflow movie run`까지 위임.
- Flow 캐릭터/인물 일관성을 compose 전에 자동 점검(같은 Character로 생성된 클립인지).
- MCP 도구에 `compose` 추가.
