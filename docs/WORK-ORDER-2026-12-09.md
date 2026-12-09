# 작업지시서 — gemflow Flow 전용화 · Nano Banana 3 · NotebookLM · 패럴랙스 (2026-12-09)

요청자 선언: 아래 전부를 **100% 완료될 때까지** 배치로 수행한다. 완료 기준은 각 항목의 "검증"을 통과한 증거(테스트 출력, 실측 파일)이다.
진행 표시: `[x]` 완료+검증, `[ ]` 미완, `[~]` 외부 제약으로 불가(사유 기록).

## 배경(근거)
- gflow 직접 호출은 되는데 gemflow는 막힌 원인: gemflow가 Flow의 1회성 `PUBLIC_ERROR_UNUSUAL_ACTIVITY`를 DB에 **영구 차단**으로 저장하고 이후 gflow 호출 자체를 건너뜀(`blocks` 테이블).
- Flow(flow.google.com) 실측: Nano Banana 3 = 네이티브 2K·**진짜 투명 배경**·사고 수준 3단계·x1~x4·참조 최대 14장. 프롬프트만으로 RGBA PNG(2048², 투명 80.6%) 생성 확인.
- NotebookLM(notebooklm-mcp-cli 0.17.0): comic/audio/video/slides/infographic/report/quiz/flashcards/mind_map/data_table 지원. 계정 인증·한도(100%) 확인.

## 작업 항목

### 1단계 — 완료 (커밋 전 상태로 이미 구현·테스트됨)
- [x] **WO-01 차단 로직 제거**: `blocks` 저장·건너뛰기·`unblock`·quota 차단 목록 삭제. 거절 시 그 작업만 실패 + 대기 안내(`BLOCKED_HINT`, `gemflow retry`). 검증: `test_blocked_stops_with_wait_hint_and_is_not_persisted`.
- [x] **WO-02 이미지·영상은 Flow 전용**: `order.image/video = ["flow"]`(Gemini 웹 폴백 제거). 소진 시 승인 후 API만. 검증: `test_image_flow_quota_goes_to_api_approval_never_to_gemini_web`.
- [x] **WO-03 이미지 기본 모델 Nano Banana 3**: `flow_image_model="nano3"`. 검증: `test_default_image_model_is_nano_banana_3`.
- [x] **WO-04 Flow 이미지 기능 확장**: `--thinking`, `--project`, `--character`, Flow 미디어 UUID 참조, 모델별 참조 수 한도(nano3=14), `gemflow upscale`(2k/4k), MCP `gemflow_image`/`gemflow_image_upscale`, 결과 `meta.media_ids`.

### 2단계 — 안정화
- [x] **WO-05 Flow 안정화**: (a) 이미지가 `ui-selector-drift`(비율 드롭다운 클릭 실패)로 실패하면 **headed로 1회 자동 재시도**(실측: headless 실패 → headed 성공; 과금 없음 확인된 경우에만). (b) 같은 계정의 Flow 제출 사이 **최소 간격**(연속 제출이 비정상 활동 거절의 원인). 설정 `flow_submit_gap_s`, `flow_headed_retry`.
  검증: 재시도·간격 단위 테스트.
- [x] **WO-06 투명 배경 이미지**: `GenRequest.transparent`, CLI `--transparent`, MCP 인자. 프롬프트에 투명 지시를 붙이고 결과 PNG의 **알파를 검사**(`gemflow/alpha.py`: 투명 비율·반투명 비율·RGBA 여부), 알파가 없으면 실패 처리. 검증: 단위 테스트 + 실제 Flow 생성 1건에서 투명 비율 ≥ 20%.

### 3단계 — NotebookLM 파이프라인
- [x] **WO-07 NotebookLM 통합** (`gemflow/notebook.py`): `nlm` CLI 래핑(노트북 생성 → 소스 추가(텍스트/URL/YouTube/파일) → 산출물 생성 → 상태 대기 → 다운로드). 지원 산출물: **comic, audio(팟캐스트), video, slides, infographic, report, quiz, flashcards, mindmap, data-table**.
  - 흑백만화 = `comic` + `focus`에 흑백 스타일 지시(스타일 옵션에 흑백이 없음 → focus로 요청, 결과 검증은 실생성).
  - **자연어 입구**: `gemflow make "<요청>"` — "이 소재로 흑백만화 만들어줘"/"팟캐스트 만들어줘" 등 한·영 키워드로 산출물 종류·스타일·길이·방향을 판정(결정적 규칙, LLM 불필요). 모호하면 사용 가능한 선택지를 안내.
  - CLI `gemflow studio ...`, MCP `gemflow_make`/`gemflow_studio`.
  - 사용량 확인(`nlm usage`) 후 생성, 오래 걸리는 작업은 job처럼 상태 파일에 기록·재개 가능.
  검증: 가짜 `nlm` 러너 단위 테스트 + **실계정 스모크 1건**(가장 가벼운 산출물).

