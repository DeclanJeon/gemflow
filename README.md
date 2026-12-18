<p align="center">

> **0.8.0:** gflow-cli is gone, but gemflow drives **flow.google.com** itself (human-paced browser automation, `providers/flow_web/`, see `docs/flow-web-recon.md`). Images and video go to Flow first and continue on the Gemini **Agent** page (`gemini.google.com/agent`) when Flow is blocked. Local files are attached by copy/paste. Sections below that mention gflow commands are historical.

  <img src="docs/assets/banner.png" alt="gemflow — Flow Music·Flow·Gemini 구독 한도를 먼저 쓰는 음악 · 이미지 · 영상 생성기" width="100%">
</p>

<p align="center">
  <img alt="python" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="tests" src="https://img.shields.io/badge/tests-508%20passed-3fb950?logo=pytest&logoColor=white">
  <img alt="Gemini" src="https://img.shields.io/badge/Gemini-subscription--first-8E75B2?logo=googlegemini&logoColor=white">
  <img alt="Google Flow" src="https://img.shields.io/badge/Google%20Flow-via%20gflow-ff8a3d">
  <img alt="MCP" src="https://img.shields.io/badge/MCP-stdio-7c5cff">
  <img alt="platform" src="https://img.shields.io/badge/platform-Linux-FCC624?logo=linux&logoColor=black">
  <img alt="status" src="https://img.shields.io/badge/status-v0.6.0-d946ef">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-3fb950">
</p>

<p align="center">
  <b>이미 내고 있는 Flow Music·Google Flow·Gemini 구독의 생성 한도를 터미널과 에이전트에서 최대한 쓰고,<br>
  이미지·영상 한도가 떨어지면 <u>사용자가 승인한 경우에만</u> AI Studio API로 이어서 만듭니다.</b>
</p>

<p align="center">
  <a href="docs/GUIDE.md"><b>📘 사용 가이드</b></a> ·
  <a href="#-이번-업데이트-v060">이번 업데이트</a> ·
  <a href="#-한눈에-보기">한눈에 보기</a> ·
  <a href="#-이렇게-쓴다">이렇게 쓴다</a> ·
  <a href="#-처리-순서">처리 순서</a> ·
  <a href="#-비용-승인">비용 승인</a> ·
  <a href="#-빠른-시작">빠른 시작</a> ·
  <a href="#-mcp-에이전트용">MCP</a> ·
  <a href="#-gflow-자동-업데이트">자동 업데이트</a>
</p>

---

## 🆕 이번 업데이트 (v0.6.0)

> 자세한 사용법은 **[📘 사용 가이드](docs/GUIDE.md)**, 전체 변경 내역은 [CHANGELOG](CHANGELOG.md).

| 버전 | 내용 |
|---|---|
| **0.6.0** | 기본 이미지 경로 변경 — **Gemini 웹 우선 → Flow(gflow) 폴백**, 영상은 계속 Flow/gflow 우선 |
| **0.5.1** | live 테스트 수정 — Flow Music 실제 template/계약과 provenance sidecar, Pomelli two-phase Confirm·pending 판정, judge `.env` 키 인식 |
| **0.5.0** | live 표면 보강 — opt-in LLM judge, Stitch 공식 MCP, Pomelli campaign 표면, Flow Music stems/template music video 실행기 |
| **0.4.0** | 생성 오케스트레이션 — `campaign`/`site` spec pipeline, deterministic `eval`, Flow Music 고급 작업 fail-closed 표면 |
| **0.3.0** | `gemflow extract` — Flow **Image Extract**(Nano Banana 3)로 이미지를 배경판 + 투명 레이어로 분리 · MCP `gemflow_image_extract` |
| 0.2.2 | gflow MCP 프로세스도 **하나만** 공유(`/gflow/mcp`) · 죽으면/업데이트되면 자동 재시작 |
| 0.2.1 | `gemflow mcp --transport http` — 에이전트 세션이 몇 개든 MCP 서버 **1개**로 운영(루프백 전용, DNS 리바인딩 방지) |
| 0.2.0 | 계정 **차단 저장 제거**(거절은 그 작업만 실패 + 대기 안내) · 이미지·영상 **Flow 전용** · 기본 **Nano Banana 3** · `--transparent`·`--thinking`·`--project`·`--character`·UUID 참조 · `upscale` · `make`(NotebookLM) · `parallax` |

**0.1.x에서 올라올 때**: `gemflow unblock`이 없어졌고(차단을 저장하지 않음), 영상은 Gemini 웹으로 넘어가지 않습니다. 현재 기본 이미지 경로는 Gemini 웹 우선, 안 되면 Flow입니다. 설정 파일을 직접 고쳤다면 `[order]`를 확인하세요.

## ✨ 한눈에 보기

