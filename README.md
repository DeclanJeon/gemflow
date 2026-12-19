<p align="center">
  <img src="docs/assets/banner.png" alt="gemflow — Flow·Gemini 에이전트·Flow Music 구독 한도를 먼저 쓰는 음악 · 이미지 · 영상 생성기" width="100%">
</p>

<p align="center">
  <img alt="python" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="tests" src="https://img.shields.io/badge/tests-419%20passed-3fb950?logo=pytest&logoColor=white">
  <img alt="Gemini" src="https://img.shields.io/badge/Gemini-agent-8E75B2?logo=googlegemini&logoColor=white">
  <img alt="Google Flow" src="https://img.shields.io/badge/Google%20Flow-browser%20driven-ff8a3d">
  <img alt="MCP" src="https://img.shields.io/badge/MCP-stdio%20%7C%20http-7c5cff">
  <img alt="platform" src="https://img.shields.io/badge/platform-Linux-FCC624?logo=linux&logoColor=black">
  <img alt="status" src="https://img.shields.io/badge/status-v0.8.1-d946ef">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-3fb950">
</p>

<p align="center">
  <b>이미 내고 있는 Google Flow·Gemini·Flow Music 구독의 생성 한도를 터미널과 에이전트에서 최대한 쓰고,<br>
  이미지·영상 한도가 떨어지면 <u>사용자가 승인한 경우에만</u> AI Studio API로 이어서 만듭니다.</b>
</p>

<p align="center">
  <a href="docs/GUIDE.md"><b>📘 사용 가이드</b></a> ·
  <a href="#-이번-업데이트">이번 업데이트</a> ·
  <a href="#-한눈에-보기">한눈에 보기</a> ·
  <a href="#-처리-순서">처리 순서</a> ·
  <a href="#-google-flow-사용-방식">Flow 사용 방식</a> ·
  <a href="#-사람처럼-움직이는-브라우저">사람 속도</a> ·
  <a href="#-비용-승인">비용 승인</a> ·
  <a href="#-빠른-시작">빠른 시작</a> ·
  <a href="#-mcp-에이전트용">MCP</a>
</p>

---

## 🆕 이번 업데이트

> 전체 변경 내역은 [CHANGELOG](CHANGELOG.md).

| 버전 | 내용 |
|---|---|
| **0.8.1** | 사람 속도 약 30% 단축(타이핑·단계 대기·제출 간격), `GUIDE.md` 전면 갱신 |
| 0.8.0 | **flow.google.com을 gflow 없이 직접 조작**(`providers/flow_web/`). 이미지·영상은 **Flow 우선 → 막히면 Gemini 에이전트 → (승인 후) API**. 사람 같은 입력 속도(`gemflow/human.py`), 로컬 파일은 **복사해서 붙여넣기**로 첨부 |
| **0.7.0** | gflow-cli · `/gflow/mcp` · gflow 업데이터 제거. Gemini 웹 기본 표면을 **에이전트(`gemini.google.com/agent`)** 로 변경 |
| 0.6.x 이전 | Flow Music 고급 작업, Pomelli·Stitch, campaign/site/eval, NotebookLM `make`, 패럴랙스 등 (아래 명령어 참고) |

**0.6.x에서 올라올 때**
- `gemflow auth import`(gflow 프로필 복사)와 `--gflow-profile`은 없어졌습니다. `gemflow auth login --account NAME`으로 Chrome 창에서 한 번 로그인하세요. Flow·Gemini·Flow Music이 같은 Google 로그인을 씁니다.
- `extract` · `upscale` · `compose` · `character` · `scene` · `instructions` · `credits` · `flow-tool` · `updater` 명령과 해당 MCP 도구는 gflow 전용이어서 제거됐습니다. `gemflow update`는 gemflow 자체만 업데이트합니다.
- `[order]`를 직접 고쳤다면 `image`는 `["gemini_web", "flow"]`, `video`는 `["flow", "gemini_web"]`로 확인하세요.

## ✨ 한눈에 보기

