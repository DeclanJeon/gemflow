# Changelog

## 미배포

- 여러 장(`--count 2~8`) 요청도 Gemini 에이전트에 **한 메시지로** 보냅니다(4장까지는 실패하면 Flow, 5~8장은 Gemini 전용). 요청한 장수가 다 그려질 때까지 기다립니다.
- Gemini 에이전트 다운로드 수정: 카드 메뉴가 항상 첫 그림을 내려주던 문제를, 그림마다 확대 화면에서 저장하도록 바꿨습니다. 같은 파일이 중복 저장되면 실패 처리합니다.

- 여러 장 요청은 Gemini 전용입니다. Flow 에이전트 fallback은 실제 실행에서 이미지를 만들지 못해 **기본 꺼짐**(`flow_agent_fallback = false`)입니다.
- **영상은 flow.google.com 전용**입니다. 설정·`--via`와 관계없이 Gemini 에이전트와 유료 API를 쓰지 않습니다.
- 타일이 많은 Flow 프로젝트에서 입력창이 늦게 뜨면 최대 30초 기다립니다.

## 0.8.2 — 2026-12-19
- 기본 이미지 라우팅을 **Gemini 에이전트(`gemini.google.com/agent`) 우선 → Flow 보조**로 변경했습니다. 영상은 계속 **Flow 우선 → Gemini 에이전트 보조**입니다. Flow 전용 `--model`/`--pro`/`--thinking` 요청은 처음부터 Flow로 갑니다.
- 사람 속도 모델의 타이핑 중심을 **750타/분(글자당 약 0.08초)**으로 올렸습니다. 불규칙성과 공백·문장 경계·생각 멈춤은 유지합니다.
- `flow_web`: 가상 그리드 타일 수 상한 시 신규 키 기반 제출·첨부 감지 및 타일 다운로드 오버레이 메뉴 폴백을 추가했습니다.
- 범용 `flow-agent` 스킬(`skills/flow-agent/`), JSON 역량 스펙(`flow-agent-spec.json`), 동적 계정 해석 라우터(`route_flow_request.py`), Flow 에이전트 정찰 문서(`docs/flow-agent-recon.md`)를 추가했습니다.

## 0.8.1 — 2026-12-18
- 사람 속도 모델을 약 30% 빠르게: 타이핑 중앙값 0.17→0.12초, 단계 대기 중앙값 1.0→0.7초, 제출 간격 중앙값 100→65초(최소 45→30초), 시간당 상한 18→24건, 결과 대기 폴링 간격 단축. 불규칙성(곡선 마우스·가변 리듬·생각 멈춤·피로 누적)은 그대로.
- `docs/GUIDE.md`를 0.8 구조에 맞게 전면 갱신(gflow·extract·upscale·compose 제거, Flow/에이전트 동작과 사람 속도 절 추가, 설정·문제 해결·FAQ 갱신).

## 0.8.0 — 2026-12-18
- **flow.google.com 재도입 (gflow 없이).** `providers/flow_web/`이 Flow를 브라우저로 직접 조작한다: 프로젝트 재사용 → `/image`·`/video`·`/animate` 직접 생성 명령 → 설정(비율·모델·길이·해상도·개수·생각 수준) → 프롬프트 입력 → 결과 타일 다운로드. 정찰 기록: `docs/flow-web-recon.md`.
- 기본 라우팅: image/video `flow → gemini_web(에이전트) → (승인 후) API`. Flow가 막히거나(비정상 활동·UI 변경·로그인) 실패하면 에이전트로 넘어간다. 영상 시간 초과(생성이 계속될 수 있음)는 이중 과금을 막기 위해 다음 경로로 재제출하지 않는다.
- 참조·첨부 파일은 로컬 파일을 **복사해서 붙여넣는** 방식(`paste` 이벤트)으로 올린다. `--initial-frame`은 `/animate`의 시작 프레임으로 붙여넣는다.
- **사람 같은 속도** (`gemflow/human.py`): 곡선 마우스 경로·호버·클릭 지점 분산, 키 입력 리듬(공백·문장 경계·생각 멈춤, 긴 프롬프트는 일부 붙여넣기), 단계 사이 로그정규 대기, 제출 간격(중앙값 ~100초·최소 45초·시간당 제출 수에 따라 늘어남)과 시간당 18건 자체 상한(`flow_max_per_hour`).
- 새 설정: `flow_image_model`, `flow_image_resolution`, `flow_video_model`, `flow_video_resolution`, `flow_max_credits`, `flow_max_per_hour`. `--via flow`, `--thinking` 복원.