### 4단계 — 패럴랙스 파이프라인
- [x] **WO-08 패럴랙스** (`gemflow/parallax.py`): Google `nano-banana-parallax` 워크플로를 Flow 전용으로 구현. 장면 스펙(JSON: 장면별 `z-scene/z-mid/z-near` 프롬프트·스타일 앵커·카피) → 장면 배경 생성 → 같은 장면을 `--ref`로 참조해 **투명 레이어** 생성 → 알파 검사·재시도 → WebP 변환 → 정적 `index.html`(스크롤 연동 3층 패럴랙스, 포인터 패럴랙스, 접근성: reduced-motion) 조립. 장면 스펙 초안 생성기(`gemflow parallax plan "<브리프>"`)는 템플릿 규칙(5~6장면, 열기·중간3·마무리).
  - CLI `gemflow parallax plan|build`, MCP `gemflow_parallax_build`.
  - API 키 불필요(Flow 투명 생성 사용). 제출 간격은 WO-05 규칙을 따른다.
  검증: 가짜 Flow 러너 단위 테스트(조립 결과 HTML·파일 구조) + 실제 1장면(레이어 3장) 생성 스모크.

### 5단계 — 마무리
- [x] **WO-09 문서·테스트**: README 갱신(차단 제거, Flow 전용, nano3, 투명, upscale, make/studio, parallax), 전체 테스트 통과.
- [x] **WO-10 기록·커밋**: 세컨드브레인 원장 갱신, 로컬 커밋(푸시하지 않음; 저장소는 공개이므로 개인정보 테스트 `test_no_personal_data` 통과 확인).

## 외부 제약으로 불가 — 사유 기록
- [~] Flow UI의 14종 비율(8:1·21:9 등)과 1K/2K 해상도 선택: gflow CLI가 `--aspect` 5종만 받고 해상도 옵션이 없음. gflow 업스트림 지원 시 `Settings`만 확장. (현재 gemflow는 gflow가 받는 5종만 통과.)
- [~] Flow 도구(Image Extract·SVG Editor 등) 직접 호출: gflow에 해당 명령 없음, 도구 앱은 샌드박스 iframe(자동화 불안정). 대안: 투명 생성(WO-06)으로 레이어 확보.
- [~] AI Studio/Vertex API 키 경로 확장: Flow가 투명 이미지를 지원하므로 불필요. 키가 없어도 모든 항목이 동작해야 한다.
- 알림: Nano Banana Pro는 12-22 지원 중단 예정 → `--pro` 사용 시 경고 표기(WO-05에 포함).

## 실행 규칙
- 항목마다 테스트 먼저(실패 확인) → 구현 → 전체 테스트 → 체크박스 갱신.
- 실서비스(Flow/NotebookLM) 호출은 스모크 1건씩만, 연속 제출 간격 준수.
- 비용 발생 경로(AI Studio API)는 호출하지 않는다.


## 완료 기록 (2026-12-09, 전체 테스트 337 통과)
| 항목 | 증거 |
|---|---|
| WO-05 | `tests/test_flow_stability.py` — headed 1회 재시도(과금 불명 시 제외·영상 제외), `flow_submit_gap_s`(30~60초) 간격, Pro 경고. 실측: 헤드리스 선택자 실패 → headed 성공. |
| WO-06 | `gemflow image --transparent` 실생성: 2048² RGBA, 투명 61.4%, 모델 BELUGA_THINKING_MED(Nano Banana 3), `meta.media_ids` 기록. |
| WO-07 | 실계정 스모크: `gemflow make "…흑백 만화를 세로로 한 페이지…"` → 노트북 생성·소스 추가·comic 생성(queued→completed)·PDF 다운로드(세로 1페이지 5컷, 한글 말풍선). **발견: NotebookLM이 `focus`의 흑백 지시를 무시하고 컬러로 그림** → `to_monochrome_pdf`(pdftoppm+Pillow)로 로컬 흑백 변환을 보장(채도 0 확인), 원본 컬러도 함께 보관. |
| WO-08 | 실계정 스모크: 1장면(배경+중경+전경) Flow 생성 → 투명 96.1%/88.6%, 2720×1530 WebP → `index.html`. 브라우저에서 3개 이미지 로드, 스크롤 시 층별 속도 차(0.4/0.8/1.2)와 표지 제목 페이드 확인. reduced-motion 환경에서는 정적 표시(의도). |
| WO-09 | README(차단 제거·Flow 전용·nano3·투명·upscale·make/studio·parallax·doctor), 테스트 337 통과. |
| WO-10 | 세컨드브레인 기록, 로컬 커밋(푸시 안 함). |

## 남은 한계 (사용자 확인 필요)
- 흑백: NotebookLM이 컬러로 그리므로 **후처리 흑백(회색조+대비)**이다. 먹선·스크린톤을 새로 그리는 것이 아니다.
- 14종 비율·1K/2K 선택은 gflow 업스트림 대기(위 "외부 제약").
- 이미 떠 있는 gemflow MCP 서버는 재시작해야 새 도구가 보인다.