| | |
|---|---|
| 🖼️ **이미지** | **Gemini 에이전트 우선 → 필요 시 Flow.** 일반 이미지는 에이전트가 빠르게 만들고, Flow 전용 모델 지정(`--model nano3\|nano-pro\|nano2\|nano2-lite`)·생각 수준(`--thinking`)은 Flow로 갑니다. 개수 1~4, 로컬 참조 파일(복사·붙여넣기). |
| 🎬 **영상** | **Flow 우선 → 막히면 Gemini 에이전트.** Omni 1.2 Flash(3~15초, 360p/720p) · Veo 3.1 Lite(4/6/8초), 16:9·9:16, 시작 프레임(`--initial-frame`) · 참조 이미지. |
| 🎵 **음악** | **Gemini 에이전트 우선**, 안 되면 Flow Music. 음악은 유료 API fallback이 없습니다. |
| 📚 **NotebookLM** | `gemflow make "이 소재로 흑백만화 만들어줘"` 한 문장으로 만화·팟캐스트·슬라이드·인포그래픽·보고서·퀴즈·마인드맵·데이터 표를 만듭니다(중단돼도 이어서 진행). |
| 🧭 **캠페인·랜딩 pipeline** | `gemflow campaign`이 이미지·영상·음악 에셋 묶음을, `gemflow site`가 정적 랜딩페이지를 spec 기반으로 만듭니다. `plan`/`--dry-run`은 생성하지 않습니다. |
| 🧪 **eval + opt-in judge** | `gemflow eval`은 deterministic 검사가 기본이고, `--judge`를 명시할 때만 Gemini multimodal judge를 호출합니다. |
| 🎛️ **Flow Music 고급 작업** | `music-stems --execute`와 template 기반 `music-video --execute`는 계약 통과 시 실제 실행합니다. `edit`/`cover`/`extend`는 fail-closed입니다. |
| 🧑 **사람 같은 속도** | 곡선 마우스, 불규칙한 타이핑(중심 750타/분), 단계 사이 대기, 제출 간격(중앙값 ~65초)과 시간당 상한. |
| 🛡️ **비용 승인 게이트** | 유료 API 호출은 **요청 1건당 승인 1건, 호출 1회**입니다. 비대화형이면 호출하지 않고 승인 요청만 냅니다. |
| 👥 **여러 계정, 우선순위 순서** | 등록한 계정의 구독 경로를 첫 계정부터 모두 쓴 뒤 다음 계정으로 넘어갑니다. |
| 🔌 **CLI + MCP** | 사람은 `gemflow`로, 에이전트는 MCP 도구로 씁니다. 세션이 많으면 HTTP **중앙 서버 1개**로 운영합니다. |
| 📊 **사용량·비용 기록** | 경로별 구독 사용 건수, Flow 크레딧(견적), API 달러를 남깁니다. |

> 한계: `parallax build`는 **투명 PNG**가 필요한데 Gemini 에이전트가 JPEG를 돌려주고 Flow 웹 경로도 투명 배경 옵션이 없어서, 지금은 "지원되지 않음"으로 끝납니다.

## 🖼️ 이렇게 쓴다

실제로 실행한 화면입니다(경로의 홈 폴더만 `~`로 바꿨습니다).

### 🖼️ 이미지

<p align="center"><img src="docs/assets/screens/01-image.png" alt="gemflow image" width="92%"></p>

### 🎵 음악

<p align="center"><img src="docs/assets/screens/02-music.png" alt="gemflow music" width="92%"></p>

### 📚 NotebookLM 만들기

<p align="center"><img src="docs/assets/samples/comic-bw.jpg" alt="gemflow make 흑백 만화" width="300"></p>

```bash
gemflow make "이 소재로 흑백만화를 세로로 한 페이지 만들어줘" --text "소재 본문"      # 만화 PDF (+ 흑백 PDF)
gemflow make "팟캐스트를 토론 형식으로 만들어줘" --url https://example.com/article     # 오디오 개요 m4a
gemflow make "슬라이드로 정리해줘" --file report.pdf                                  # 슬라이드 PDF
```

- 요청문의 키워드로 산출물 종류와 옵션(스타일·길이·방향·형식)을 정합니다. 종류를 직접 고르려면 `--kind`.
- **흑백 만화**: NotebookLM은 흑백 지시를 무시하고 컬러로 그리는 것이 실측으로 확인되어, gemflow가 PDF를 로컬에서 회색조·고대비로 변환한 `*_bw.pdf`를 원본과 함께 저장합니다(`pdftoppm` 필요: `sudo apt install poppler-utils`).
- 몇 분 걸리는 작업은 단계마다 상태를 저장합니다. `--no-wait`로 요청만 하고 `gemflow studio list` · `gemflow studio resume <job>`으로 이어서 진행합니다.
- 준비: `uv tool install notebooklm-mcp-cli` → `nlm login`.