| | |
|---|---|
| 🎵 **음악** | Flow Music에서 먼저 만들고, 크레딧이 없으면 Gemini 웹으로 내려갑니다. A/B 결과는 둘 다 저장합니다. |
| 🖼️ **이미지** | **Gemini 웹(gemini.google.com) 우선, 안 되면 Flow(gflow).** 한 장씩 만들거나 한 번에 여러 장 만들 때도 같은 순서입니다. 모델 지정(`--model`/`--pro`), 사고 수준, 투명 배경(`--transparent`), 참조 최대 14장, 저장 캐릭터(`@이름`), 2K/4K 업스케일(`gemflow upscale`) 같은 Flow 전용 기능은 Flow로 바로 갑니다. |
| 🎬 **영상** | **flow.google.com/Flow 우선**(gflow 로직, Omni 1.2 Flash). 시작 프레임(`--initial-frame`)과 참조 이미지(r2v)도 지원합니다. |
| 📚 **NotebookLM** | `gemflow make "이 소재로 흑백만화 만들어줘"` 한 문장으로 만화·팟캐스트·영상 개요·슬라이드·인포그래픽·보고서·퀴즈·플래시카드·마인드맵·데이터 표를 만듭니다(중단돼도 이어서 진행). |
| 🧩 **레이어 분리** | `gemflow extract`가 이미지를 배경판 + 투명 레이어 PNG로 나눕니다(Flow Image Extract, Nano Banana 3). |
| 🌄 **패럴랙스 사이트** | `gemflow parallax`가 Flow의 투명 레이어(배경·중경·전경)로 스크롤 연동 2.5D 사이트를 만듭니다. API 키·비용 승인이 필요 없습니다. |
| 🧭 **캠페인·랜딩 pipeline** | `gemflow campaign`이 이미지·영상·음악 에셋 묶음을, `gemflow site`가 정적 랜딩페이지를 spec 기반으로 만듭니다. `plan`/`--dry-run`은 생성하지 않습니다. |
| 🧪 **eval + opt-in judge** | `gemflow eval`은 deterministic 검사가 기본이고, `--judge`를 명시할 때만 Gemini multimodal judge를 호출합니다. |
| 🎛️ **Flow Music 고급 작업** | `music-stems --execute`와 template 기반 `music-video --execute`는 계약 통과 시 실제 실행합니다. `edit`/`cover`/`extend`는 아직 fail-closed입니다. |
| 🛡️ **비용 승인 게이트** | 유료 API 호출은 **요청 1건당 승인 1건, 호출 1회**입니다. 비대화형이면 호출하지 않고 승인 요청만 냅니다. |
| 👥 **여러 계정, 우선순위 순서** | 등록한 계정의 구독 경로를 첫 계정부터 모두 쓴 뒤 다음 계정으로 넘어갑니다. 계정 이름은 코드에 박혀 있지 않습니다. |
| 🔌 **CLI + MCP** | 사람은 `gemflow`로, 에이전트는 MCP 도구로 씁니다(생성·승인·작업·레이어 분리·NotebookLM·패럴랙스). 세션이 많으면 HTTP **중앙 서버 1개**로 운영합니다. |
| 🔄 **gflow 자동 업데이트** | GitHub에 새 릴리스가 나오면 설치하고 점검합니다. 실패하면 이전 버전으로 되돌립니다. |
| 📊 **사용량·비용 기록** | 구독 사용 건수, Flow 크레딧, API 달러를 모두 남깁니다. |

> **gflow는 gemflow와 함께 설치됩니다.** 따로 설치할 필요가 없습니다. gflow 코드를 복사하거나 고쳐 쓰지 않고 `--json` 출력만 읽기 때문에, gflow가 업데이트되어도 그대로 따라갑니다.

## 🖼️ 이렇게 쓴다

실제로 실행한 화면입니다(경로의 홈 폴더만 `~`로 바꿨습니다).

### 🖼️ 이미지

<p align="center"><img src="docs/assets/screens/01-image.png" alt="gemflow image" width="92%"></p>

### 🎵 음악

<p align="center"><img src="docs/assets/screens/02-music.png" alt="gemflow music" width="92%"></p>

### 🎬 영상 (Flow)

<p align="center"><img src="docs/assets/screens/03-flow-video.png" alt="gemflow video" width="92%"></p>

### 🧩 이미지 레이어 분리 (Image Extract)

```bash
gemflow extract poster.png --layers 4          # 로컬 이미지 (또는 Flow 미디어 UUID)
```

<p align="center"><img src="docs/assets/samples/extract-layers.jpg" alt="배경판과 투명 레이어 3장, 맨 오른쪽은 겹친 결과" width="760"></p>

- Flow의 Nano Banana 3 도구 **Image Extract**를 그대로 호출합니다. 결과 폴더(`<출력폴더>/extract/<날짜>/`)에 `00_background.png`(불투명 배경판), `01_layer.png`…(같은 캔버스 크기의 투명 PNG, 뒤→앞), 겹친 `preview.png`, 미디어 ID·알파 검사가 든 `layers.json`이 생깁니다.
- `--layers 2~8`로 개수를, `--prompt`로 나눌 요소를 정할 수 있고, 생략하면 Flow가 정합니다. 1~2분 걸립니다.
- 방식: 도구는 Flow 화면 안의 앱(applet)이라 gflow 명령이 없습니다. gemflow가 **gflow 프로필**의 Chrome으로 Image Extract를 열고, 도구가 쓰는 `flow-sdk`(`Flow.upload` → `Flow.generate.imageLayers` → `Flow.media.getUrl`)를 앱 프레임 안에서 직접 호출합니다. gflow와 같은 프로필 잠금을 써서 동시에 돌지 않습니다.
- 이 계정에서 Flow → 도구 → 템플릿에 **Image Extract**가 보여야 합니다(Nano Banana 3 도구는 계정별 순차 제공). 템플릿 ID가 바뀌면 `flow_image_extract_tool`로 지정합니다. 패럴랙스의 레이어를 "한 장 생성 → 분리"로 만들 때도 쓸 수 있습니다.

### 📚 NotebookLM 만들기

<p align="center"><img src="docs/assets/samples/comic-bw.jpg" alt="gemflow make 흑백 만화" width="300"></p>

