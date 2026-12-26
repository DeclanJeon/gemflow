# gemflow 사용 가이드 (v0.8)

처음 설치부터 이미지·영상·음악, Flow·Gemini 에이전트 동작 방식, NotebookLM, 에이전트(MCP) 연결, 문제 해결까지 한 문서로 정리했습니다.
개요와 구조는 [README](../README.md), 변경 내역은 [CHANGELOG](../CHANGELOG.md), 화면 정찰 기록은 [Flow](flow-web-recon.md) · [Gemini](gemini-web-recon.md)를 보세요.

## 목차
1. [준비](#1-준비)
2. [이미지](#2-이미지)
3. [영상](#3-영상)
4. [음악](#4-음악)
5. [Flow·Gemini 에이전트 동작과 사람 속도](#5-flowgemini-에이전트-동작과-사람-속도)
6. [NotebookLM으로 만들기](#6-notebooklm으로-만들기)
7. [패럴랙스 사이트](#7-패럴랙스-사이트)
8. [캠페인·랜딩·eval](#8-캠페인랜딩eval)
9. [에이전트(MCP)에 연결하기](#9-에이전트mcp에-연결하기)
10. [설정 레퍼런스](#10-설정-레퍼런스)
11. [문제 해결](#11-문제-해결)
12. [자주 묻는 질문](#12-자주-묻는-질문)

---

## 1. 준비

필요한 것: Python 3.12+, [uv](https://docs.astral.sh/uv/), 시스템 Chrome, Gemini·Flow를 쓸 수 있는 Google 계정. gflow는 **필요 없습니다.**

```bash
uv tool install git+https://github.com/DeclanJeon/gemflow
gemflow auth login --account main     # Chrome 창에서 Google 로그인 (Flow·Gemini 에이전트 공용 프로필)
gemflow doctor                        # 점검 (한도·비용을 쓰지 않음)
```

| 선택 도구 | 설치 | 쓰는 곳 |
|---|---|---|
| `nlm` (NotebookLM) | `uv tool install notebooklm-mcp-cli` → `nlm login` | `gemflow make` |
| `pdftoppm` | `sudo apt install poppler-utils` | 만화 흑백 PDF 변환 |
| Flow Music 로그인 | `gemflow auth login --account main --surface flow_music` | 음악 보조 경로 |

- 계정 이름은 아무거나 쓸 수 있고, **먼저 등록한 계정이 우선순위가 높습니다.** `gemflow accounts list`로 확인합니다.
- 결과 파일은 `~/gemflow-output/<종류>/<날짜>/`에 저장되고, 파일마다 `.json` 사이드카(프롬프트·경로·비용·모델)가 붙습니다.

> **한 줄 요약**: 이미지는 **Gemini 에이전트(gemini.google.com/agent) 우선 → 필요 시 Flow**(여러 장은 Gemini 전용), 영상은 **flow.google.com 전용**, 음악은 Gemini 에이전트 → Flow Music. 한도가 소진되면 이미지만 **승인 후** 유료 API로 이어서 만듭니다.

---

## 2. 이미지

기본은 **Gemini 에이전트 우선**입니다. 일반 이미지는 에이전트가 빠르게 만들고, 에이전트가 막히거나 지원하지 않으면 Flow로 넘어갑니다. `--model`/`--pro`/`--thinking` 같은 Flow 전용 옵션을 지정하면 처음부터 Flow를 씁니다. Flow의 기본 모델은 **Nano Banana 3**입니다.

```bash
gemflow image "노란 고무 오리, 스튜디오 조명" --aspect 1:1
gemflow image "비 오는 골목" --aspect 16:9 -n 4                    # 한 번에 4장
gemflow image "같은 인물을 정장으로" --ref face.png --ref ref2.png  # 참조 이미지(로컬 파일)
gemflow image "도시 야경" --model nano-pro                          # 모델 지정 (Flow)
gemflow image "정밀한 제품 사진" --thinking high                    # Nano Banana 3 생각 수준
```

| 옵션 | 설명 |
|---|---|
| `--aspect` | Flow: `8:1` `4:1` `21:9` `16:9` `3:2` `4:3` `5:4` `1:8` `1:4` `9:16` `2:3` `3:4` `4:5` `1:1` |
| `-n` | 1~8장 (5장 이상은 Gemini 에이전트 전용) |
| `--ref` | **로컬 파일**(여러 번 가능). 복사해서 붙여넣는 방식으로 첨부됩니다(§5) |
| `--model` | `nano3`(기본) `nano-pro` `nano2` `nano2-lite` 또는 드롭다운 이름. Gemini 에이전트는 미지원 |
| `--thinking` | `low` `medium` `high` (Nano Banana 3·2.1만) |
| `--pro` | `--model nano-pro`와 같음(Nano Banana Pro는 12월 22일 지원 중단 예정) |
| `--via` | `flow` `gemini_web` `api`로 경로 고정 |

- 해상도(1K/2K)는 설정 `flow_image_resolution`(기본 `2K`, Nano Banana 3만)으로 정합니다.
- 이 계정에서 Flow 이미지 생성 크레딧은 0이었습니다. 생성 전에 팝오버에 뜨는 견적을 읽어 `flow_max_credits`를 넘으면 실행하지 않습니다.
- 투명 배경(`--transparent`)·프로젝트 지정·저장 캐릭터·Flow 미디어 UUID 참조는 지원하지 않습니다.
- Gemini 에이전트로 받은 이미지는 JPEG입니다.

---

## 3. 영상

```bash
gemflow video "파도치는 해변 드론샷" --aspect 16:9 --duration 8
gemflow video "카메라가 천천히 다가간다" --initial-frame first.png        # 시작 프레임 (/animate)
gemflow video "두 인물이 걷는다" --ref a.png --ref b.png                    # 참조 이미지(소재)
gemflow video "..." --model veo-lite --duration 4                         # 모델 지정
```

| 모델 | 길이 | 해상도 | 크레딧(참고) |
|---|---|---|---|
| **Omni 1.2 Flash**(기본, `omni`) | 3~15초 | 360p / 720p(`flow_video_resolution`) | 3초 9 · 7초 21 · 15초 60 |
| Veo 3.1 Lite(`veo-lite`) | 4 / 6 / 8초 | — | 4초 5 |

- 비율은 `16:9` `9:16`. `-n`은 이미지와 같이 1~4개.
- 영상은 Flow 크레딧을 씁니다. 설정 `flow_max_credits`(기본 100)를 넘는 견적이면 실행하지 않습니다.
- 영상이 오래 걸려 시간 초과로 끝나면 **다음 경로로 다시 제출하지 않습니다**(이중 과금 방지). Flow 프로젝트 화면에서 결과를 확인하세요.
- Gemini 에이전트 경로는 길이를 10·15초만 지원하고 `--model`은 지원하지 않습니다.

---

## 4. 음악

```bash
gemflow music "비 오는 밤의 로파이 피아노" --clip
```

**Gemini 에이전트에서 먼저 만들고**, 안 되면 Flow Music으로 내려갑니다. 음악에는 유료 API 폴백이 없습니다. 결과는 MP3(`오디오만`)로 받습니다. Flow Music 고급 작업(스템 분리·템플릿 뮤직비디오)은 §8을 보세요.

---

## 5. Flow·Gemini 에이전트 동작과 사람 속도

### Flow가 하는 일
gemflow는 Playwright(시스템 Chrome)로 `flow.google.com`을 직접 조작합니다. 같은 Chrome 프로필을 Gemini와 공유하므로 로그인은 한 번이면 됩니다.

1. 재사용 프로젝트를 엽니다(`~/.local/state/gemflow/flow-project-<계정>.txt`, 없으면 `gemflow`라는 이름으로 한 번 만듭니다).
2. 작성기에 `/`를 입력해 **직접 생성 명령**을 고릅니다: `/image` · `/video` · `/animate`(시작 프레임). 에이전트 채팅을 건너뛰는 경로입니다.
3. 설정 팝오버에서 비율·모델·길이·해상도·개수를 맞추고 **크레딧 견적**을 읽습니다.
4. 참조 파일을 **복사해서 붙여넣습니다**(아래).
5. 프롬프트를 입력하고 생성 화살표를 누른 뒤, 새 타일이 완성되면 타일의 `다운로드`로 저장합니다.

### 파일 업로드·참조 = 복사·붙여넣기
`--ref` · `--initial-frame`의 로컬 파일은 파일 선택창 대신 **붙여넣기**로 올립니다. 파일을 읽어 작성기에 `paste` 이벤트로 전달하면 Flow가 프로젝트 미디어로 업로드하고 참조(소재)로 붙입니다. Gemini 에이전트도 같은 방식이며(첨부 칩이 안 생기면 파일 선택창으로 대체), `/animate`에서는 첫 붙여넣기가 `시작` 슬롯입니다.

### 사람처럼 움직이는 속도 (`gemflow/human.py`)
| 영역 | 동작 |
|---|---|
| 마우스 | 곡선 경로 · 느린 출발/도착 · 약간의 떨림 · 가끔 지나쳤다 돌아옴 · 클릭 전 호버 · 클릭 지점 분산 |
| 타이핑 | 글자당 중앙값 ~0.08초(중심 750타/분), 공백·문장 부호 뒤에 더 쉼, 가끔 0.6~1.8초 멈춤. 줄바꿈은 Shift+Enter, 160자 넘는 프롬프트는 일부를 붙여넣기 |
| 단계 사이 | 중앙값 ~0.7초(거의 2.5초 미만), 결과 확인은 1~3.5초, 기다리는 동안 마우스를 슬쩍 움직이고 가끔 스크롤 |
| 제출 간격 | 중앙값 ~65초, **최소 30초**, 지난 1시간 제출이 많을수록 길어짐(1건당 약 +4%). 프로세스가 달라도 공유 |
| 시간당 상한 | `flow_max_per_hour`(기본 24). 넘으면 Flow를 건너뛰고 Gemini 에이전트로 이동 |

Flow 한 건은 보통 이미지 1~2분, 영상 1.5~3분입니다. 더 느리게 하려면 `flow_max_per_hour`를 낮추세요. 속도 모델은 `tests/test_human.py`로 검증합니다.

### Gemini 에이전트가 하는 일
`gemini.google.com/agent`는 **계속 이어지는 하나의 스레드**입니다. 업로드 및 도구 메뉴와 모델 모드가 없어서 "이미지를 생성해줘 …"처럼 평문으로 요청하고, 요청 전후의 결과 카드 수를 비교해 새 결과만 받습니다. 이전 방식(새 채팅 + 도구 메뉴)은 설정 `gemini_web_surface = "chat"`으로 쓸 수 있습니다.

---

## 6. NotebookLM으로 만들기

한 문장으로 NotebookLM 산출물을 만듭니다. 요청문의 키워드로 종류와 옵션을 정합니다.

```bash
# 만화
gemflow make "이 소재로 흑백만화를 세로로 한 페이지 만들어줘" --text "피타고라스 정리: ..."

# 팟캐스트 (오디오 개요)
gemflow make "팟캐스트를 토론 형식으로 짧게 만들어줘" --url https://example.com/article

# 그 밖에
gemflow make "슬라이드로 정리해줘" --file report.pdf
gemflow make "퀴즈 10문제 만들어줘" --youtube https://youtu.be/xxxx
gemflow make "마인드맵 그려줘" --notebook <노트북ID>            # 이미 있는 노트북의 소스 사용
```

| 요청문 키워드 | 종류 | 옵션을 정하는 단어 |
|---|---|---|
| 만화·코믹·웹툰·manga | **comic** (PDF) | `수채`/`귀여운`/`판타지`(스타일), `한 페이지`/`길게`(길이), `세로`/`웹툰`(방향), `흑백` |
| 팟캐스트·오디오 개요 | **audio** (m4a) | `토론`/`비평`(형식), `짧게`/`길게` |
| 슬라이드·발표자료·PPT | **slides** (PDF) | `발표자`(형식), `짧게` |
| 인포그래픽 | **infographic** (PNG) | `세로`/`정사각`, `간단`/`자세`, `스케치노트` |
| 보고서·브리핑·스터디 가이드·블로그 글 | **report** (md) | 스터디/블로그 |
| 퀴즈 | **quiz** (json) | `N문제`, `어려운` |
| 플래시카드 | **flashcards** (json) | `어려운`/`쉬운` |
| 마인드맵 | **mindmap** (json) | |
| 데이터 표·표로 정리 | **data-table** (csv) | |
| 영상 개요·설명 영상 | **video** (mp4) | `애니`/`수채`/`화이트보드`, `시네마틱` |

종류를 직접 고르려면 `--kind comic` 처럼 지정합니다. 소재(`--text`/`--url`/`--youtube`/`--file`/`--notebook`)를 주지 않으면 **요청문 자체가 소스**가 됩니다(안내 메시지가 나옵니다).

### 흑백 만화
NotebookLM의 만화는 "흑백으로 그려라"는 지시(focus)를 따르지 않고 컬러로 그리는 것이 실측으로 확인됐습니다. 그래서 **요청에 `흑백`이 있으면** 컬러 PDF를 받은 뒤 로컬에서 회색조·고대비로 바꾼 `*_bw.pdf`를 함께 저장합니다(`pdftoppm` 필요). 먹선·스크린톤을 새로 그리는 것이 아니라 색을 뺀 결과입니다. 변환이 안 되면 컬러 원본만 저장하고 경고합니다.

### 오래 걸리는 작업 이어하기
```bash
gemflow make "만화 만들어줘" --text "..." --no-wait     # 생성 요청까지만
gemflow studio list                                     # 작업 목록
gemflow studio resume <job>                             # 이어서 (이미 만든 산출물은 다시 만들지 않음)
```
단계(노트북 → 소스 → 생성 → 대기 → 다운로드)마다 상태를 저장하므로, 중간에 끊겨도 같은 작업을 이어서 진행합니다. 만화는 2~15분 걸립니다. 사용량이 0이면 시작하지 않고 복구 시각을 알려 줍니다.

> Comic은 Google이 계정별로 순차 제공하는 기능이라 계정에 따라 안 보일 수 있습니다.

---

## 7. 패럴랙스 사이트

스크롤에 따라 배경·중경·전경이 다른 속도로 움직이는 2.5D 사이트를 만듭니다. 중경·전경은 **투명 PNG**가 필요합니다.

> ⚠️ **현재 제한**: 기본 경로(Flow 웹·Gemini 에이전트)는 투명 배경 PNG를 돌려주지 않아서 `parallax build`는 "지원되지 않음"으로 끝납니다. 투명 레이어를 주는 생성기가 다시 생기기 전까지 `plan`·`--dry-run`만 쓸 수 있습니다.

```bash
gemflow parallax plan "제주 새벽 숲길" --scenes 5 --out spec.json    # 1) 장면 스펙 초안
#   spec.json의 문구·프롬프트를 고친다                                   # 2) 사람이(또는 에이전트가) 다듬기
gemflow parallax build spec.json --out ./site --dry-run              # 3) 호출 계획·횟수만 확인
gemflow parallax build spec.json --out ./site                        # 4) 생성 → 알파 검사 → WebP → index.html
python3 -m http.server -d ./site 8124                                # 5) 미리보기: http://127.0.0.1:8124
```

### spec.json 형식
```json
{
  "title": "고요한 정원",
  "style_anchor": "soft painterly Japanese garden at golden hour, warm palette",
  "lang": "ko",
  "scenes": [
    {
      "id": "s1",
      "heading": "고요한 정원",
      "copy": "첫 장면 문구",
      "scene": "a stone lantern beside a calm koi pond with a small arched bridge",
      "mid":   "a weathered wooden bench with a few fallen maple leaves",
      "near":  "overhanging red maple branches framing the top-right corner",
      "position": "left"
    }
  ]
}
```

| 필드 | 설명 |
|---|---|
| `style_anchor` | 모든 장면에 붙는 한 문장 스타일(색·질감·빛). 일관성의 핵심 |
| `scene` | 배경판 설명(필수). 16:9, 글자 영역을 비워 둠 |
| `mid` / `near` | 중경·전경 설명(비우면 그 층은 만들지 않음). 배경판을 참조해 **투명**으로 생성 |
| `position` | 문구 위치 `left` `right` `center` `bottom` |
| `id` | 영문·숫자·`_`·`-`만(파일 이름이 됨) |

생성 횟수 = 장면 수 + `mid`가 있는 장면 수 + `near`가 있는 장면 수. 호출 사이에는 사람 속도 간격(§5)이 들어갑니다. 5장면×3층이면 15회입니다.

- 투명 레이어는 **투명 영역 25% 이상**이어야 통과합니다. 못 미치면 `--retries`(기본 2)만큼 다시 만듭니다.
- 생성기가 거절하면 종료 코드 10으로 멈추고, 같은 명령을 다시 실행하면 **만든 레이어는 건너뛰고** 이어갑니다.
- 결과: `index.html`, `assets/*.webp`, `spec.json`, `build-report.json`(알파 통계), `progress.json`.
- 시스템에서 "동작 줄이기"가 켜져 있으면 움직이지 않고 정적으로 표시됩니다(접근성).

---

## 8. 캠페인·랜딩·eval

이 묶음은 Pomelli·Stitch·Stax를 그대로 자동화하는 것이 아니라, 그 개념 중 gemflow에 맞는 부분을 **선언형 spec + 재개 가능한 pipeline + deterministic 평가**로 옮긴 것입니다.

### 캠페인 에셋 묶음

```bash
gemflow campaign plan "AI 음악 앱 런칭" --out campaign.json   # spec 초안, 생성 없음
# campaign.json의 브랜드, copy, prompt를 검토·수정
gemflow campaign build campaign.json --out ./campaign --dry-run
gemflow campaign build campaign.json --out ./campaign
```

- asset `type`은 `image` `video` `music`입니다. 각 asset은 기존 `gemflow image/video/music`과 같은 라우팅·계정 우선순위·승인 게이트를 지나갑니다.
- 완료된 asset은 `assets/<id>/.done.json`으로 기록되어 같은 명령을 다시 실행하면 건너뜁니다. 중간 실패 시 이후 asset은 만들지 않습니다.
- 결과: `index.html`(검수용 contact sheet), `campaign-report.json`, `progress.json`, `spec.json`. 미디어 옆의 `.json` 계보도 함께 복사되고 report에는 prompt/copy/route/model이 남습니다.
- `plan`은 카피를 LLM처럼 써 주지 않습니다. 사람이나 에이전트가 spec의 문구를 다듬는 것을 전제로 합니다.

### 정적 랜딩페이지

```bash
gemflow site plan "AI 음악 앱" --sections 4 --out site.json   # spec 초안, 생성 없음
gemflow site build site.json --out ./landing --dry-run
gemflow site build site.json --out ./landing
python3 -m http.server -d ./landing 8125
```

- `hero` `cards` `cta` `text` `image` 섹션을 지원합니다. `image_prompt`가 있는 섹션만 이미지를 생성합니다.
- 생성 이미지는 `assets/<section>.<ext>`로 복사되고, 완료 마커가 있으면 재실행 시 다시 만들지 않습니다.
- 결과: 반응형 `index.html`, `assets/`(이미지와 `.json` 계보), `build-report.json`(prompt/file/route/model), `progress.json`, `spec.json`.
- `parallax`와 달리 스크롤 2.5D가 아니라 일반적인 정적 랜딩페이지입니다.

### deterministic eval

```bash
gemflow eval validate eval-suite.json
gemflow eval plan eval-suite.json
gemflow eval run eval-suite.json --out ./evals/plan              # dry-run, 생성 없음
gemflow eval run eval-suite.json --out ./evals/run --execute     # 실제 생성, needs_approval은 자동 승인하지 않음
gemflow eval run eval-suite.json --out ./evals/reuse --artifacts ./artifacts
```

suite 예시:

```json
{
  "name": "image-routing-regression",
  "cases": [
    {"id": "transparent-logo", "kind": "image", "prompt": "투명 배경 로고",
     "request": {"aspect": "1:1", "transparent": true},
     "expect": {"extensions": [".png"], "alpha_required": true, "min_transparent_pct": 1}}
  ],
  "variants": [
    {"name": "before", "request": {"model": "nano2"}},
    {"name": "after", "request": {"model": "nano3"}}
  ]
}
```

- 공통 검사: 파일 존재/개수/크기/확장자, 필요한 사이드카 키. 모르는 `expect` 키는 오타일 가능성이 크므로 검증 단계에서 거부합니다.
- 이미지: Pillow로 width/height/aspect/alpha/transparent 비율.
- 음악·영상: `ffprobe`가 있으면 duration/해상도/fps를 검사하고 sample rate를 evidence로 남깁니다. 없으면 실패가 아니라 `skipped`입니다.
- 결과: `results.json`(정본), `report.md`, `cases/<case>/<variant>/`에 복사된 산출물과 `.json` 계보.
- LLM judge는 기본 비활성화입니다. `--judge`를 붙이거나 suite의 `judge.enabled=true`를 둘 때만 Gemini API를 호출합니다. 결과는 score/rationale/model/usage를 남기고, judge 오류는 deterministic 결과를 덮지 않습니다.

### Stitch / Pomelli live 표면

```bash
# Stitch 공식 MCP. STITCH_API_KEY 또는 STITCH_ACCESS_TOKEN 필요
gemflow stitch list-projects --json
gemflow stitch create-project --title "gemflow test"
gemflow stitch generate --project-id <id> --prompt "landing page" --out ./stitch

# Pomelli는 공식 API가 없어 브라우저 계약을 사용. --execute만 brief 생성을 시작
gemflow pomelli campaign "campaign brief" --out ./pomelli              # dry-run, 생성 없음
gemflow pomelli campaign "campaign brief" --aspect 1:1 --out ./pomelli --execute
```

- Stitch 결과는 `screen.html`, `screen.png|jpg`, redacted `stitch-response.json`으로 저장합니다.
- Pomelli는 publish/share/social/ads 버튼을 자동 클릭하지 않습니다. live 실행이 타임아웃되면 중복 생성을 피하기 위해 자동 재시도하지 않습니다. POST가 이미 제출된 timeout은 `pending`으로 기록하고 campaign URL을 남깁니다.
- Pomelli aspect는 live composer 기준 `1:1`, `4:5`, `9:16`만 지원합니다. `16:9`는 현재 campaign composer 메뉴에 없습니다.

### Flow Music 고급 작업 표면

```bash
gemflow music-edit <song> "베이스를 더 펀치하게" --json
gemflow music-cover <song> --style "acoustic folk"
gemflow music-extend <song> --part outro
gemflow music-stems <song-url-or-uuid> --execute --out ./stems
gemflow music-video <song-url-or-uuid> "Simple" --execute --out ./video
```

- `stems`: `--execute`일 때만 More options → Split stems를 누르고 drums/bass/other/vocals를 개별 `.m4a` 등으로 다운로드합니다.
- `music_video`: 현재 template card만 지원합니다. instruction은 `Simple`, `Modern`, `Player`, `Social video`, `Music video` 중 하나를 명시해야 하며 자유로운 시각 프롬프트는 아직 UI 계약이 없습니다. template 클릭은 즉시 생성을 시작하므로 `--execute`가 필요합니다.
- `stems`와 `music_video`가 파일을 받으면 미디어 옆에 `<파일명>.json` provenance sidecar를 남깁니다.
- `edit`, `cover`, `extend`는 메뉴까지는 확인됐지만 완료/다운로드 계약이 없어 계속 fail-closed입니다.
- 대상은 곡 URL 또는 UUID가 가장 안전합니다. 곡 제목 검색은 virtualized library와 stem 파생곡 이름 때문에 모호할 수 있습니다.

---

## 9. 에이전트(MCP)에 연결하기

### 방법 A — 세션마다 띄우기 (stdio, 기본)
```json
"gemflow": { "command": "/home/<you>/.local/bin/gemflow", "args": ["mcp"], "timeout": 300 }
```
에이전트 세션마다 서버 프로세스가 하나씩 생깁니다.

### 방법 B — 시스템에 1개만 띄우기 (HTTP, 권장)
세션이 많을 때 메모리와 프로필 충돌을 줄입니다. 작업·패럴랙스 빌드·제출 간격이 한 프로세스에서 공유되고, 세션을 닫아도 진행 중인 작업이 끊기지 않습니다.

```ini
# ~/.config/systemd/user/mcp-gemflow.service
[Unit]
Description=Shared MCP server: gemflow
After=network-online.target

[Service]
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=%h/.local/bin/gemflow mcp --transport http --host 127.0.0.1 --port 18792
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
```
```bash
systemctl --user daemon-reload && systemctl --user enable --now mcp-gemflow
```
```json
"gemflow": { "url": "http://127.0.0.1:18792/mcp", "timeout": 300 }
```
- 루프백 주소에만 바인딩하고 Host/Origin 검사(DNS 리바인딩 방지)를 합니다. 외부 주소(`--host 0.0.0.0`)는 거부됩니다.
- 같은 Chrome 프로필을 쓰는 생성 작업은 프로필 잠금 때문에 순서대로 실행됩니다(최대 10분 대기). Flow는 사람 속도 대기가 있어 `running`+`job_id`로 돌아오는 경우가 많으니 `gemflow_job`으로 확인하세요.
- 코드를 업데이트한 뒤에는 `systemctl --user restart mcp-gemflow`.

### 제공 도구
| 도구 | 기능 |
|---|---|
| `gemflow_music` `gemflow_image` `gemflow_video` | 생성 (최대 150초 기다린 뒤 `running`+`job_id`). `via`: `flow` `gemini_web` `flow_music` `api` |
| `gemflow_make` `gemflow_studio_job` `gemflow_studio_list` | NotebookLM (`make` 후 `studio_job`으로 이어서 확인) |
| `gemflow_parallax_plan` `gemflow_parallax_build` `gemflow_parallax_status` | 패럴랙스 (빌드는 백그라운드, `status`로 진행 확인) |
| `gemflow_approve` | **사용자 동의를 받은 뒤에만** 호출 (유료 API 1회) |
| `gemflow_job` `gemflow_retry` `gemflow_quota` `gemflow_usage` `gemflow_spend` | 조회·재시도 |

---

## 10. 설정 레퍼런스

`~/.config/gemflow/config.toml` (없으면 기본값). 같은 키는 `accounts.toml`보다 우선합니다.

| 키 | 기본값 | 설명 |
|---|---|---|
| `[order]` | image = `["gemini_web","flow"]`, video = `["flow"]`(고정), music = `["gemini_web","flow_music"]` | 종류별 시도 순서(공급자 우선) |
| `[metered]` | image/video = `"aistudio"` | 구독 소진 시 승인 후 쓰는 API |
| `gemini_web_surface` | `"agent"` | `"agent"`=gemini.google.com/agent, `"chat"`=새 채팅(도구 메뉴) |
| `gemini_web_mode` | `"자동 모드"` | chat 표면에서만: 생성 전 모델 모드 고정(`""`이면 그대로) |
| `flow_image_model` | `"Nano Banana 3"` | 별칭 `nano3` `nano-pro` `nano2` `nano2-lite` 또는 드롭다운 이름 |
| `flow_image_resolution` | `"2K"` | `1K`\|`2K` (Nano Banana 3만) |
| `flow_video_model` | `"Omni 1.2 Flash"` | 별칭 `omni` `veo-lite` 또는 드롭다운 이름 |
| `flow_video_resolution` | `"720p"` | `360p`\|`720p` (Omni만) |
| `flow_max_credits` | `100` | 생성 1건 크레딧 견적 상한(넘으면 실행 안 함) |
| `flow_max_per_hour` | `24` | 시간당 Flow 제출 자체 상한(넘으면 Gemini 에이전트로) |
| `submit_jitter_s` | `[5, 15]` | Gemini 에이전트 제출 사이 간격(초) |
| `output_dir` | `~/gemflow-output` | 결과 폴더 |
| `approval_ttl_s` | `900` | API 승인 유효 시간 |

환경변수: `GEMFLOW_HOME`(모든 경로를 한 폴더 아래로), `GEMINI_API_KEY`(승인 후 API 폴백에만 필요).

---

## 11. 문제 해결

### 종료 코드
`0` 성공 · `2` 사용법 · `3` 로그인 필요 · `4` 진행 중 · `10` 생성기 거절(대기) · `20` 승인 필요 · `21` 모든 경로 소진/보류 · `23` 화면·계약 변경 · `30` 콘텐츠 거절 · `40` 일시 오류

| 증상 | 원인과 해결 |
|---|---|
| 종료 코드 10, "비정상 활동으로 거절" | Flow·Gemini의 일시적 속도 제한입니다(과금 없음). **수십 분~몇 시간 기다린 뒤** `gemflow retry <job>`. 그동안 연속 제출은 피하세요. 계정 차단으로 저장되지 않으니 다음 작업은 그대로 시도합니다. |
| "Gemini 웹 프로필 'main' 사용 중" | 다른 gemflow 작업이 같은 Chrome 프로필을 쓰는 중입니다. 최대 10분 기다리며 줄을 서고, 끝난 뒤 다시 실행하세요. |
| Flow `UiDrift` ("슬래시 명령 메뉴가 열리지 않음", "입력창을 찾지 못함" 등) | Flow 화면 변경입니다. Gemini 에이전트로 자동 폴백됩니다. 계속되면 `providers/flow_web/selectors.toml`을 고치세요. 시간 초과·제출 미접수 때는 `~/.local/state/gemflow/flow-debug/`에 스크린샷이 남습니다. |
| "Flow 시간당 자체 제한 도달" | `flow_max_per_hour`에 도달해 Gemini 에이전트로 넘어간 것입니다. 정상 동작입니다. |
| "Flow 크레딧 N개가 한도 초과" | 견적이 `flow_max_credits`를 넘었습니다. 길이·모델을 줄이거나 설정을 올리세요. |
| 영상이 시간 초과(종료 코드 40) | 생성이 계속 진행 중일 수 있어 재제출하지 않습니다. Flow 프로젝트 화면에서 결과를 확인하세요. |
| `--transparent`인데 "알파가 없거나 투명 영역이 부족" | 모델이 배경을 넣었습니다. 다시 시도하거나 프롬프트에 "isolated subject, no background"를 더 분명히 쓰세요. |
| `gemflow make`: "nlm 없음" | `uv tool install notebooklm-mcp-cli` → `nlm login` |
| 만화 흑백 변환 실패 | `sudo apt install poppler-utils`. 설치 전에는 컬러 원본만 저장됩니다. |
| NotebookLM "사용량 소진" | 표시된 시각 이후 `gemflow studio resume <job>` |
| MCP 도구가 안 보임 | 공용 서버를 재시작(`systemctl --user restart mcp-gemflow`)하고 에이전트 세션을 새로 여세요. |
| `GEMINI_API_KEY 없음` (routes) | 구독 소진 시 API 폴백만 막힌 것입니다. 구독 경로는 영향이 없습니다. |

### 점검 명령
```bash
gemflow doctor                  # 설치·계정·도구(nlm, pdftoppm) 점검, 한도 사용 없음
gemflow routes                  # 종류별 시도 순서와 지금 불가한 경로
gemflow quota                   # 한도 소진된 경로
gemflow usage --days 7          # 최근 사용량(구독 건수·API 비용)
gemflow jobs ; gemflow show <id>
```

---

## 12. 자주 묻는 질문

**Q. API 키가 꼭 필요한가요?** 아니요. 이미지·영상·음악·NotebookLM 모두 구독(Flow/Gemini/NotebookLM)만으로 동작합니다. 키는 구독 한도가 소진됐을 때 *승인 후* 이어서 만드는 폴백에만 쓰입니다.

**Q. gflow는 설치해야 하나요?** 아니요. 0.7.0부터 gflow-cli에 의존하지 않고, 0.8.0부터 flow.google.com을 gemflow가 직접 조작합니다.

**Q. 이미지가 가끔 거절되는데 계정이 막힌 건가요?** 아닙니다. 짧은 간격의 연속 제출에서 나오는 일시적 제한이고, 시간이 지나면 풀립니다. gemflow는 이를 계정 차단으로 저장하지 않고 그 경로만 실패시킨 뒤 다음 경로로 넘어갑니다. 다만 Google 서비스를 자동화하므로 계정 위험이 0은 아닙니다. 중요한 계정은 `flow_max_per_hour`를 낮추고 일괄 작업은 피하세요.

**Q. 너무 느린데 더 빠르게 못 하나요?** 사람 속도는 계정 보호용입니다. 입력·대기 타이밍은 `gemflow/human.py` 상수(`MEDIAN_GAP_S`, `MIN_GAP_S`, 타이핑 중앙값)로 조절합니다. 제출 간격을 크게 줄이면 거절 위험이 커집니다.

**Q. 투명 배경이나 업스케일, 레이어 분리는요?** Flow 웹 경로에서는 지원하지 않습니다(예전 gflow 기능). 필요하면 Flow 사이트의 "도구"(Image Extract 등)를 직접 쓰세요.

**Q. 결과가 어디에 저장되나요?** `~/gemflow-output/<image|video|music|studio>/<날짜>/`. 상태 DB는 `~/.local/state/gemflow/gemflow.db`.