### 만들어진 결과물

위 명령들로 실제로 받은 파일입니다.

<table align="center">
  <tr>
    <td align="center"><img src="docs/assets/samples/duck.jpg" width="220"><br><sub>🖼️ <code>gemflow image</code></sub></td>
    <td align="center"><img src="docs/assets/samples/cloud.jpg" width="220"><br><sub>🖼️ <code>gemflow image</code></sub></td>
    <td align="center"><img src="docs/assets/samples/balloon.gif" width="300"><br><sub>🎬 <code>gemflow video</code> (<a href="docs/assets/samples/balloon.mp4">mp4</a>)</sub></td>
  </tr>
  <tr>
    <td colspan="3" align="center"><img src="docs/assets/samples/waveform.png" width="560"><br><sub>🎵 <code>gemflow music</code> — 44.1 kHz MP3 (<a href="docs/assets/samples/lofi.mp3">▶ lofi.mp3</a>)</sub></td>
  </tr>
</table>

## 🔁 처리 순서

**config.toml `order`가 우선순위의 정본입니다** (provider-major: 한 공급자를 모든 계정에서 시도한 뒤 다음 공급자로).
기본값은 **이미지 = Gemini 에이전트 → Flow, 영상 = Flow → Gemini 에이전트, 음악 = Gemini 에이전트 → Flow Music** 입니다.

```mermaid
flowchart LR
    R(["요청<br/>music · image · video"]) --> K{"종류"}
    K -->|image| G["Gemini 에이전트<br/>gemini.google.com/agent<br/>계정 1 → 계정 2"]
    K -->|video| F["🎬 Flow<br/>flow.google.com<br/>계정 1 → 계정 2"]
    K -->|music| G
    G -->|"image 차단 · 화면 변경 · 로그인 · 미지원 · 한도 소진"| F
    F -->|"video 차단 · 화면 변경 · 로그인 · 시간당 상한 · 미지원 · 한도 소진"| G
    G -->|music 실패| FM["🎵 Flow Music"]
    G -->|"image/video 구독 경로 소진"| A{{"🛡️ 승인 게이트"}}
    F -->|"image/video 구독 경로 소진"| A
    A -->|"승인 1건 = API 1회"| API["API<br/>Nano Banana · Omni"]
    A -->|"거절 · 비대화형"| H[("보류 held<br/>종료 코드 21")]
    F -->|성공| S[("파일 + .json 사이드카<br/>사용량·비용 기록")]
    G -->|성공| S
    FM -->|성공| S
    API -->|성공| S
```

| 종류 | 1순위 | 2순위 | 대체 (승인 필요, 과금) |
|---|---|---|---|
| 🖼️ 이미지 | **Gemini 에이전트** | **Flow**(기본 **Nano Banana 3**, `--model`/`--pro`/`--thinking` 지원) | Nano Banana 3 API |
| 🎬 영상 | **Flow**(기본 **Omni 1.2 Flash**) | **Gemini 에이전트**(길이 10·15초만) | Gemini Omni 1.2 Flash (720p 기준 약 $0.07/초) |
| 🎵 음악 | **Gemini 에이전트** | **Flow Music** | 없음 — 실패 시 종료 |

- `gemflow routes` — 지금 설정에서 각 종류가 실제로 어떤 순서로 시도되는지, 어느 경로가 지금 불가한지를 **생성 없이** 보여줍니다.
- 다음 경로로 넘어가는 경우: **한도 소진**, **미지원 요청**, 이미지·영상은 여기에 더해 앞 구독 경로의 **로그인 만료·화면 변경·차단·일시 오류**.
- **예외**: 영상이 시간 초과로 끝나면(렌더링이 계속 진행 중일 수 있음) 이중 과금을 막기 위해 다음 경로로 **다시 제출하지 않습니다.**
- Google이 제출을 **거절**(비정상 활동 등)해도 계정 차단을 저장하지 않습니다. 그 경로만 실패로 기록하고 다음 경로로 넘어가며, 모두 막히면 "수십 분~몇 시간 뒤 풀림, 그동안 연속 제출 금지, `gemflow retry <job>`"을 안내합니다(종료 코드 10).
- 콘텐츠 거절은 다른 경로로 넘어가지 않고 멈춥니다.
- 순서 바꾸기: `~/.config/gemflow/config.toml`에 `[order]` / `[metered]`를 적습니다(예: 영상을 Gemini로만 → `video = ["gemini_web"]`).