```bash
gemflow make "이 소재로 흑백만화를 세로로 한 페이지 만들어줘" --text "소재 본문"      # 만화 PDF (+ 흑백 PDF)
gemflow make "팟캐스트를 토론 형식으로 만들어줘" --url https://example.com/article     # 오디오 개요 m4a
gemflow make "슬라이드로 정리해줘" --file report.pdf                                  # 슬라이드 PDF
```

- 요청문의 키워드로 산출물 종류와 옵션(스타일·길이·방향·형식)을 정합니다. 종류를 직접 고르려면 `--kind`.
- **흑백 만화**: NotebookLM은 흑백 지시(focus)를 무시하고 컬러로 그리는 것이 실측으로 확인되어, gemflow가 PDF를 로컬에서 회색조·고대비로 변환한 `*_bw.pdf`를 원본 컬러와 함께 저장합니다(`pdftoppm` 필요: `sudo apt install poppler-utils`). 먹선·스크린톤을 새로 그리는 것은 아닙니다.
- 몇 분 걸리는 작업은 단계마다 상태를 저장합니다. `--no-wait`로 요청만 하고 `gemflow studio list` · `gemflow studio resume <job>`으로 이어서 진행합니다.
- 준비: `uv tool install notebooklm-mcp-cli` → `nlm login`. Comic은 Google이 계정별로 순차 제공하는 기능이라 계정에 따라 안 보일 수 있습니다.

### 🌄 패럴랙스 사이트

<p align="center"><img src="docs/assets/samples/parallax-layers.jpg" alt="배경·중경·전경 투명 레이어를 합친 장면" width="560"></p>

```bash
gemflow parallax plan "제주 새벽 숲길" --scenes 5 --out spec.json   # 장면 스펙 초안 (문구·프롬프트를 고칠 것)
gemflow parallax build spec.json --out ./site --dry-run            # 호출 계획만 확인
gemflow parallax build spec.json --out ./site                      # 배경 → 투명 레이어 → WebP → index.html
```

- Google의 `nano-banana-parallax` 워크플로를 Flow 전용으로 구현했습니다. 장면마다 배경판(16:9)을 만든 뒤, 그 판을 참조해 중경·전경을 **투명 PNG**로 만들고 알파를 검사합니다(투명 25% 미만이면 재시도).
- 사이트는 정적 `index.html` + `assets/*.webp`입니다. 스크롤에 따라 층마다 속도가 달라지고, 표지 제목은 배경과 전경 사이에 끼워 깊이를 줍니다. `prefers-reduced-motion`이면 움직이지 않습니다.
- 제출 사이에 간격을 두므로 장면이 많으면 오래 걸립니다. Flow가 거절하면 기다렸다가 같은 명령을 다시 실행하면 만든 레이어는 건너뛰고 이어갑니다.

### 만들어진 결과물

위 명령들로 실제로 받은 파일입니다.

<table align="center">
  <tr>
    <td align="center"><img src="docs/assets/samples/duck.jpg" width="220"><br><sub>🖼️ <code>gemflow image</code><br>Gemini 웹 · 2048px</sub></td>
    <td align="center"><img src="docs/assets/samples/cloud.jpg" width="220"><br><sub>🖼️ <code>gemflow image</code><br>Gemini 웹</sub></td>
    <td align="center"><img src="docs/assets/samples/balloon.gif" width="300"><br><sub>🎬 <code>gemflow video</code><br>Flow · 4초 720p · 12 크레딧 (<a href="docs/assets/samples/balloon.mp4">mp4</a>)</sub></td>
  </tr>
  <tr>
    <td colspan="3" align="center"><img src="docs/assets/samples/waveform.png" width="560"><br><sub>🎵 <code>gemflow music</code> — Gemini 웹 · 44.1 kHz MP3 · 약 1분 (<a href="docs/assets/samples/lofi.mp3">▶ lofi.mp3</a>)</sub></td>
  </tr>
</table>

## 🔁 처리 순서

**config.toml `order`가 우선순위의 정본입니다** (provider-major: 한 공급자를 모든 계정에서 시도한 뒤 다음 공급자로).
기본값은 **이미지 = Gemini 웹, 안 되면 Google Flow / 영상 = Google Flow(gflow) 우선, 음악 = Flow Music, 안 되면 Gemini 웹**입니다. 음악은 Gemini 웹까지 실패하면 종료하고 유료 API로 넘어가지 않습니다.

```mermaid
flowchart LR
    R(["요청<br/>music · image · video"]) --> K{"종류"}
    K -->|music| FM["🎵 Flow Music<br/>계정 1 → 계정 2"]
    FM -->|"크레딧 소진 · 미지원"| M1["Gemini 웹<br/>계정 1 → 계정 2"]
    M1 -->|"한도 소진"| H[("보류 held<br/>종료 코드 21")]
    K -->|image| G1["🖼️ Gemini 웹<br/>계정 1 → 계정 2"]
    G1 -->|"소진 · 미지원 · 로그인/화면/일시 오류"| F1["🖼️🎬 Flow(gflow)<br/>계정 1 → 계정 2"]
    K -->|video| F1
    F1 -->|"한도 소진"| A{{"🛡️ 승인 게이트"}}
    A -->|"승인 1건 = API 1회"| API["API<br/>Nano Banana · Omni"]
    A -->|"거절 · 비대화형"| H
    FM -->|성공| S[("파일 + .json 사이드카<br/>사용량·비용 기록")]
    F1 -->|"거절"| W["그 작업만 실패 + 대기 안내<br/>(차단 저장 없음)"]
    F1 -->|성공| S
    G1 -->|성공| S
    M1 -->|성공| S
    API -->|성공| S
```

