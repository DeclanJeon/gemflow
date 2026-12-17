# gemflow 사용 가이드 (v0.3)

처음 설치부터 이미지·영상·음악, 레이어 분리, NotebookLM, 패럴랙스 사이트, 에이전트(MCP) 연결, 문제 해결까지 한 문서로 정리했습니다.
개요와 구조는 [README](../README.md), 변경 내역은 [CHANGELOG](../CHANGELOG.md)를 보세요.

## 목차
1. [준비](#1-준비)
2. [이미지](#2-이미지)
3. [영상](#3-영상)
4. [음악](#4-음악)
5. [이미지 레이어 분리 (Image Extract)](#5-이미지-레이어-분리-image-extract)
6. [NotebookLM으로 만들기](#6-notebooklm으로-만들기)
7. [패럴랙스 사이트](#7-패럴랙스-사이트)
8. [캠페인·랜딩·eval](#8-캠페인랜딩eval)
9. [에이전트(MCP)에 연결하기](#9-에이전트mcp에-연결하기)
10. [설정 레퍼런스](#10-설정-레퍼런스)
11. [문제 해결](#11-문제-해결)
12. [자주 묻는 질문](#12-자주-묻는-질문)

---

## 1. 준비

필요한 것: Python 3.12+, [uv](https://docs.astral.sh/uv/), 시스템 Chrome, Gemini/Flow 구독이 있는 Google 계정.
NotebookLM 기능(`make`)에는 `nlm`, 흑백 만화 변환에는 `pdftoppm`이 추가로 필요합니다.

```bash
uv tool install git+https://github.com/DeclanJeon/gemflow     # gflow도 함께 설치됨

gemflow auth flow --account main      # Flow 로그인 (브라우저 창에서 Google 로그인)
gemflow auth import --account main    # 그 세션을 Gemini 웹 프로필로 복사 (음악 폴백용)
gemflow doctor                        # 점검 (한도·비용을 쓰지 않음)
```

| 선택 도구 | 설치 | 용도 |
|---|---|---|
| `nlm` (NotebookLM) | `uv tool install notebooklm-mcp-cli` → `nlm login` | `gemflow make` |
| `pdftoppm` (poppler) | `sudo apt install poppler-utils` | 흑백 만화 PDF 변환 |

- 계정 이름은 아무거나 쓸 수 있고, **먼저 등록한 계정이 우선순위가 높습니다.** `gemflow accounts list`로 확인합니다.
- 결과 파일은 `~/gemflow-output/<종류>/<날짜>/`에 저장되고, 파일마다 `.json` 사이드카(프롬프트·경로·비용·모델·`media_ids`)가 붙습니다.

> **한 줄 요약**: 이미지는 **Gemini 웹 우선 → Flow(gflow)**, 영상은 **flow.google.com/Flow(gflow) 우선**, 음악은 Flow Music → Gemini 웹. 한도가 소진되면 이미지·영상만 **승인 후** 유료 API로 넘어갑니다.

---

## 2. 이미지

기본은 **Gemini 웹(gemini.google.com) 우선**입니다. 한 장씩 생성하거나 한 번에 여러 장 생성할 때도 Gemini 웹을 먼저 시도하고, 실패·소진·미지원이면 Flow로 내려갑니다. Flow에서 만들 때의 기본 모델은 **Nano Banana 3**입니다. `--model`/`--pro`/`--thinking`/`--transparent`·`--project`·`--character`·Flow 미디어 UUID 참조처럼 Gemini 웹이 지원하지 않는 옵션은 처음부터 Flow로 갑니다.

```bash
gemflow image "노란 고무 오리, 스튜디오 조명" --aspect 1:1
gemflow image "비 오는 골목" --aspect 16:9 -n 4                   # 한 번에 4장
gemflow image "같은 인물을 정장으로" --ref face.png --ref ref2.png # 참조 이미지 (nano3는 최대 14장)
gemflow image "벚꽃 아래의 @미아" --project <프로젝트ID> --character <캐릭터ID>
```

| 옵션 | 설명 |
|---|---|
| `--aspect` | `9:16` `16:9` `1:1` `4:3` `3:4` (gflow가 받는 5종) |
| `-n` | 한 번에 1~4장 |
| `--ref` | 로컬 파일 또는 Flow 미디어 UUID. 모델별 상한(nano3 14, nano2 10, lite 3) |
| `--thinking low\|medium\|high` | Nano Banana 생각 수준. 글자·복잡한 구도는 `high` |
| `--transparent` | 투명 배경 PNG(RGBA). 생성 후 **알파를 검사**하고, 투명 영역이 2% 미만이면 실패 처리 |
| `--project` / `--character` | 같은 Flow 프로젝트·저장 캐릭터로 시리즈 일관성 유지 |
| `--model` | `nano3`(기본) `nano2` `nano-pro`(12/22 지원 중단 예정, 경고 표시) 등 |
| `--via api` | 구독을 건너뛰고 유료 API로 (그래도 승인은 받음) |

### 투명 배경 이미지
```bash
gemflow image "빨간 사과 한 개" --transparent --aspect 1:1
```
Nano Banana 3은 프롬프트만으로 **진짜 알파 채널**을 만듭니다(실측: 2048², 투명 영역 60~96%). 결과 사이드카의 `meta.alpha`에 투명 비율이 기록됩니다.
스티커·로고·합성용 소재에 적합합니다.

### 업스케일
```bash
gemflow upscale <media_id> --scale 2k        # 4k는 Flow Ultra 요금제만
```
`media_id`는 생성 결과 파일 옆 `.json`의 `meta.media_ids`에 있습니다. Flow가 만든 이미지만 가능합니다.

---

## 3. 영상

```bash
gemflow video "파도치는 해변 드론샷" --aspect 16:9 --duration 8
gemflow video "카메라가 천천히 다가간다" --initial-frame first.png        # 시작 프레임 (i2v)
gemflow video "두 인물이 걷는다" --ref a.png --ref b.png                    # 참조 이미지 (r2v, 모델별 최대 3~7장)
gemflow video "..." --model veo-lite                                       # 모델 지정 (omni-1.2-flash가 기본)
```

- 영상은 Flow 크레딧을 씁니다. `--max-credits` 상한(설정 `flow_max_credits`, 기본 100)이 항상 걸립니다.
- `--initial-frame`과 `--ref`는 함께 쓸 수 없습니다.
- 클립을 합치려면 `gemflow compose a.mp4 b.mp4 --music bgm.mp3 --out-file final.mp4`(Flow 크레딧 0).

---

## 4. 음악

```bash
gemflow music "비 오는 밤의 로파이 피아노" --clip
```
Flow Music에서 먼저 만들고, 크레딧이 없으면 Gemini 웹으로 내려갑니다. A/B 결과가 나오면 둘 다 저장합니다. 음악에는 유료 API 폴백이 없습니다.

---

## 5. 이미지 레이어 분리 (Image Extract)

한 장의 이미지를 **배경판 + 투명 레이어**로 나눕니다. Flow의 Nano Banana 3 도구 "Image Extract"와 같은 기능입니다.

```bash
gemflow extract poster.png                                   # Flow가 알아서 나눔
gemflow extract poster.png --layers 4                        # 레이어 4장(배경 포함)
gemflow extract poster.png --prompt "하늘, 산, 집, 사람으로 나눠줘"
gemflow extract <Flow 미디어 UUID> --json                    # Flow에 이미 있는 이미지
```

결과 폴더 `~/gemflow-output/extract/<날짜>/<이름>_<시각>/`:

| 파일 | 내용 |
|---|---|
| `00_background.png` | 불투명한 배경판 |
| `01_layer.png` … | 같은 캔버스 크기의 투명 PNG(뒤→앞). 순서대로 겹치면 원본이 됩니다 |
| `preview.png` | 레이어를 겹친 결과 |
| `layers.json` | 레이어별 미디어 ID·투명도 검사, 워크플로 ID, 소요 시간 |

- 1~2분 걸립니다. 실행하는 동안 Chrome 창이 열렸다 닫힙니다.
- **gflow 프로필**의 Chrome을 쓰고 gflow와 같은 프로필 잠금을 공유합니다. 같은 프로필로 다른 Flow 작업이 도는 중이면 "gflow가 같은 프로필을 사용 중"이라고 알려 주니 끝난 뒤 다시 실행하세요.
- 이 계정에서 Flow → 도구 → 템플릿에 **Image Extract**가 보여야 합니다. 안 보이면 Flow 페이지를 새로고침하거나 계정에 아직 열리지 않은 것입니다.
- 활용: 레이어를 편집 툴로 가져가 개별 수정, 패럴랙스·모션 소재, 합성.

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

스크롤에 따라 배경·중경·전경이 다른 속도로 움직이는 2.5D 사이트를 만듭니다. Flow의 Nano Banana 3 **투명 레이어**를 쓰므로 API 키도 비용 승인도 필요 없습니다.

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

생성 횟수 = 장면 수 + `mid`가 있는 장면 수 + `near`가 있는 장면 수. 각 호출 사이에 30~60초 간격을 둡니다(연속 제출이 Flow의 "비정상 활동" 거절을 부릅니다). 5장면×3층이면 15회라 20분 안팎 걸립니다.

- 투명 레이어는 **투명 영역 25% 이상**이어야 통과합니다. 못 미치면 `--retries`(기본 2)만큼 다시 만듭니다.
- Flow가 거절하면 종료 코드 10으로 멈추고, 같은 명령을 다시 실행하면 **만든 레이어는 건너뛰고** 이어갑니다.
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
세션이 많을 때 메모리와 프로필 충돌을 줄입니다. 작업·패럴랙스 빌드·Flow 제출 간격이 한 프로세스에서 공유되고, 세션을 닫아도 진행 중인 작업이 끊기지 않습니다.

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
"gemflow": { "url": "http://127.0.0.1:18792/mcp", "timeout": 300 },
"gflow":   { "url": "http://127.0.0.1:18792/gflow/mcp", "timeout": 1800 }
```
- 루프백 주소에만 바인딩하고 Host/Origin 검사(DNS 리바인딩 방지)를 합니다. 외부 주소(`--host 0.0.0.0`)는 거부됩니다.
- `/gflow/mcp`는 gflow MCP 프로세스 **하나**를 모든 세션이 공유합니다(도구 35개, 이름 그대로). 끄려면 `--no-gflow`.
- 코드를 업데이트한 뒤에는 `systemctl --user restart mcp-gemflow`.

### 제공 도구
| 도구 | 기능 |
|---|---|
| `gemflow_music` `gemflow_image` `gemflow_video` | 생성 (최대 150초 기다린 뒤 `running`+`job_id`) |
| `gemflow_image_upscale` `gemflow_image_extract` | 업스케일, 레이어 분리 |
| `gemflow_make` `gemflow_studio_job` `gemflow_studio_list` | NotebookLM (`make` 후 `studio_job`으로 이어서 확인) |
| `gemflow_parallax_plan` `gemflow_parallax_build` `gemflow_parallax_status` | 패럴랙스 (빌드는 백그라운드, `status`로 진행 확인) |
| `gemflow_approve` | **사용자 동의를 받은 뒤에만** 호출 (유료 API 1회) |
| `gemflow_job` `gemflow_retry` `gemflow_quota` `gemflow_usage` `gemflow_spend` | 조회·재시도 |

---

## 10. 설정 레퍼런스

`~/.config/gemflow/config.toml` (없으면 기본값). 같은 키는 `accounts.toml`보다 우선합니다.

| 키 | 기본값 | 설명 |
|---|---|---|
| `[order]` | image = `["gemini_web","flow"]`, video = `["flow"]`, music = `["flow_music","gemini_web"]` | 종류별 시도 순서(공급자 우선) |
| `[metered]` | image/video = `"aistudio"` | 구독 소진 시 승인 후 쓰는 API |
| `flow_image_model` | `"nano3"` | `"latest"`면 gflow 카탈로그의 최신 모델 |
| `flow_video_model` | `"omni-1.2-flash"` | 영상 모델(고정) |
| `flow_max_credits` | `100` | 영상 1건 크레딧 상한 |
| `flow_submit_gap_s` | `[30, 60]` | 같은 계정 Flow 제출 사이 최소 간격(초) |
| `flow_headed_retry` | `true` | 이미지가 화면 선택자 오류면 보이는 브라우저로 1회 재시도 |
| `flow_image_extract_tool` | Image Extract 템플릿 ID | 도구 ID가 바뀌면 지정 |
| `flow_tools_project` | `""` | 도구를 열 Flow 프로젝트(비우면 첫 프로젝트) |
| `output_dir` | `~/gemflow-output` | 결과 폴더 |
| `approval_ttl_s` | `900` | API 승인 유효 시간 |
| `gate_wait_s` | `900` | gflow 업데이트 중 작업이 기다리는 시간 |
| `gflow_bin` | `""` | 다른 gflow를 쓰려면 경로 |

환경변수: `GEMFLOW_HOME`(모든 경로를 한 폴더 아래로), `GEMINI_API_KEY`(승인 후 API 폴백에만 필요).

---

## 11. 문제 해결

### 종료 코드
`0` 성공 · `2` 사용법 · `3` 로그인 필요 · `4` 진행 중 · `10` Flow 거절(대기) · `20` 승인 필요 · `21` 모든 경로 소진/보류 · `23` 화면·계약 변경 · `30` 콘텐츠 거절 · `40` 일시 오류

| 증상 | 원인과 해결 |
|---|---|
| 종료 코드 10, "비정상 활동으로 거절" | Flow의 일시적 속도 제한입니다(과금 없음). **수십 분~몇 시간 기다린 뒤** `gemflow retry <job>`. 그동안 연속 제출은 피하세요. 계정 차단으로 저장되지 않으니 다음 작업은 그대로 시도합니다. |
| `ProfileLockedError` / "gflow가 같은 프로필을 사용 중" | 다른 gflow·extract·MCP 작업이 같은 Flow 프로필을 쓰는 중입니다. 끝난 뒤 다시 실행하세요. |
| 이미지 `ui-selector-drift` | Flow 화면 변경. 보이는 브라우저로 1회 자동 재시도합니다. 계속되면 `gemflow updater run`으로 gflow 새 버전을 확인하세요. |
| `--transparent`인데 "알파가 없거나 투명 영역이 부족" | 모델이 배경을 넣었습니다. 다시 시도하거나 프롬프트에 "isolated subject, no background"를 더 분명히 쓰세요. |
| `gemflow make`: "nlm 없음" | `uv tool install notebooklm-mcp-cli` → `nlm login` |
| 만화 흑백 변환 실패 | `sudo apt install poppler-utils`. 설치 전에는 컬러 원본만 저장됩니다. |
| NotebookLM "사용량 소진" | 표시된 시각 이후 `gemflow studio resume <job>` |
| `extract`: Image Extract를 열지 못함 | Flow → 도구 → 템플릿에서 도구가 보이는지 확인(계정별 순차 제공). 로그인이 풀렸다면 `gemflow auth flow --account <이름>`. |
| MCP 도구가 안 보임 | 공용 서버를 재시작(`systemctl --user restart mcp-gemflow`)하고 에이전트 세션을 새로 여세요. |
| `GEMINI_API_KEY 없음` (routes) | 구독 소진 시 API 폴백만 막힌 것입니다. 구독 경로는 영향이 없습니다. |

### 점검 명령
```bash
gemflow doctor                  # 설치·계정·도구(nlm, pdftoppm) 점검, 한도 사용 없음
gemflow routes                  # 종류별 시도 순서와 지금 불가한 경로
gemflow quota                   # 한도 소진된 경로
gemflow usage --days 7          # 최근 사용량(구독 건수·Flow 크레딧·API 비용)
gemflow jobs ; gemflow show <id>
```

---

## 12. 자주 묻는 질문

**Q. API 키가 꼭 필요한가요?** 아니요. 이미지·영상·음악·레이어 분리·NotebookLM·패럴랙스 모두 구독(Flow/Gemini/NotebookLM)만으로 동작합니다. 키는 구독 한도가 소진됐을 때 *승인 후* 이어서 만드는 폴백에만 쓰입니다.

**Q. 이미지가 가끔 거절되는데 계정이 막힌 건가요?** 아닙니다. 짧은 간격의 연속 제출에서 나오는 일시적 제한이고, 시간이 지나면 풀립니다. gemflow는 더 이상 이를 계정 차단으로 저장하지 않습니다.

**Q. Flow 화면의 14종 비율과 1K/2K 선택은요?** gflow 명령이 아직 5종 비율만 받고 해상도 옵션이 없어서 gemflow도 그만큼만 지원합니다. 해상도는 `gemflow upscale`로 올립니다.

**Q. 패럴랙스 레이어를 한 장에서 나눌 수 있나요?** 장면 한 장을 만든 뒤 `gemflow extract`로 분리하면 됩니다. `parallax build`는 현재 배경판+투명 중경·전경을 각각 생성하는 방식입니다.

**Q. 결과가 어디에 저장되나요?** `~/gemflow-output/<image|video|music|studio|extract|upscale>/<날짜>/`. 상태 DB는 `~/.local/state/gemflow/gemflow.db`.