## 🌊 Google Flow 사용 방식

gemflow는 gflow 없이 `flow.google.com`을 **Playwright(시스템 Chrome)** 로 직접 조작합니다. Gemini 웹과 같은 Chrome 프로필·같은 Google 로그인을 씁니다(프로필 잠금 공유 — 같은 프로필의 생성 작업은 줄을 서서 하나씩 실행됩니다).

새 Flow의 프로젝트는 에이전트 채팅으로 시작합니다. gemflow는 작성기에 `/`를 입력해 나오는 **직접 생성 명령**으로 에이전트를 건너뜁니다.

| 요청 | 사용하는 Flow 명령 |
|---|---|
| 이미지 | `/image` — 비율(14종) · 모델 · 생각 수준 · 해상도(1K/2K, Nano Banana 3) · 개수 x1~x4 |
| 영상 | `/video` — 비율(16:9·9:16) · 모델 · 길이 · 해상도(Omni) · 개수 |
| 시작 프레임 영상 | `/animate` — 첫 붙여넣기가 `시작` 슬롯 |

순서: 재사용 프로젝트 열기(없으면 `gemflow`라는 이름으로 한 번 생성 → 이후 재사용) → 슬래시 명령 선택 → 설정 팝오버 → **참조 파일 붙여넣기** → 프롬프트 입력 → 생성 화살표 → 새 타일 대기 → 타일의 다운로드 버튼으로 저장.

- **참조·첨부 파일은 복사해서 붙여넣습니다.** 로컬 파일을 읽어 작성기에 `paste` 이벤트로 전달하면 Flow가 프로젝트 미디어로 업로드하고 참조(소재)로 붙입니다. 파일 선택창을 열지 않습니다. (Gemini 에이전트도 같은 방식이며, 붙여넣기가 안 먹을 때만 파일 선택창으로 대체합니다.)
- 생성 전에 팝오버의 **크레딧 견적**을 읽어 `flow_max_credits`(기본 100)를 넘으면 실행하지 않습니다.
- 모델 별칭: 이미지 `nano3` `nano-pro` `nano2` `nano2-lite` / 영상 `omni` `veo-lite` (또는 드롭다운에 보이는 이름 그대로).
- 설정(`config.toml`): `flow_image_model`, `flow_image_resolution`(1K\|2K), `flow_video_model`, `flow_video_resolution`(360p\|720p), `flow_max_credits`, `flow_max_per_hour`.
- Flow 화면 정찰 기록(버튼 위치·모델·크레딧·결과 타일 구조): [`docs/flow-web-recon.md`](docs/flow-web-recon.md). 화면이 바뀌면 `src/gemflow/providers/flow_web/selectors.toml`만 고치면 됩니다.

## 🧑 사람처럼 움직이는 브라우저

로컬 Chrome을 자동화하지만 "기계가 루프를 도는 것"처럼 보이지 않도록 `gemflow/human.py`가 모든 Flow 조작의 속도와 모양을 만듭니다. 숫자는 일부러 **사람 규모**로 잡았습니다.

| 영역 | 동작 |
|---|---|
| 마우스 | 곡선(3차 베지어) · 느리게 출발해 빠르게 가고 천천히 도착 · 약간의 떨림 · 먼 거리는 가끔 지나쳤다 돌아옴 · 클릭 전 호버 · 40~130ms 누름 · 클릭 지점이 버튼 중앙이 아니라 안쪽에 분산 |
| 타이핑 | 글자당 약 0.045~0.4초(중앙값 ~0.12초, 분당 약 120~480타) · 공백·쉼표·마침표 뒤에 더 쉼 · 가끔 0.6~1.8초 "생각" 멈춤 · 줄바꿈은 Shift+Enter · 160자를 넘는 프롬프트는 앞부분만 치고 나머지는 1~3번에 나눠 **붙여넣기** |
| 단계 사이 | 로그정규 대기(중앙값 ~0.7초, 거의 2.5초 미만) · 결과를 확인하는 구간은 1~3.5초 · 기다리는 동안 마우스를 슬쩍 움직이고 가끔 스크롤 |
| 제출 간격 | 중앙값 ~65초, **최소 30초**, 지난 1시간 제출이 많을수록 길어짐(제출 1건당 약 +4%) — 프로세스가 달라도 파일로 공유 |
| 시간당 상한 | `flow_max_per_hour`(기본 24건) 도달 시 Flow 경로를 건너뛰고 Gemini 에이전트로 넘어감 |
| 실패 후 | 거절·차단 뒤에는 같은 경로로 연속 제출하지 않고 다음 경로로 이동 |