| 종류 | 1순위 | 2순위 | 대체 (승인 필요, 과금) |
|---|---|---|---|
| 🎵 음악 | **Flow Music**(계정 1 → 계정 2) | Gemini 웹(구독 한도, 과금 없음) | 없음 — 실패 시 종료 |
| 🖼️ 이미지 | **Gemini 웹**(계정 1 → 계정 2; 한 장·여러 장 모두) | **Flow**(gflow, 기본 **Nano Banana 3**; `--model`/`--pro`/`--thinking`/`--transparent`·`--project`·`--character`·Flow 미디어 UUID 참조는 처음부터 Flow) | Nano Banana 3 API(승인 후) |
| 🎬 영상 | **Flow**(flow.google.com, gflow 로직; 계정 1 → 계정 2) | 없음(Flow 우선) | Gemini Omni 1.2 Flash (720p 기준 약 $0.07/초) |

- `gemflow routes` — 지금 설정에서 각 종류가 실제로 어떤 순서로 시도되는지, 어느 경로가 지금 불가한지(키 없음 등)를 **생성 없이** 보여줍니다.
- 음악은 Flow Music 크레딧이 소진되거나 요청을 지원하지 않으면 Gemini 웹으로 내려가고, Gemini 웹까지 실패하면 종료합니다. 음악의 유료 API fallback은 없습니다.
- 다음 경로로 넘어가는 경우는 **한도 소진**, **미지원 요청**, 그리고 **앞 순서의 과금 경로가 사용 불가**한 경우입니다. 이미지는 여기에 더해 앞 구독 경로의 로그인 만료·화면 변경·일시 오류·차단도 다음 구독 경로로 넘어갑니다.
- Google이 Flow 제출을 **거절**(`PUBLIC_ERROR_UNUSUAL_ACTIVITY` 등)하면 그 작업만 종료 코드 10으로 실패하고 "수십 분~몇 시간 뒤 풀림, 그동안 연속 제출 금지, `gemflow retry <job>`"을 안내합니다. 계정 차단을 저장하지 않으므로 다음 작업은 그대로 다시 시도합니다(예전의 `unblock` 명령은 없어졌습니다).
- 이미지가 Flow 화면 선택자 변경(`ui-selector-drift`)으로 실패하면, 과금이 없었던 경우에 한해 **보이는 브라우저(headed)로 1회 자동 재시도**합니다(`flow_headed_retry`). 같은 계정의 Flow 제출 사이에는 **최소 간격**(`flow_submit_gap_s`, 기본 30~60초)을 둡니다.
- 이미지는 Gemini 웹의 로그인 만료·화면 변경·일시 오류·차단 때 Flow로 넘어갑니다(반대로 Flow가 먼저인 사용자 지정 순서에서는 Gemini 웹으로 넘어갑니다). 두 구독 경로가 모두 실패하면 첫 구독 경로의 원래 오류를 보고합니다. 콘텐츠 거절과 영상·음악의 그 밖의 문제는 다른 경로로 넘어가지 않고 멈춥니다.
- 순서 바꾸기: `~/.config/gemflow/config.toml`에 `[order]` / `[metered]`를 적으면 됩니다(예: 음악을 무료로만 쓰려면 `music = ["gemini_web"]`).

## 🛡️ 비용 승인

이미지·영상은 구독 한도가 떨어지면 유료 API로 이어서 만들 수 있지만, **승인 없이는 단 한 번도 호출하지 않습니다.** 음악에는 유료 API fallback이 없습니다.

<p align="center"><img src="docs/assets/screens/04-approval.png" alt="needs_approval" width="80%"></p>

위 화면은 `--json`(비대화형)으로 실행했을 때입니다. API 호출도 과금도 없이 승인 요청만 만들고 **종료 코드 20**으로 끝납니다. 진행하려면 `gemflow approve d7e2b7a49831`을 실행합니다.

- **터미널(TTY)**: 예상 비용을 보여 주고 `진행할까요? [y/N]`라고 묻습니다.
- **승인은 요청 1건 · 호출 1회 · 15분**입니다. 요청 내용(참조 파일 포함)이 바뀌거나 이미 사용했으면 무효입니다.
- 승인된 호출이 시간 초과 등으로 끝나도 **재시도하지 않고**, 지출 기록에 "과금 여부 불명"으로 남깁니다.
- **MCP**: 에이전트는 사용자에게 모델과 예상 비용을 보여 주고 동의를 받은 뒤에만 `gemflow_approve`를 호출해야 합니다.

## 🚀 빠른 시작