## 0.7.0 — 2026-12-18
- **gflow / Google Flow 제거.** `gflow-cli` 의존성, `/gflow/mcp` 브리지, Flow 프로바이더, `flow_*`·`character`·`scene`·`instructions`·`credits`·`compose`·`extract`·`upscale`·`flow-tool`·`updater` 명령/도구와 systemd gflow 업데이트 타이머를 삭제했습니다. `gemflow update`는 gemflow 자체만 업데이트합니다.
- **Gemini 웹 기본 표면을 에이전트(`gemini.google.com/agent`)로 변경.** 새 채팅의 `업로드 및 도구` 메뉴 대신, 지속되는 에이전트 스레드에 평문으로 요청하고 새로 생긴 이미지/동영상/음악 카드를 다운로드합니다. `gemini_web_surface = "chat"`으로 기존 새 채팅 방식을 쓸 수 있습니다.
- 기본 라우팅: music `gemini_web → flow_music`, image/video `gemini_web → (승인 후) API`.
- `auth import`(gflow 프로필 복사)와 `--gflow-profile`을 제거했습니다. `gemflow auth login --account NAME`을 사용하세요.
- 투명 PNG가 필요한 `parallax build`는 Gemini 웹이 JPEG를 돌려주므로 지원되지 않습니다.

## 0.6.0 — 2026-12-17
- 기본 이미지 라우팅을 **Gemini 웹(gemini.google.com) 우선 → Flow(gflow) 폴백**으로 변경했습니다. 한 장씩 생성하든 한 번에 여러 장 생성하든 같은 순서를 적용합니다.
- `--model`/`--pro`/`--thinking`/`--transparent`/`--project`/`--character`/Flow 미디어 UUID 참조는 Gemini 웹에서 지원하지 않으므로 처음부터 Flow로 라우팅합니다.
- 이미지 구독 경로의 로그인 만료·차단·UI 변경·일시 오류는 같은 이미지 요청의 다음 구독 경로로 넘어갈 수 있습니다. 콘텐츠 거절은 여전히 즉시 중단하고, 유료 API는 승인 게이트 없이 자동 진입하지 않습니다.
- 영상은 기존대로 **flow.google.com/Flow를 gflow 로직으로 우선** 사용합니다.

## 0.5.1 — 2026-12-12
- Flow Music `music_video`는 live recon 기준 실제 template 카드명(`Simple`, `Modern`, `Player`, `Social video`, `Music video`)을 사용하고, 서버 생성 실패를 non-retryable `Transient`로 분류하며, 다운로드한 stems/music video에 provenance sidecar를 남깁니다.
- Flow Music library/direct song 화면에서 곡별 More options 메뉴가 보이면 로그인 탐지 false-negative 없이 operation 계약을 검사합니다.
- Pomelli는 공식 문서의 two-phase 흐름(`Generate Brief` → brief 검토/`Confirm` → creative 생성)을 따라가고, `Add creative` 문구만으로 완료 판정하지 않습니다. 진행 문구와 disabled Share가 남아 있으면 `creative_pending`으로 유지하며, 실제 generation RPC가 이미 제출된 timeout은 재시도 가능한 오류가 아니라 `pending` 결과와 campaign URL을 남기고, passive log/telemetry POST는 제출 evidence로 취급하지 않습니다.
- Pomelli aspect는 live campaign composer에 확인된 `1:1`, `4:5`, `9:16`만 받고, POST response status를 credential 없이 diagnostics에 남깁니다.
- Gemini judge는 환경변수뿐 아니라 `~/.config/gemflow/.env`의 `GEMINI_API_KEY`/`GOOGLE_API_KEY`도 읽습니다.

## 0.5.0 — 2026-12-11
- Opt-in multimodal LLM judge for eval: `--judge` / `--judge-model`, structured score/rationale, 20MB inline-media cap, deterministic evidence preserved on judge errors.
- Stitch official MCP integration: `gemflow stitch list-projects|create-project|generate|get-screen`, API-key/bearer auth from environment or config `.env`, HTML/screenshot artifact saving with signed URLs/base64 payload keys redacted from provenance.
- Pomelli campaign browser surface: `gemflow pomelli campaign ... --execute`, dry-run by default, role/placeholder contract checks, no publish/share/social/ads automation, credential-free POST/browser diagnostics.
- Flow Music advanced execution: `music-stems --execute` splits a target song and downloads individual stem files; `music-video --execute` supports the explicitly named template cards (`Simple`, `Modern`, `Player`, `Social video`, `Music video`) and does not retry server-side generation failures automatically.
- Flow Music targets accept direct song URLs or UUIDs. Title lookup remains best-effort because the song library is virtualized and stem rows can make titles ambiguous.