그래서 Flow 한 건은 보통 이미지 1~2분, 영상 1.5~3분(생성 시간 + 사람 속도 대기)입니다. 더 느리게 하려면 `flow_max_per_hour`를 낮추세요. 빠른 일괄 처리용 도구가 아닙니다. 타이밍 모델은 `tests/test_human.py`로 검증합니다.

## 🛡️ 비용 승인

이미지·영상은 구독 한도가 떨어지면 유료 API로 이어서 만들 수 있지만, **승인 없이는 단 한 번도 호출하지 않습니다.** 음악에는 유료 API fallback이 없습니다.

<p align="center"><img src="docs/assets/screens/04-approval.png" alt="needs_approval" width="80%"></p>

위 화면은 `--json`(비대화형)으로 실행했을 때입니다. API 호출도 과금도 없이 승인 요청만 만들고 **종료 코드 20**으로 끝납니다. 진행하려면 `gemflow approve d7e2b7a49831`을 실행합니다.

- **터미널(TTY)**: 예상 비용을 보여 주고 `진행할까요? [y/N]`라고 묻습니다.
- **승인은 요청 1건 · 호출 1회 · 15분**입니다. 요청 내용(참조 파일 포함)이 바뀌거나 이미 사용했으면 무효입니다.
- 승인된 호출이 시간 초과 등으로 끝나도 **재시도하지 않고**, 지출 기록에 "과금 여부 불명"으로 남깁니다.
- **MCP**: 에이전트는 사용자에게 모델과 예상 비용을 보여 주고 동의를 받은 뒤에만 `gemflow_approve`를 호출해야 합니다.

## 🚀 빠른 시작

