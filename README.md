# gemflow

Gemini 유료 구독의 생성 한도를 먼저 쓰는 음악·이미지·영상 생성기입니다. 구독 한도가 떨어지면 **사용자가 승인한 경우에만** AI Studio API로 이어서 만듭니다. 설치된 [gflow](https://github.com/ffroliva/gflow-cli) 위에 얹혀 동작하며, gflow는 자동으로 업데이트됩니다.

- 설계: `docs/superpowers/specs/2026-12-02-gemflow-design.md`
- Gemini 웹 화면 정찰 기록: `docs/gemini-web-recon.md`

## 처리 순서 (계정 우선)

| 종류 | 구독 경로 | 대체 (승인 필요, 과금) |
|---|---|---|
| 음악 | Gemini 웹(main) → Gemini 웹(backup) | Lyria 3.5 ($0.08/곡), `--clip`이면 Lyria 3 Clip ($0.04) |
| 이미지 | Flow(main) → Gemini 웹(main) → Flow(backup) → Gemini 웹(backup) | Nano Banana 2.1, `--pro`면 Nano Banana Pro |
| 영상 | 이미지와 같은 순서 | Gemini Omni 1.2 Flash (720p 기준 약 $0.07/초) |

- 다음 경로로 넘어가는 경우는 **한도 소진**과 **미지원 요청** 두 가지뿐입니다.
- Google이 **차단**(WAF·비정상 활동)하면 차단된 경로(예: `flow:main`)만 건너뜁니다. Flow의 봇 점수는 브라우저 프로필 단위이기 때문에 같은 계정의 Gemini 웹은 계속 씁니다. 차단은 `gemflow unblock <계정>`으로만 풀립니다. 모든 구독 경로가 차단되면 API로 넘어가지 않고 종료 코드 10으로 끝납니다.
- 그 밖의 문제(로그인 만료, 화면 변경, 콘텐츠 거절, 일시 오류)가 생기면 다른 경로로 넘어가지 않고 멈춥니다.

## 사용법

```bash
gemflow music "비 오는 밤의 로파이 피아노" [--clip] [--json]
gemflow image "노란 고무 오리" --aspect 1:1 -n 2 [--ref a.png] [--pro]
gemflow video "파도치는 해변 드론샷" --aspect 16:9 --duration 8 [--initial-frame f.png]
#   공통 옵션: --via gemini_web|flow|api   --account main|backup   --json

gemflow approve <approval_id>    # 승인 대기 중인 API 생성을 1회 실행
gemflow jobs | show <id> | retry <id> | quota | spend | usage [--days 7] | unblock <계정>
gemflow auth import --account main     # 로그인된 gflow 프로필 복사
gemflow auth login --account main      # 직접 로그인 (Chrome 창)
gemflow auth status [--account main]   # 로그인 상태·이메일·플랜 확인
gemflow doctor [--live]
gemflow updater run|status|rollback|unblock <v>|install|uninstall
```

### 터미널 사용 (TTY)
구독 한도가 떨어지면 예상 비용을 보여 주고 `진행할까요? [y/N]`라고 묻습니다.

### `--json` 사용 또는 파이프로 실행할 때
결과에 `status: needs_approval`과 `approval_id`가 담기고 **종료 코드 20**으로 끝납니다. 이 경우 생성은 하지 않습니다. 진행하려면 `gemflow approve <id>`를 실행하세요. 승인은 **15분** 안에 **1회**만 쓸 수 있고, 요청 내용(참조 파일 포함)이 바뀌면 무효가 됩니다.

종료 코드: 0 성공 / 2 사용법 / 4 진행 중(백그라운드) / 3 로그인 / 10 차단 / 20 승인 필요 / 21 모든 경로 소진·보류 / 23 화면·계약 변경 / 30 콘텐츠 거절 / 40 일시 오류

## AI Studio API 키 (선택)

키가 없으면 구독 한도가 떨어졌을 때 **보류(21)** 상태로 멈춥니다.

```bash
mkdir -p ~/.config/gemflow && echo 'GEMINI_API_KEY=...' > ~/.config/gemflow/.env && chmod 600 ~/.config/gemflow/.env
```

## MCP (에이전트용)

```json
"gemflow": { "command": "/home/<user>/.local/bin/gemflow", "args": ["mcp"], "timeout": 300 }
```

- 생성 도구는 결과가 나올 때까지 최대 150초 기다립니다. 그 안에 끝나지 않으면 `status: running`과 `job_id`를 돌려주므로, `gemflow_job`으로 이어서 확인하면 됩니다.
- 결과가 `needs_approval`이면 에이전트는 **사용자에게 모델과 예상 비용을 보여 주고 동의를 받은 뒤에만** `gemflow_approve`를 호출해야 합니다.

## gflow 자동 업데이트

systemd 사용자 타이머 `gemflow-gflow-update.timer`가 30분마다 실행됩니다. 동작 순서는 다음과 같습니다.

1. GitHub의 최신 릴리스를 확인합니다(ETag).
2. 같은 버전이 PyPI에 올라왔는지 확인합니다.
3. 진행 중인 작업이 없는지 확인합니다. gemflow 작업, gflow 생성 프로세스, gflow 프로필 잠금을 모두 봅니다.
4. `uv tool install gflow-cli==X --force`로 설치합니다.
5. 과금 없는 점검을 합니다(아래 6가지).
6. 점검에 실패하면 이전 버전으로 되돌리고, 실패한 버전은 다시 설치하지 않도록 차단합니다.

점검 항목:
- 설치된 버전
- 사용하는 명령의 옵션이 그대로 있는지
- `auth status`
- `capabilities`
- 오류 JSON 형식
- 모델 목록

설치한 지 72시간 안에 Flow 작업이 실패하면 오류 메시지에 `gemflow updater rollback` 안내가 함께 나옵니다.

## Flow 메모 (실측 2026-12-02)

- **영상은 성공, 이미지는 거절**: main 프로필로 Flow 영상(omni-1.2-flash, 4초, 1280×720, 12 크레딧)을 실제로 만들었습니다. 같은 시간대에 `image t2i`는 두 계정 모두 Google이 `PUBLIC_ERROR_UNUSUAL_ACTIVITY`로 거절했습니다(과금 없음). 그래서 이미지는 Gemini 웹으로 넘어갑니다. 거절된 경로는 `gemflow unblock <계정>`으로 풀 수 있지만, 연속으로 시도하면 봇 점수만 올라갑니다.
- **영상 모델은 고정합니다.** `--model`을 넘기지 않으면 gflow가 계정의 Flow 화면에 마지막으로 선택된 모델을 쓰고, 그 모델이 지원하는 길이가 달라 실패할 수 있습니다. 기본값은 `omni-1.2-flash`(3~15초)이고 `config.toml`의 `flow_video_model`로 바꿀 수 있습니다.

## Gemini 웹 메모 (실측 2026-12-02)

- **모델 모드를 고정합니다.** 입력창의 모델 모드(자동 모드 / 일상생활 지원 Hydrogen / 심층 분석 Neon / 코드 및 복잡한 작업 카본)는 계정에 저장되는데, "심층 분석(Neon)"일 때는 음악·영상 도구가 동작하지 않았습니다("오디오 파일을 직접 생성하는 기능을 사용할 수 없어…"). gemflow는 생성 전에 `gemini_web_mode`(기본 "자동 모드")로 바꾸고, 끝나면 원래 모드로 되돌립니다. 끄려면 `config.toml`에 `gemini_web_mode = ""`.
- **서버 용량 부족**: Gemini가 "동영상 생성 트래픽이 비정상적으로 높아 최대 용량에 도달했습니다"라고 답하면 사용자 한도가 아니라 Gemini 쪽 문제입니다. 그 경로는 15분 쉬고 다음 경로(다른 계정, Flow, 승인 후 API)로 넘어갑니다.
- 한 번의 생성은 종류별 대기시간 + 5분을 넘기면 해당 프로필의 Chrome을 강제 종료합니다(멈춘 작업이 프로필 잠금을 계속 쥐는 것을 막기 위함).

## 한도·차단 기록 단위

- 한도 소진은 **경로 + 종류별**로 기억합니다(예: `gemini_web:main:video`). 영상 한도가 떨어져도 같은 계정의 음악·이미지는 계속 시도합니다.
- 업데이트가 설치 중일 때 새 생성 작업은 최대 15분 기다립니다. 비용 승인(`approve`)은 업데이트와 상관없이 바로 실행됩니다.
- gflow 업데이트 도중 프로세스가 죽어도 다음 실행에서 표시를 보고 재검증하거나 이전 버전으로 복구합니다.

## 사용량·비용 기록

- 끝난 작업은 모두 기록됩니다. 구독 경로로 만든 건수, Flow 크레딧(견적), API 달러(실제 토큰 사용량 기반, 없으면 추정)를 남깁니다.
- `gemflow usage --days 7`(MCP: `gemflow_usage`)로 경로별 합계를 봅니다. API 지출만 보려면 `gemflow spend`를 씁니다.
- 결과 파일의 `.json` 사이드카에도 비용(`cost_usd`, `cost_status`)과 `flow_credits`가 들어 있습니다.

## 저장 위치

- 결과물: `~/gemflow-output/<종류>/<날짜>/`. 파일마다 `.json` 사이드카(프롬프트, 경로, 비용, 승인 정보, 가사 등)가 함께 저장됩니다.
- 상태 DB: `~/.local/state/gemflow/gemflow.db`
- Chrome 프로필: `~/.local/share/gemflow/profiles/`
- 설정: `~/.config/gemflow/config.toml` (경로 순서, 계정, 모델 등을 바꿀 수 있습니다)
- 가격표: `~/.config/gemflow/pricing.toml`