## 0.4.0 — 2026-12-11
- `gemflow campaign plan|build`: brief → reviewable spec → resumable image/video/music asset pipeline. Writes `.done.json`, `progress.json`, copied media + `.json` provenance sidecars, `campaign-report.json`, and a contact-sheet `index.html`.
- `gemflow site plan|build`: brief → reviewable landing-page spec → resumable image generation and a static responsive `index.html` with build provenance.
- `gemflow eval validate|plan|run`: deterministic regression harness for generation requests. Dry-run is the default; scoring requires explicit `--execute` or `--artifacts`. Checks file shape, dimensions, alpha, media duration/resolution/fps/sample-rate evidence, and provenance sidecars. LLM judge interface exists but remains `not_configured`.
- Flow Music advanced operation surfaces: `music-edit`, `music-cover`, `music-extend`, `music-stems`, and `music-video`, plus matching MCP tools. They validate learned UI contracts but remain fail-closed until live recon and separate execution approval.
- Pomelli/Stitch adapter contracts are declared as unsupported/fail-closed rather than silently automating unverified external UI surfaces.
- MCP: `gemflow_eval_validate|eval_plan|eval_run`, `gemflow_campaign_plan|campaign_build`, `gemflow_site_plan|site_build`, and Flow Music advanced-surface tools.

## 0.3.0 — 2026-12-10
- `gemflow extract <image|media UUID> [--layers N] [--prompt …]`: Flow's Nano Banana 3 **Image Extract** tool — background plate +
  transparent layer PNGs (+ stacked preview, `layers.json` with media ids and alpha report). Drives the tool's in-page
  `flow-sdk` (`Flow.generate.imageLayers`) from the gflow Chrome profile under gflow's own profile lease. MCP: `gemflow_image_extract`.
- Settings `flow_image_extract_tool`, `flow_tools_project`.

## 0.2.2 — 2026-12-09
- HTTP mode shares ONE `gflow mcp run` process for every agent session and re-exports its tools on `/gflow/mcp`
  (same 35 tool names). Restarts the upstream after a crash and after a gflow upgrade (between calls). `--no-gflow` turns it off.

## 0.2.1 — 2026-12-09
- `gemflow mcp --transport http [--host 127.0.0.1] [--port 18792]`: one shared streamable-HTTP MCP server for every agent
  session (loopback only, DNS-rebinding protection). README documents a systemd user unit.

## 0.2.0 — 2026-12-09

### Breaking
- **Account blocks are gone.** A Flow refusal (`PUBLIC_ERROR_UNUSUAL_ACTIVITY`) used to be stored as a permanent account ban
  that made gemflow skip gflow entirely. Now only that job fails (exit 10) with a wait hint; the next job tries again.
  `gemflow unblock` and the `blocked_accounts` field of `gemflow quota` / `gemflow_quota` were removed.
- **Images and video are Flow-only.** The Gemini-app fallback is no longer in the default `order` for them (music keeps it).
- Default Flow image model is `nano3` (Nano Banana 3) instead of `latest`.

### Added
- Flow image options: `--thinking`, `--project`, `--character`, `--transparent` (alpha-checked RGBA), Flow media UUID refs,
  per-model reference caps (Nano Banana 3: 14), `gemflow upscale` (2k/4k), `meta.media_ids` in the sidecar.
- Flow stability: one automatic headed retry on UI selector drift, per-account submit gap (`flow_submit_gap_s`),
  Nano Banana Pro deprecation warning.
- `gemflow make` / `gemflow studio`: NotebookLM comic, audio, video, slides, infographic, report, quiz, flashcards, mind map,
  data table from one sentence; resumable; local grayscale PDF for black-and-white comics. MCP: `gemflow_make`,
  `gemflow_studio_job`, `gemflow_studio_list`.
- `gemflow parallax plan|build`: Flow transparent layers → WebP → scroll-driven 2.5D site. MCP: `gemflow_parallax_plan|build|status`.
- `pillow` dependency; `gemflow doctor` reports `nlm` and `pdftoppm`.

## 0.1.0
- Initial release: Flow Music, Gemini web and Flow routing with an approval-gated AI Studio fallback.