필요한 것: Python 3.12+, [uv](https://docs.astral.sh/uv/), 시스템 Chrome, Gemini·Flow를 쓸 수 있는 Google 계정. gflow는 **필요 없습니다.**

> 처음에는 등록된 계정이 **하나도 없습니다.** 계정 이름은 아무 이름이나 쓸 수 있고(영문·숫자·`-`·`_`, 32자까지) `~/.config/gemflow/accounts.toml`에 저장됩니다.

```bash
# 1. 설치
uv tool install git+https://github.com/DeclanJeon/gemflow
#    (개발용: git clone 후 `uv tool install -e .`)

# 2. 계정 등록 — 먼저 등록한 계정이 우선순위가 높습니다
gemflow auth login --account main      # Chrome 창에서 Google 로그인 (Flow·Gemini 에이전트 공용 프로필)
gemflow auth login --account main --surface flow_music   # Flow Music 동의를 한 번 완료 (음악 보조 경로용)
gemflow flowmusic recon --account main                   # Flow Music UI 계약 학습 (생성·크레딧 없음)
gemflow accounts list

# 3. 점검 (한도·비용을 쓰지 않음)
gemflow doctor [--live]

# 4. 만들어 보기 — 처음 Flow 프로젝트가 자동으로 만들어집니다
gemflow image "새벽 안개 속 작은 목조 오두막" --aspect 16:9
```

### AI Studio API 키 (선택)

키가 없으면 이미지·영상 구독 한도가 떨어졌을 때 **보류(21)** 상태로 멈춥니다.

```bash
mkdir -p ~/.config/gemflow && echo 'GEMINI_API_KEY=...' > ~/.config/gemflow/.env && chmod 600 ~/.config/gemflow/.env
```

## 🧰 명령어

```bash
gemflow image "노란 고무 오리" --aspect 1:1 -n 2 [--ref a.png] [--model nano3|nano-pro|nano2|nano2-lite] [--thinking low|medium|high] [--pro]
gemflow video "파도치는 해변 드론샷" --aspect 16:9 --duration 8 [--initial-frame f.png | --ref a.png] [--model omni|veo-lite]
gemflow music "비 오는 밤의 로파이 피아노" [--clip]
#   공통 옵션: --via flow|gemini_web|flow_music|api   --account NAME   --json
#   --ref/--initial-frame 은 로컬 파일 (복사·붙여넣기로 첨부). Flow 전용 옵션은 Gemini 에이전트 경로에서 미지원

gemflow approve <approval_id>    # 승인 대기 중인 API 생성을 1회 실행
gemflow routes [--json]          # 지금 설정의 시도 순서·불가 사유 (생성 없음)
gemflow jobs | show <id> | retry <id> | quota | spend | usage [--days 7]

# NotebookLM: 한 문장으로 만들기 (nlm 필요: uv tool install notebooklm-mcp-cli && nlm login)
gemflow make "이 소재로 흑백만화를 세로로 한 페이지 만들어줘" --text "소재 본문" [--url … --youtube … --file x.pdf --notebook ID]
gemflow studio list | resume <job>

# 생성 오케스트레이션/평가 (plan·validate·dry-run은 생성 없음)
gemflow campaign plan "제품 런칭" --out campaign.json
gemflow campaign build campaign.json --out ./campaign --dry-run
gemflow site plan "AI 음악 앱" --sections 4 --out site.json
gemflow site build site.json --out ./landing --dry-run
gemflow eval validate|plan eval-suite.json
gemflow eval run eval-suite.json --out ./evals/run1 [--execute] [--artifacts ./artifacts] [--judge]

# Stitch/Pomelli live 표면 (Stitch는 STITCH_API_KEY 또는 STITCH_ACCESS_TOKEN 필요)
gemflow stitch list-projects
gemflow stitch generate --project-id <id> --prompt "landing page" --out ./stitch
gemflow pomelli campaign "campaign brief" --out ./pomelli --execute

# Flow Music 고급 작업 (기본 dry-run/fail-closed, --execute만 서버 작업 시작)
gemflow music-stems <song-url-or-uuid> --execute --out ./stems
gemflow music-video <song-url-or-uuid> "Simple" --execute --out ./video
gemflow music-edit|music-cover|music-extend ...        # 계약 확인만 (fail-closed)

# 계정·점검
gemflow accounts list | add NAME | remove NAME         # 계정 등록 관리 (순서 = 우선순위)
gemflow auth login --account NAME [--surface flow_music]
gemflow auth status [--account NAME]
gemflow flowmusic recon|doctor --account NAME
gemflow doctor [--live]
gemflow update [--check]                               # GitHub에서 gemflow 자체 업데이트
gemflow mcp [--transport stdio|http]
```

**종료 코드**: 0 성공 / 2 사용법 / 3 로그인 / 4 진행 중(백그라운드) / 10 차단 / 20 승인 필요 / 21 모든 경로 소진·보류 / 23 화면·계약 변경 / 30 콘텐츠 거절 / 40 일시 오류

## 🔌 MCP (에이전트용)

pi, Claude Code 같은 MCP 클라이언트의 설정에 추가합니다.

```json
"gemflow": { "command": "/home/<you>/.local/bin/gemflow", "args": ["mcp"], "timeout": 300 }
```

**중앙 서버 1개로 운영(권장)**: stdio 방식은 에이전트 세션마다 서버 프로세스가 하나씩 뜹니다. 세션이 많으면 HTTP로 한 번만 띄우고 모든 에이전트가 URL로 접속하세요. 작업 스레드·패럴랙스 빌드·제출 간격이 한 프로세스에서 공유되고, 세션을 닫아도 진행 중인 작업이 끊기지 않습니다.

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

- 도구: `gemflow_music|image|video|approve|job|retry|quota|usage|spend`, NotebookLM `gemflow_make|studio_job|studio_list`, 패럴랙스 `gemflow_parallax_plan|build|status`, 오케스트레이션 `gemflow_eval_validate|eval_plan|eval_run` `gemflow_campaign_plan|campaign_build` `gemflow_site_plan|site_build`, live 표면 `gemflow_stitch_*` `gemflow_pomelli_campaign`, Flow Music 고급 표면 `gemflow_music_edit|music_cover|music_extend|music_stems|music_video`.
- 생성 도구는 결과가 나올 때까지 최대 150초 기다립니다. 그 안에 끝나지 않으면 `status: running`과 `job_id`를 돌려주므로, `gemflow_job`으로 이어서 확인하면 됩니다. (Flow는 사람 속도 대기 때문에 보통 여기에 해당합니다.)
- 같은 요청이 이미 진행 중이면 새로 만들지 않고 기존 `job_id`를 돌려줍니다(한도 중복 소모 방지).
- 클라이언트 연결이 끊겨도 진행 중인 생성은 끝까지 진행되고 결과는 DB와 파일에 남습니다.
- 같은 Chrome 프로필을 쓰는 작업은 프로필 잠금 때문에 순서대로 실행됩니다(최대 10분 대기).

## 📊 사용량·비용 기록과 점검

끝난 작업은 모두 기록됩니다. 구독 경로로 만든 건수, Flow 크레딧(견적), API 달러(실제 토큰 사용량 기반, 없으면 추정)를 남기고, 결과 파일의 `.json` 사이드카에도 비용이 들어 있습니다.

<p align="center"><img src="docs/assets/screens/05-status.png" alt="usage, quota, jobs" width="88%"></p>

- `gemflow usage --days 7`(MCP: `gemflow_usage`)로 경로별 합계를, `gemflow spend`로 이번 달 API 지출만 봅니다.
- 한도 소진은 **경로 + 종류별**로 기억합니다(예: `flow:main:video`). 영상 한도가 떨어져도 같은 계정의 이미지는 계속 시도합니다.

## ⚙️ 저장 위치와 설정

| | |
|---|---|
| 결과물 | `~/gemflow-output/<종류>/<날짜>/` (파일마다 `.json` 사이드카: 프롬프트, 경로, 비용, 승인 정보 등) |
| 상태 DB | `~/.local/state/gemflow/gemflow.db` |
| Flow 프로젝트 | `~/.local/state/gemflow/flow-project-<계정>.txt` (재사용하는 프로젝트 id) |
| 제출 기록 | `~/.local/state/gemflow/pace/flow-<계정>.json` (간격·시간당 상한 계산) |
| Flow 디버그 | `~/.local/state/gemflow/flow-debug/` (제출 미접수·시간 초과 때 스크린샷) |
| Chrome 프로필 | `~/.local/share/gemflow/profiles/` |
| 계정 | `~/.config/gemflow/accounts.toml` (`gemflow accounts`가 관리) |
| 설정 | `~/.config/gemflow/config.toml` (경로 순서, 모델 등. 같은 키는 accounts.toml보다 우선) |
| 가격표 | `~/.config/gemflow/pricing.toml` |
| 환경변수 | `GEMFLOW_HOME`(모든 경로를 한 폴더 아래로), `GEMINI_API_KEY` |

주요 설정 키: `order` · `metered` · `gemini_web_surface`(`agent`\|`chat`) · `gemini_web_mode`(chat 표면 전용) · `flow_image_model` · `flow_image_resolution` · `flow_video_model` · `flow_video_resolution` · `flow_max_credits` · `flow_max_per_hour` · `submit_jitter_s` · `approval_ttl_s` · `mcp_wait_s`.

## 🧪 실측 메모 (2026-12-18)

### Google Flow
- 직접 생성 명령(`/image` `/video` `/animate`)이 에이전트를 건너뜁니다. 이미지(Nano Banana 2 Lite)는 약 10초, Veo 3.1 Lite 4초 영상은 약 50초에 끝났습니다. 이 계정에서 이미지 생성 크레딧은 0, 영상은 Omni 3초 9 · 7초 21 · 15초 60, Veo Lite 4초 5크레딧이었습니다.
- 타일의 **다운로드 버튼은 직접 다운로드**합니다(이미지 `.jpg`, 영상 `.mp4`). 결과 타일은 맨 위에 쌓입니다.
- **영상 타일은 미디어 id가 없고** 썸네일 URL이 식별자입니다. 완료 직후 썸네일이 바뀌고 다운로드 버튼이 조금 늦게 붙기 때문에, gemflow는 "썸네일 + 진행률 없음 + 다운로드 버튼 있음"일 때만 완료로 봅니다.
- 생성 버튼 클릭이 한 번 씹힌 적이 있어서, 접수 여부(새 타일·진행률·입력창 비움)를 확인하고 한 번만 다시 누릅니다.
- **아직 못 본 것**: 실제 한도 소진·정책 거절·비정상 활동 문구는 관찰하지 못했습니다. `selectors.toml [states]`의 문구는 추정이며 실제 문구를 보면 추가해야 합니다. 그 사이에는 시간 초과·화면 변경으로 처리되어 Gemini 에이전트로 넘어갑니다.

### Gemini 에이전트
- `gemini.google.com/agent`는 **계속 이어지는 하나의 스레드**이고 업로드 및 도구 메뉴·모델 모드가 없습니다. "이미지/동영상/음악을 만들어줘"라고 평문으로 요청하면 결과 카드가 붙습니다. gemflow는 요청 전후의 카드 수를 비교해 새 결과만 받습니다.
- 에이전트는 작성 중인 글을 **임시저장**합니다. Enter가 안 먹으면 "메시지 보내기" 버튼을 누르고, 그래도 안 가면 실패로 처리합니다.
- 이미지는 JPEG로, 영상은 MP4, 음악은 MP3(`오디오만`)로 받습니다. 영상 카드는 플레이어가 호버를 가로채므로 카드 위로 마우스를 옮긴 뒤 다운로드를 누릅니다.
- 에이전트 응답에 내부 서브에이전트 문구가 섞여 나옵니다. 결과 감지는 카드 수로만 하고, 오류 문구 판별에만 텍스트를 씁니다.
- **서버 용량 부족**("트래픽이 비정상적으로 높아 최대 용량에 도달")은 사용자 한도가 아니라 Gemini 쪽 문제입니다. 그 경로는 15분 쉬고 다음 경로로 넘어갑니다.
- 한 번의 생성은 종류별 대기시간 + 5분을 넘기면 해당 프로필의 Chrome을 강제 종료합니다(멈춘 작업이 프로필 잠금을 계속 쥐는 것을 막기 위함).

### 알려진 한계
- Gemini·Flow는 공식 API가 아니라 화면을 조작합니다. 화면이 바뀌면 각 `selectors.toml`만 고치면 됩니다(`providers/flow_web/`, `providers/gemini_web/`).
- Google 서비스를 자동화하는 도구라 **계정 위험**이 있습니다. 사람 속도 모델은 위험을 줄이는 것이지 없애지 않습니다. 중요한 계정은 `flow_max_per_hour`를 낮추고, 일괄 작업은 피하세요.
- Flow 투명 배경·프로젝트 지정·캐릭터는 지원하지 않습니다(`--transparent` 등은 "지원하지 않음"으로 다음 경로로 갑니다).

## 🛠️ 개발

```bash
uv sync
uv run pytest -q                              # 419 tests (실제 브라우저·유료 API는 쓰지 않음)
uv run python scripts/make_readme_assets.py   # 이 문서의 배너·스크린샷 다시 만들기
```

- 사용 가이드: [`docs/GUIDE.md`](docs/GUIDE.md)
- 화면 정찰 기록: [`docs/flow-web-recon.md`](docs/flow-web-recon.md) · [`docs/gemini-web-recon.md`](docs/gemini-web-recon.md)
- 설계 문서: [`docs/superpowers/specs/`](docs/superpowers/specs/) · [`docs/DESIGN-media-routing.md`](docs/DESIGN-media-routing.md)

```text
src/gemflow/
├── router.py        provider 우선 경로 · 한도 기억 · 승인 게이트 · 이미지/영상 폴백(시간 초과 영상은 재제출 안 함)
├── human.py         사람 속도 모델: 마우스 곡선 · 타이핑 리듬 · 대기 · 제출 간격 · 시간당 상한
├── store.py         SQLite: jobs · approvals · spend · usage · quota
├── notebook.py      NotebookLM(nlm) 파이프라인: 의도 판정 · 단계 저장/재개 · 흑백 PDF 변환
├── parallax.py      투명 레이어 → WebP → 스크롤 패럴랙스 사이트 (투명 PNG 필요)
├── evaluate.py      deterministic eval harness (파일·알파·ffprobe·계보 검사)
├── judge.py         opt-in Gemini multimodal judge
├── campaign.py · site.py     spec 기반 에셋/랜딩 생성
├── music_ops.py     Flow Music 고급 작업 요청/검증/실행 결과
├── stitch.py · pomelli.py · surface_adapters.py   외부 표면 어댑터
├── alpha.py         투명 PNG 알파 검사
├── self_update.py   gemflow 자체 업데이트 (GitHub)
├── providers/
│   ├── flow_web/    flow.google.com 자동화(/image /video /animate · 붙여넣기 업로드) · selectors.toml
│   ├── gemini_web/  Gemini 에이전트(/agent)·새 채팅 · selectors.toml · 상태 판별 · paste_files
│   ├── flow_music/  Flow Music UI 자동화 · recon 계약
│   └── aistudio.py  Nano Banana · Omni (google-genai; 레거시 Lyria provider 포함)
├── service.py       CLI와 MCP가 함께 쓰는 파사드
└── cli.py · mcp_server.py
```

## 📄 라이선스

[MIT](LICENSE).

---

<p align="center"><sub>🎵 🖼️ 🎬 &nbsp; Made with Flow, Gemini subscription quota, and a very stubborn approval gate.</sub></p>