필요한 것: Python 3.12+, [uv](https://docs.astral.sh/uv/), 시스템 Chrome, Gemini 유료 플랜 Google 계정. [gflow](https://github.com/ffroliva/gflow-cli)(Google Flow 드라이버)는 gemflow의 의존성이라 **함께 설치**됩니다.

> 처음에는 등록된 계정이 **하나도 없습니다.** 계정 이름은 아무 이름이나 쓸 수 있고(영문·숫자·`-`·`_`, 32자까지) `~/.config/gemflow/accounts.toml`에 저장됩니다.

```bash
# 1. 설치 — gflow도 같은 환경에 함께 설치됩니다
uv tool install git+https://github.com/DeclanJeon/gemflow
#    (개발용: git clone 후 `uv tool install -e .`)

# 2. 계정 등록 — 먼저 등록한 계정이 우선순위가 높습니다
gemflow auth flow --account main      # Flow(gflow) 로그인: 브라우저 창에서 Google 계정으로 로그인
gemflow auth import --account main    # 그 로그인 세션을 Gemini 웹 프로필로 복사
gemflow auth import --account main --surface flow_music   # Flow Music 프로필 초기 복사
gemflow auth login --account main --surface flow_music    # Flow Music OAuth/동의를 한 번 완료
gemflow flowmusic recon --account main                   # UI 계약 학습 (생성·크레딧 없음)
gemflow accounts list
#    이미 gflow를 쓰고 있다면 위 첫 줄은 건너뛰고 import만 하면 됩니다.
#    계정 이름과 gflow 프로필 이름이 다르면: gemflow auth import --account main --gflow-profile work

# 3. 점검 (한도·비용을 쓰지 않음)
gemflow doctor
gemflow flowmusic doctor --account main

# 4. 만들어 보기
gemflow music "비 오는 밤의 로파이 피아노" --clip

# 5. (선택) gflow 자동 업데이트 타이머
gemflow updater install
```

### AI Studio API 키 (선택)

키가 없으면 이미지·영상 구독 한도가 떨어졌을 때 **보류(21)** 상태로 멈춥니다. 음악은 키와 무관하게 API fallback이 없습니다.

```bash
mkdir -p ~/.config/gemflow && echo 'GEMINI_API_KEY=...' > ~/.config/gemflow/.env && chmod 600 ~/.config/gemflow/.env
```

## 🧰 명령어

```bash
gemflow music "비 오는 밤의 로파이 피아노" [--clip] [--json]
gemflow image "노란 고무 오리" --aspect 1:1 -n 2 [--ref a.png|<Flow 미디어 UUID>] [--pro]
#   Flow 전용 옵션은 Flow로 바로 감: --model/--pro/--thinking/--transparent(투명 배경 RGBA PNG, 알파 검사)
#   --project <Flow 프로젝트>  --character <저장 캐릭터 ID>  프롬프트에 @이름 (참조는 최대 14장)
gemflow upscale <media_id> --scale 2k|4k   # Flow가 만든 이미지 업스케일 (media_id = 결과 .json의 meta.media_ids)
gemflow extract photo.png [--layers 4] [--prompt "하늘, 산, 집, 사람으로 나눠줘"]   # 이미지 → 배경판 + 투명 레이어 PNG
gemflow video "파도치는 해변 드론샷" --aspect 16:9 --duration 8 [--initial-frame f.png] [--model veo-lite]
#   공통 옵션: --via flow|flow_music|gemini_web|api   --account NAME   --json

# Flow 크레딧 없이 조립: 클립 + 생성된 음악 + 내레이션 → MP4 (로컬 ffmpeg/PyAV)
gemflow compose a.mp4 b.mp4 --music bgm.mp3 --out-file final.mp4
gemflow compose clip.mp4 --music-prompt "잔잔한 피아노 BGM" --voiceover-text nar.txt
gemflow compose clip.mp4 --music bgm.mp3 --music-volume 0.2 --no-duck
#   결과 옆에 <파일>.json 사이드카: 입력 클립·음악·내레이션의 sha256, 믹스 값, 실제 gflow 명령

gemflow approve <approval_id>    # 승인 대기 중인 API 생성을 1회 실행
gemflow routes [--json]          # 지금 설정의 시도 순서·불가 사유 (생성 없음)
#   --model: 모델 직접 지정 (Flow 별칭 veo-lite/veo-fast/omni-1.2-flash/nano2/nano-pro, 또는 API 모델 id)
#   이미지 기본값: Flow의 Nano Banana 3(`nano3`). 설정 `flow_image_model = "latest"`면 gflow 카탈로그의 최신 모델
gemflow jobs | show <id> | retry <id> | quota | spend | usage [--days 7]

# NotebookLM: 한 문장으로 만들기 (nlm 필요: uv tool install notebooklm-mcp-cli && nlm login)
gemflow make "이 소재로 흑백만화를 세로로 한 페이지 만들어줘" --text "소재 본문" [--url … --youtube … --file x.pdf --notebook ID]
gemflow make "팟캐스트를 토론 형식으로 만들어줘" --url https://example.com/article
#   만화·팟캐스트·영상 개요·슬라이드·인포그래픽·보고서·퀴즈·플래시카드·마인드맵·데이터 표 (--kind로 직접 지정)
#   --no-wait: 요청까지만 하고 끝냄 → gemflow studio list / resume <job>  (이미 만든 산출물은 다시 만들지 않음)

# 패럴랙스 사이트 (Flow Nano Banana 3 투명 레이어, API 키·비용 승인 없음)
gemflow parallax plan "제주 새벽 숲길" --scenes 5 --out spec.json   # 장면 스펙 초안 → 문구·프롬프트를 고친다
gemflow parallax build spec.json --out ./site [--dry-run]          # 배경 → 투명 레이어(알파 검사·재시도) → WebP → index.html

# 생성 오케스트레이션/평가 (plan·validate·dry-run은 생성 없음)
gemflow campaign plan "제품 런칭" --out campaign.json
gemflow campaign build campaign.json --out ./campaign --dry-run
gemflow site plan "AI 음악 앱" --sections 4 --out site.json
gemflow site build site.json --out ./landing --dry-run
gemflow eval validate eval-suite.json
gemflow eval plan eval-suite.json
gemflow eval run eval-suite.json --out ./evals/run1                 # dry-run
gemflow eval run eval-suite.json --out ./evals/run2 --execute       # 명시 시에만 생성
gemflow eval run eval-suite.json --out ./evals/reuse --artifacts ./artifacts
gemflow eval run eval-suite.json --artifacts ./artifacts --judge      # 명시 시에만 LLM judge 호출

# Stitch/Pomelli live 표면 (Stitch는 STITCH_API_KEY 또는 STITCH_ACCESS_TOKEN 필요)
gemflow stitch list-projects
gemflow stitch generate --project-id <id> --prompt "landing page" --out ./stitch
gemflow pomelli campaign "campaign brief" --out ./pomelli --execute

# Flow Music 고급 작업 (기본 dry-run/fail-closed, --execute만 서버 작업 시작)
gemflow music-edit <song> "베이스를 더 펀치하게" [--json]
gemflow music-cover <song> --style "acoustic folk"
gemflow music-extend <song> --part outro
gemflow music-stems <song-url-or-uuid> --execute --out ./stems
gemflow music-video <song-url-or-uuid> "Simple" --execute --out ./video
gemflow accounts list | add NAME [--gflow-profile P] | remove NAME   # 계정 등록 관리 (순서 = 우선순위)
gemflow auth import --account NAME       # Gemini 웹: 로그인된 gflow 프로필 복사 + 계정 등록
gemflow auth login --account NAME        # Gemini 웹: 직접 로그인 (Chrome 창) + 계정 등록
gemflow auth import --account NAME --surface flow_music   # Flow Music용 프로필 초기 복사
gemflow auth login --account NAME --surface flow_music    # Flow Music 직접 로그인
gemflow flowmusic recon --account NAME   # Flow Music UI 계약 학습 (생성 없음)
gemflow flowmusic doctor --account NAME  # Flow Music 프로필·계약 점검
gemflow auth status [--account NAME]     # 로그인 상태 확인 (--surface flow_music 가능)
gemflow doctor [--live]
gemflow updater run|status|rollback|unblock <v>|install|uninstall   # 여기 unblock은 gflow 버전 차단 해제
```

**종료 코드**: 0 성공 / 2 사용법 / 3 로그인 / 4 진행 중(백그라운드) / 10 차단 / 20 승인 필요 / 21 모든 경로 소진·보류 / 23 화면·계약 변경 / 30 콘텐츠 거절 / 40 일시 오류

## 🔌 MCP (에이전트용)

<p align="center"><img src="docs/assets/screens/07-mcp.png" alt="MCP tools" width="80%"></p>

pi, Claude Code 같은 MCP 클라이언트의 설정에 추가합니다.

```json
"gemflow": { "command": "/home/<you>/.local/bin/gemflow", "args": ["mcp"], "timeout": 300 }
```

**중앙 서버 1개로 운영(권장)**: stdio 방식은 에이전트 세션마다 서버 프로세스가 하나씩 뜹니다. 세션이 많으면 HTTP로 한 번만 띄우고 모든 에이전트가 URL로 접속하세요. 작업 스레드·패럴랙스 빌드·Flow 제출 간격이 한 프로세스에서 공유되고, 세션을 닫아도 진행 중인 작업이 끊기지 않습니다.

```ini
# ~/.config/systemd/user/mcp-gemflow.service  →  systemctl --user enable --now mcp-gemflow
[Service]
ExecStart=%h/.local/bin/gemflow mcp --transport http --host 127.0.0.1 --port 18792
Restart=on-failure
[Install]
WantedBy=default.target
```

```json
"gemflow": { "url": "http://127.0.0.1:18792/mcp", "timeout": 300 }
```

루프백 주소에만 바인딩하고, Host/Origin이 다른 요청(DNS 리바인딩)은 거부합니다(421/403).

**gflow MCP도 같은 서버에서 1개만**: gflow MCP는 stdio 전용이라 세션마다 따로 떴습니다. http 모드의 gemflow는 `gflow mcp run` 프로세스를 **하나만** 띄워 `/gflow/mcp`로 내보냅니다(도구 35개, 이름 그대로). 에이전트 설정의 gflow 항목을 URL로 바꾸면 됩니다. 같은 Flow 프로필을 여러 세션이 동시에 잡아 생기던 `ProfileLockedError`도 줄어듭니다. gflow 프로세스가 죽으면 다음 호출에서 다시 띄우고, gemflow 업데이터가 gflow를 새 버전으로 설치하면 진행 중인 호출이 없을 때 새 버전으로 갈아탑니다. 끄려면 `--no-gflow`.

```json
"gflow": { "url": "http://127.0.0.1:18792/gflow/mcp", "timeout": 1800 }
```

- 도구: `gemflow_music|image|video|image_upscale|image_extract|approve|job|retry|quota|usage|spend`, NotebookLM `gemflow_make|studio_job|studio_list`, 패럴랙스 `gemflow_parallax_plan|build|status`, 오케스트레이션 `gemflow_eval_validate|eval_plan|eval_run` `gemflow_campaign_plan|campaign_build` `gemflow_site_plan|site_build`, live 표면 `gemflow_stitch_*` `gemflow_pomelli_campaign`, Flow Music 고급 표면 `gemflow_music_edit|music_cover|music_extend|music_stems|music_video`.
- 생성 도구는 결과가 나올 때까지 최대 150초 기다립니다. 그 안에 끝나지 않으면 `status: running`과 `job_id`를 돌려주므로, `gemflow_job`으로 이어서 확인하면 됩니다.
- 같은 요청이 이미 진행 중이면 새로 만들지 않고 기존 `job_id`를 돌려줍니다(한도 중복 소모 방지).
- 클라이언트 연결이 끊겨도 진행 중인 생성은 끝까지 진행되고 결과는 DB와 파일에 남습니다.

## 🔄 gflow 자동 업데이트

systemd 사용자 타이머 `gemflow-gflow-update.timer`가 30분마다 실행됩니다. gemflow와 함께 설치된 gflow를 같은 환경 안에서 올립니다(`uv pip install gflow-cli==X`). 설정에서 `gflow_bin`으로 다른 gflow를 지정했거나 따로 설치된 gflow를 쓰면 그쪽(`uv tool install`)을 올립니다.

```mermaid
flowchart TD
    T(["⏱️ systemd 타이머 · 30분"]) --> G{"GitHub에<br/>새 릴리스?"}
    G -->|없음| Z([종료])
    G -->|있음| P{"PyPI에도<br/>올라왔나?"}
    P -->|아니오| Z
    P -->|예| W{"작업 중?<br/>gemflow · gflow 생성 · 프로필 잠금"}
    W -->|예| D([다음 회차로 미룸])
    W -->|아니오| I["gflow-cli==X 설치<br/>(gemflow 환경 안)"]
    I --> V{"과금 없는 점검 6가지"}
    V -->|통과| OK(["✅ 알림: 업데이트 완료"])
    V -->|실패| R["이전 버전 재설치<br/>+ 해당 버전 차단 + 알림"]
```

점검 항목은 설치된 버전, 사용하는 명령 옵션의 존재, `auth status`, `capabilities`, 오류 JSON 형식, 모델 목록(이미지·영상 고정 모델 포함)입니다. 업데이터가 설치 도중 죽어도 다음 실행에서 재검증하거나 이전 버전으로 복구합니다. 설치한 지 72시간 안에 Flow 작업이 실패하면 오류 메시지에 `gemflow updater rollback` 안내가 함께 나옵니다.

## 📊 사용량·비용 기록과 점검

끝난 작업은 모두 기록됩니다. 구독 경로로 만든 건수, Flow 크레딧(견적), API 달러(실제 토큰 사용량 기반, 없으면 추정)를 남기고, 결과 파일의 `.json` 사이드카에도 비용(`cost_usd`, `cost_status`)과 `flow_credits`가 들어 있습니다.

<p align="center"><img src="docs/assets/screens/05-status.png" alt="usage, quota, jobs" width="88%"></p>

<p align="center"><img src="docs/assets/screens/06-doctor.png" alt="doctor, updater status" width="88%"></p>

- `gemflow usage --days 7`(MCP: `gemflow_usage`)로 경로별 합계를, `gemflow spend`로 이번 달 API 지출만 봅니다.
- 한도 소진은 **경로 + 종류별**로 기억합니다(예: `gemini_web:main:video`). 영상 한도가 떨어져도 같은 계정의 음악·이미지는 계속 시도합니다.
- 업데이트가 설치 중일 때 새 생성 작업은 최대 15분 기다립니다. 비용 승인(`approve`)은 업데이트와 상관없이 바로 실행됩니다.

## ⚙️ 저장 위치와 설정

| | |
|---|---|
| 결과물 | `~/gemflow-output/<종류>/<날짜>/` (파일마다 `.json` 사이드카: 프롬프트, 경로, 비용, 승인 정보, 가사 등) |
| 상태 DB | `~/.local/state/gemflow/gemflow.db` |
| Chrome 프로필 | `~/.local/share/gemflow/profiles/` |
| 계정 | `~/.config/gemflow/accounts.toml` (`gemflow accounts`가 관리) |
| 설정 | `~/.config/gemflow/config.toml` (경로 순서, 모델 등. 같은 키는 accounts.toml보다 우선) |
| 가격표 | `~/.config/gemflow/pricing.toml` |
| 환경변수 | `GEMFLOW_HOME`(모든 경로를 한 폴더 아래로), `GEMINI_API_KEY` |

## 🧪 실측 메모 (2026-12-02)

실제로 돌려 보고 알게 된 것들입니다.

### Google Flow
- **`PUBLIC_ERROR_UNUSUAL_ACTIVITY`는 일시적인 속도 제한입니다.** 같은 프로필로 이미지를 1~2분 간격으로 20번 넘게 성공한 직후 거절된 사례가 있었고(과금 없음), 곧 다시 통과합니다. 예전 버전은 이 거절을 계정 차단으로 저장해서 gflow는 되는데 gemflow만 안 되는 것처럼 보였습니다. 0.2.0부터는 차단을 저장하지 않고, 그 작업만 실패시키며 대기를 안내합니다. 연속 제출을 줄이려고 Flow 제출 사이 간격(`flow_submit_gap_s`)을 둡니다.
- **Nano Banana 3는 프롬프트만으로 진짜 투명 배경(RGBA PNG)을 만듭니다.** 2048² 결과에서 투명 영역 60~96%를 실측했습니다. 이 값으로 `--transparent`와 패럴랙스의 알파 검사를 합니다.
- **헤드리스에서 이미지 비율 선택이 실패할 때가 있습니다**(`ui-selector-drift`). 같은 명령을 headed로 돌리면 성공해서, 과금이 없었던 경우에 한해 headed로 1회 자동 재시도합니다(`flow_headed_retry`).
- Flow 화면에는 비율 14종과 1K/2K 선택이 있지만 gflow 명령이 아직 5종 비율만 받고 해상도 옵션이 없어서, gemflow도 그만큼만 지원합니다.
- Nano Banana Pro는 12월 22일 지원 중단 예정이라 `--pro`를 쓰면 경고를 표시합니다.
- **영상 모델은 고정합니다.** `--model`을 넘기지 않으면 gflow가 계정의 Flow 화면에 마지막으로 선택된 모델을 쓰고, 그 모델이 지원하는 길이가 달라 실패할 수 있습니다. 기본값은 `omni-1.2-flash`(3~15초)이고 `config.toml`의 `flow_video_model`로 바꿀 수 있습니다.

### Gemini 웹
- **모델 모드를 고정합니다.** 입력창의 모델 모드(자동 모드 / 일상생활 지원 Hydrogen / 심층 분석 Neon / 코드 및 복잡한 작업 카본)는 계정에 저장되는데, "심층 분석(Neon)"일 때는 음악·영상 도구가 동작하지 않았습니다("오디오 파일을 직접 생성하는 기능을 사용할 수 없어…"). gemflow는 생성 전에 `gemini_web_mode`(기본 "자동 모드")로 바꾸고, 끝나면 원래 모드로 되돌립니다. 끄려면 `config.toml`에 `gemini_web_mode = ""`.
- **서버 용량 부족**: Gemini가 "동영상 생성 트래픽이 비정상적으로 높아 최대 용량에 도달했습니다"라고 답하면 사용자 한도가 아니라 Gemini 쪽 문제입니다. 그 경로는 15분 쉬고 다음 경로(다른 계정, Flow, 승인 후 API)로 넘어갑니다.
- **영상 길이**는 Gemini 웹에서 10초와 15초만 선택할 수 있습니다. 그 외 길이는 Gemini 웹을 건너뜁니다.
- 한 번의 생성은 종류별 대기시간 + 5분을 넘기면 해당 프로필의 Chrome을 강제 종료합니다(멈춘 작업이 프로필 잠금을 계속 쥐는 것을 막기 위함).

### 알려진 한계
- Gemini 웹·Flow는 공식 API가 아니라 화면을 조작합니다. 화면이 바뀌면 `src/gemflow/providers/gemini_web/selectors.toml`만 고치면 됩니다.
- 사용자 한도가 소진됐을 때 Gemini가 보여 주는 실제 문구는 아직 확인하지 못했습니다(추정 문구로 감지).
- Google 서비스를 자동화하는 도구라 계정 위험이 있습니다. 자세한 내용은 gflow의 `ACCOUNT_SAFETY` 문서를 참고하세요.

## 🛠️ 개발

```bash
uv sync
uv run pytest -q                              # 508 tests (실제 브라우저·유료 API는 쓰지 않음)
uv run python scripts/make_readme_assets.py   # 이 문서의 배너·스크린샷 다시 만들기
```

- 사용 가이드: [`docs/GUIDE.md`](docs/GUIDE.md) · 이번 작업 지시서: [`docs/WORK-ORDER-2026-12-09.md`](docs/WORK-ORDER-2026-12-09.md)
- 설계: [`docs/superpowers/specs/2026-12-02-gemflow-design.md`](docs/superpowers/specs/2026-12-02-gemflow-design.md)
- 구현 계획: [`docs/superpowers/plans/2026-12-02-gemflow.md`](docs/superpowers/plans/2026-12-02-gemflow.md)
- Gemini 웹 화면 정찰 기록: [`docs/gemini-web-recon.md`](docs/gemini-web-recon.md)

```text
src/gemflow/
├── router.py        provider 우선 경로 · 한도 기억 · 승인 게이트 · 거절 시 대기 안내(차단 저장 없음)
├── store.py         SQLite: jobs · approvals · spend · usage · quota
├── notebook.py      NotebookLM(nlm) 파이프라인: 의도 판정 · 단계 저장/재개 · 흑백 PDF 변환
├── parallax.py      Flow 투명 레이어 → WebP → 스크롤 패럴랙스 사이트
├── evaluate.py      deterministic eval harness (파일·알파·ffprobe·계보 검사)
├── judge.py         opt-in Gemini multimodal judge
├── campaign.py      마케팅 asset spec → 음악/이미지/영상 재개 가능한 생성
├── site.py          site spec → 이미지 생성 + 정적 랜딩페이지
├── music_ops.py     Flow Music 고급 작업 요청/검증/실행 결과
├── stitch.py        Stitch 공식 MCP client/artifact 저장
├── pomelli.py       Pomelli campaign 브라우저 계약(execute 필요)
├── surface_adapters.py Pomelli·Stitch 외부 표면 어댑터 계약
├── alpha.py         투명 PNG 알파 검사
├── extract.py       Flow Image Extract(레이어 분리): 앱 SDK 호출 · 레이어 저장
├── providers/
│   ├── gemini_web/  Playwright(시스템 Chrome) · selectors.toml · 상태 판별
│   ├── flow_music/  Flow Music UI 자동화 · recon 계약 · 상태 판별
│   ├── flow.py      gflow --json 계약 · 오류 분류
│   └── aistudio.py  Nano Banana · Omni (google-genai; 레거시 Lyria provider 포함)
├── updater.py       gflow 릴리스 확인 · 설치 · 점검 · 되돌리기
├── gate.py          작업(공유)과 업데이트(독점) 사이의 파일 잠금
├── service.py       CLI와 MCP가 함께 쓰는 파사드
├── mcp_bridge.py    stdio MCP(gflow) 1개를 중앙 http 서버 뒤에서 공유
├── cli.py · mcp_server.py
```

## 📄 라이선스

[MIT](LICENSE). gflow는 코드를 복사하지 않고 명령으로 호출만 합니다.

---

<p align="center"><sub>🎵 🖼️ 🎬 &nbsp; Made with Gemini subscription quota, gflow, and a very stubborn approval gate.</sub></p>
