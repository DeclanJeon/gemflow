# gemflow 설계 문서

- 작성일: 2026-12-02
- 상태: 초안 (사용자 승인 전)
- 이름 `gemflow`는 가칭이다.

## 1. 의도 — 왜 만드는가

사용자는 Gemini 유료 구독(Google AI 플랜)을 쓰고 있다. 이 구독으로 받는 생성 한도(음악·이미지·영상)를 터미널과 에이전트에서 **최대한 활용**하는 것이 목적이다.

- 이미 설치된 `gflow`(Google Flow 자동화)는 영상·이미지만 다룬다. 음악은 다루지 않는다.
- Gemini 웹(gemini.google.com)은 음악·이미지·영상 생성을 구독 한도 안에서 제공한다. 프로그램으로 호출하는 공식 경로는 없다.
- 구독 한도가 떨어지면 Google AI Studio API(Gemini Developer API)로 이어서 만든다. 이 경로는 사용량만큼 과금된다.
- 장기 목표는 Google 생성 서비스 전반을 하나의 도구로 쓰는 것이다. 첫 버전은 음악·이미지·영상으로 한정한다.

성공의 모습: 사용자나 에이전트가 `gemflow music "..."` 한 줄을 실행한다. 그러면 구독 한도 안에서 결과 파일이 저장된다. 한도가 떨어졌으면 비용을 보여 주고 승인을 받은 뒤에만 API로 만든다.

## 2. 목표 / 비목표 / 반목표

### 목표
1. Gemini 웹에서 **음악** 생성과 다운로드를 한다. 첫 버전의 핵심 신규 기능이다.
2. Gemini 웹에서 **이미지·영상** 생성과 다운로드를 한다.
3. Flow 영상·이미지는 **설치된 gflow를 호출**해서 쓴다. gflow 코드는 복사하지 않는다.
4. 구독 한도가 소진되면 AI Studio API로 대체한다. 이때 **매번 사용자 승인**을 받는다.
5. 진입점은 두 가지다. 사람이 쓰는 CLI(`gemflow`)와 에이전트가 쓰는 MCP 서버다.
6. **gflow 자동 업데이트**를 한다. GitHub에 새 릴리스가 나오면 설치하고 점검한다. 실패하면 이전 버전으로 되돌린다.
7. 모든 작업의 기록을 남긴다. 어느 경로로 만들었는지, 얼마를 썼는지, 결과 파일이 어디 있는지 남긴다.

### 비목표 (첫 버전에서 하지 않음)
- NotebookLM, Whisk, Google Vids, Stitch 등 다른 Google 서비스. 첫 버전이 안정된 뒤 하나씩 별도 공급자로 추가한다. 구조는 미리 열어 둔다.
- Gemini AI 크레딧(구독 외 추가 구매분) 사용. 사용자가 명시적으로 제외했다.
- Vertex AI 경로.
- 여러 Google 계정을 자동으로 돌려 가며 한도를 늘리는 기능.
- GUI·웹 대시보드.
- gflow 포크나 gflow 코드 수정.

### 반목표 (동작은 해도 이렇게 되면 실패)
- **승인 없이 돈이 나가는 경우.** 비대화형 실행, 에이전트 실행, 재시도, 자동 업데이트를 포함해 어떤 경로로든 승인 없이 과금되면 실패다.
- **자동화 때문에 계정·프로필이 차단되는 경우.** 막힌 화면에 재시도를 반복해 차단 점수를 올리는 동작은 금지한다.
- **자동 업데이트가 작업을 깨뜨리는 경우.** gflow 업데이트 뒤 아침에 모든 영상 작업이 멈춰 있으면 실패다.
- **결과 파일이 다른 메타데이터와 섞여 출처를 알 수 없는 경우.**

## 3. 제약과 확인된 사실

| 항목 | 사실 (2026-12-02 확인) | 출처 |
|---|---|---|
| Gemini 앱 한도 | 5시간 단위와 주간 단위 한도가 있다. Pro는 기본의 4배, Ultra는 Pro의 5배 또는 20배다. 채팅과 생성이 **한 한도를 공유**하며, 영상이 가장 많이 차감된다. | support.google.com/gemini/answer/16275805 |
| Gemini 앱 음악 | 모든 등급에서 쓸 수 있다. | 같은 문서 |
| Gemini 앱 영상·Nano Banana Pro | 유료 플랜만 쓸 수 있다. | 같은 문서 |
| API 무료 등급 | Lyria, Omni(영상), Nano Banana(이미지) 모두 **무료 등급이 없다.** | ai.google.dev/gemini-api/docs/pricing |
| API 가격 | `lyria-3.5`는 곡당 $0.08, `lyria-3-clip-preview`(30초)는 곡당 $0.04다. Omni와 Nano Banana는 토큰 단위로 과금된다. | 같은 문서 |
| Lyria API 형태 | `client.interactions.create(model=..., input=...)`를 쓴다. MP3(3.5는 WAV도 가능)와 가사·곡 구조 텍스트를 돌려준다. | ai.google.dev/gemini-api/docs/music-generation |
| gflow | 외부 오픈소스다(ffroliva/gflow-cli, MIT). 설치본은 0.107이고 최신은 0.111이다. 최근 일주일에 4번 릴리스했다. GitHub 릴리스와 PyPI 배포는 거의 동시에 나온다. | GitHub API, PyPI |
| gflow 출력 계약 | `--json`으로 실패 정보(`type`, `exit_code`, `exit_code_legacy`)를 돌려준다. 종료 코드는 레거시에서 신규 체계로 전환 중이다(`GFLOW_CLI_EXIT_CODES`). | gflow `_docs/ERRORS.md` |

추가 제약:
- 가격과 모델 ID는 자주 바뀐다. **코드에 고정하지 않고 설정 파일로 뺀다.**
- Gemini 웹은 공식 API가 아니다. 화면 구조가 바뀌면 조작기가 깨진다. 깨지면 **조용히 다른 경로로 넘어가지 말고** 명확히 실패한다(selector drift).

## 4. 고려한 접근과 선택

### 전체 구조

> **2026-12-02 변경 — gflow를 의존성으로 함께 설치한다.** 처음에는 "설치된 gflow를 호출만 한다"(별도 설치 전제)였으나, 공개 도구로는 gemflow 하나만 설치하면 Flow까지 동작해야 하므로 `gflow-cli`를 gemflow의 의존성으로 선언했다. 코드를 복사(vendoring)하지 않고 `--json` 계약만 읽는 원칙은 그대로이며, gemflow 자신의 인터프리터 옆에 설치된 `gflow`를 우선 사용한다(`gemflow/gflow_bin.py`). 업데이터는 그 환경 안의 gflow를 올린다.

| 안 | 내용 | 장점 | 단점 | 결정 |
|---|---|---|---|---|
| **A. gflow 위에 얹는 별도 프로젝트** | Flow는 설치된 gflow를 호출한다. Gemini 웹 조작기, API 연결, 경로 판단은 새로 만든다. | gflow 업데이트를 그대로 받는다. 우리 코드가 작다. | 프로그램 두 개를 관리한다. gflow 인터페이스가 바뀌면 연결부를 고쳐야 한다. | **채택** |
| B. gflow 포크 후 음악 추가 | 단일 프로그램이다. | 원본(8만여 줄)이 하루 단위로 바뀌어 병합 부담이 크고 갈라진다. | 기각 |
| C. API만 사용 | 단순하고 안정적이다. | 구독을 활용한다는 목적이 사라진다. | 기각 |

### Gemini 웹 조작 방식
| 안 | 내용 | 결정 |
|---|---|---|
| **실제 Chrome 화면 조작 (Playwright, headed, `channel=chrome`)** | gflow가 계정 안전을 위해 택한 방식이다. 느리지만 사람 사용과 같아 보인다. | **채택** |
| 로그인 쿠키로 내부 RPC 직접 호출 (`gemini-webapi` 류) | 빠르다. 하지만 내부 형식이 바뀌면 깨지고 자동화 티가 난다. | 기각 |

### 한도 소진 시 정책
| 안 | 결정 |
|---|---|
| **(가) 매번 승인 후 API 전환** | **채택.** 기본이자 유일한 동작이다. |
| (나) 월 상한 안에서 자동 전환 | 기각. 나중에 사용자가 원하면 설정으로 추가한다. 첫 버전에는 넣지 않는다. |
| (다) 대기열에 넣고 한도 회복까지 대기 | 기각. 단, 승인을 거절한 작업은 "보류" 상태로 남겨 나중에 다시 실행할 수 있다. |

## 5. 사용자가 정한 것 (그대로 따른다)

1. 접근 A를 쓴다. gflow는 외부 의존성으로 호출만 한다.
2. 대체 순서는 **구독 한도 → AI Studio API** 두 단계다. Gemini AI 크레딧은 쓰지 않는다.
3. API로 넘어갈 때마다 **사용자 승인**을 받는다.
4. gflow는 **GitHub에 새 릴리스가 올라올 때마다** 자동으로 업데이트한다.
5. 첫 버전 범위는 음악·이미지·영상이다.
6. MCP에서 에이전트의 승인 호출을 사용자 승인으로 믿는다(별도 확인 코드 없음).
7. 계정은 사용자가 등록한 순서가 우선순위다(코드에는 계정 이름이 없다). 모두 Gemini 유료 플랜이면 구독 한도를 차례로 쓴다.
8. gflow 업데이트 후 실제 작업이 실패해도 자동으로 되돌리지 않는다. 원인을 표시하고 수동 되돌리기를 제공한다. *(내 제안, 사용자 확인 대기)*

## 6. 설계

### 6.1 구성 요소

```
gemflow
├── cli            # Click 명령 (사람용)
├── mcp            # MCP 서버 (에이전트용, stdio)
├── router         # 종류별 경로 순서, 한도 상태, 승인 게이트
├── providers/
│   ├── gemini_web # Gemini 웹 조작기 (Playwright)
│   ├── flow       # gflow CLI 호출 어댑터
│   └── aistudio   # Gemini Developer API (google-genai SDK)
├── quota          # 경로별 한도 상태 (소진 시각, 회복 예상 시각)
├── approvals      # 승인 요청 / 승인 / 만료
├── store          # SQLite: 작업, 시도, 승인, 지출 원장
├── artifacts      # 결과 파일 + 메타데이터 사이드카
└── updater        # gflow 자동 업데이트 (systemd 타이머가 호출)
```

### 6.2 공급자 공통 계약

모든 공급자는 같은 인터페이스를 구현한다. 그래야 나중에 NotebookLM 등을 공급자 하나로 붙일 수 있다.

- `capabilities()`: 지원하는 종류(music/image/video)와 옵션(길이, 비율, 참조 이미지 등)을 알려 준다.
- `billing_kind()`: `subscription` 또는 `metered` 중 하나를 알려 준다.
- `estimate(request)`: metered 공급자만 구현한다. 예상 비용(USD, 범위 가능)을 돌려준다.
- `generate(request) -> Outcome`

`Outcome` 종류는 아래와 같다. router는 이 종류만 보고 판단한다.

| Outcome | 의미 | router 동작 |
|---|---|---|
| `Success(files, metadata)` | 성공 | 저장하고 종료 |
| `QuotaExhausted(reset_hint)` | 구독 한도 소진 | 해당 경로를 소진 상태로 기록하고 다음 경로로 |
| `Unsupported(reason)` | 이 요청 형태를 지원하지 않음 | 다음 경로로 |
| `Blocked(reason)` | WAF·reCAPTCHA·비정상 활동 감지 | **차단된 경로만 중단**하고 표시를 남긴다(6.5). 같은 계정의 다른 화면과 다른 계정의 경로로는 넘어간다. 모든 구독 경로가 차단됐으면 API로 넘어가지 않고 종료 코드 10. |
| `AuthRequired` | 로그인 필요 | 중단하고 `gemflow auth login` 안내 |
| `UiDrift(detail)` | 화면 구조 변경으로 조작 실패 | 중단하고 `doctor` 안내. 조용히 대체 경로로 넘어가지 않는다. |
| `ContentRefused(reason)` | 안전 정책 거절 | 중단. API로 넘어가도 같은 결과일 가능성이 높아 비용만 쓴다. |
| `Transient(detail)` | 네트워크·시간 초과 | 구독 경로는 최대 1회 재시도 후 중단. **metered 경로는 재시도하지 않는다** (6.4 참고) |

**원칙:** 다음 경로로 넘어가는 경우는 `QuotaExhausted`와 `Unsupported` 둘뿐이다. 나머지는 사람이 봐야 하는 문제이므로 멈춘다.

### 6.3 경로 순서 (기본값, 설정으로 변경 가능)

**계정**: 여러 개의 Google 계정을 우선순위 순서로 등록한다(`gemflow accounts`, 등록 순서가 우선순위). 한 계정의 구독 경로를 모두 쓴 뒤에 다음 계정으로 넘어가고, 모든 계정이 소진되면 API로 넘어간다. 계정 이름은 코드에 박혀 있지 않고 `accounts.toml`에 저장된다.

| 종류 | 구독 경로 순서 | 대체 (metered, 승인 필요) |
|---|---|---|
| music | Gemini 웹(main) → Gemini 웹(backup) | AI Studio `lyria-3.5` (`--clip`이면 `lyria-3-clip-preview`) |
| image | Flow(main) → Gemini 웹(main) → Flow(backup) → Gemini 웹(backup) | AI Studio Nano Banana (`gemini-3.1-flash-image`, `--pro`면 `gemini-3-pro-image`) |
| video | Flow(main) → Gemini 웹(main) → Flow(backup) → Gemini 웹(backup) | AI Studio `gemini-omni-1.2-flash` |

- gflow 기본 프로필은 현재 `backup`다. 그래서 Flow 어댑터는 항상 `--profile`을 명시해 호출한다. gflow 기본값에 기대지 않는다.
- `--account NAME`로 계정을 고정할 수 있다.
- 이미지·영상은 Flow를 먼저 쓴다. Gemini 웹 한도는 채팅과 공유되고, 영상이 그 한도를 가장 많이 먹기 때문이다. Flow는 별도 크레딧을 쓴다. 이 순서는 내가 정한 것이며 설정으로 바꿀 수 있다.
- `--via gemini|flow|api`로 경로를 강제할 수 있다. `--via api`여도 승인은 받는다.
- `quota` 모듈이 "소진" 상태로 기록한 경로는 회복 예상 시각 전까지 시도하지 않고 건너뛴다. 회복 시각은 화면에 표시되면 그 값을 쓰고, 없으면 5시간 뒤 다시 시도한다.

### 6.4 승인 게이트

metered 공급자를 호출하기 직전에만 동작한다.

1. `estimate()`로 예상 비용을 구한다. 가격표는 `~/.config/gemflow/pricing.toml`에서 읽는다. 기본값은 이 문서 3절의 값이다.
2. **CLI(터미널 연결)**: 아래처럼 묻고 `y`일 때만 진행한다.
   `구독 한도 소진(Gemini 웹: 회복 예상 03:10). AI Studio lyria-3.5로 생성: 예상 $0.08. 진행? [y/N]`
3. **CLI(비대화형)이거나 `--json`**: 생성하지 않는다. `needs_approval` 결과와 `approval_id`를 내보내고 종료 코드 `20`으로 끝난다. `gemflow approve <approval_id>`로 실행한다.
4. **MCP**: 도구가 `{"status": "needs_approval", "approval_id", "provider", "model", "estimate_usd", "reason", "expires_at"}`를 돌려준다. 에이전트는 사용자에게 묻고, 사용자가 동의하면 `gemflow_approve(approval_id)`를 호출한다. **에이전트의 승인 호출을 사용자 승인으로 믿는다**(사용자 결정 (a)). 도구 설명과 반환 메시지에 "사용자에게 비용을 보여 주고 동의를 받은 뒤에만 호출할 것"을 명시한다. 원장에는 승인 경로(`cli-tty` / `cli-approve` / `mcp`)를 기록해 나중에 확인할 수 있게 한다.
5. 승인은 **요청 1건에만** 유효하다. 15분이 지나면 만료되고, 내용이 바뀌면 무효다. 같은 요청인지 판단하려고 요청 내용의 해시를 저장한다.
6. 승인을 거절하거나 만료된 작업은 `held`(보류) 상태로 남는다. 한도가 회복된 뒤 `gemflow retry <job_id>`로 구독 경로부터 다시 시도할 수 있다.
7. **승인 기능을 끄는 플래그는 첫 버전에 없다.** `--yes`도 넣지 않는다.
8. **승인 1건 = API 호출 1회** *(내 결정, 빌더 점검 반영)*. 승인된 호출이 시간 초과·연결 끊김으로 끝나면 재시도하지 않는다. 서버에서 이미 생성·청구됐을 수 있기 때문이다. 이때 작업은 `failed`, 지출 원장에는 `과금 불명`(예상 금액)으로 기록하고 멈춘다. 다시 하려면 새 승인이 필요하다.
9. **예상 비용은 참고값이다** *(내 결정)*. 다만 과다 청구를 막기 위해, metered 호출은 요청에서 정한 길이·개수·해상도를 그대로 고정해 보낸다. 토큰 과금 모델(Omni, Nano Banana)의 단가와 기본 출력량은 1단계 구현 때 가격 문서에서 조사해 `pricing.toml` 기본값으로 넣는다. 표시는 범위로 한다("$0.04~0.12").


### 6.5 Gemini 웹 조작기

- **프로필**: `~/.local/share/gemflow/profiles/<name>/`에 둔다. gflow 프로필과는 **분리**한다. 같은 Chrome 프로필 폴더를 두 프로세스가 동시에 열 수 없고, 차단 점수도 프로필별로 따로 관리하기 위해서다. 로그인은 `gemflow auth login --profile <name>`으로 한 번 한다(headed Chrome, 사용자가 직접 로그인).
- **브라우저**: 시스템 Chrome을 `channel=chrome`, headed로 띄운다. Chrome이 없으면 실패한다. 번들 Chromium으로 몰래 바꾸지 않는다. 시작 옵션(자동화 플래그 처리 포함)은 gflow `auth/real_chrome.py`의 방식을 참고한다.
- **동작 속도**: 클릭·입력 지연에 ±25% 무작위 흔들림을 준다. 여러 건을 연속 제출할 때는 사이에 무작위로 쉰다. 기본값은 gflow보다 보수적인 5~15초다.
- **한 번에 하나**: 프로필당 동시 작업은 1개다. 파일 잠금으로 보장하고, 나머지는 대기한다.
- **작업 흐름(종류 공통)**: 새 채팅을 연다 → 종류에 맞는 도구(음악/이미지/영상)를 선택하거나 프롬프트로 지시한다 → 제출한다 → 결과 요소가 나타날 때까지 조건으로 기다린다(고정 sleep 금지) → 다운로드 버튼으로 원본 파일을 받는다 → 응답 텍스트(가사 등)를 저장한다.
  - 새 채팅을 여는 이유: 긴 대화는 한도를 더 소모한다(Gemini 도움말).
- **상태 판별**: 화면에서 아래 상태를 인식해 `Outcome`으로 바꾼다.
  - 한도 소진 문구와 회복 시각 → `QuotaExhausted`
  - 로그인 화면 → `AuthRequired`
  - 비정상 활동·캡차 → `Blocked`
  - 거절 문구 → `ContentRefused`
  - 예상한 요소가 없음 → `UiDrift`
- **차단 상태 저장** *(내 결정, 빌더 점검 반영)*. `Blocked`가 나오면 **차단된 경로**(`flow:<계정>` 또는 `gemini_web:<계정>`)에 표시를 저장한다. *(2026-12-02 실측 후 변경: 처음에는 계정 단위로 두 화면 모두 막았으나, Flow의 봇 점수는 브라우저 프로필 단위라 같은 계정의 Gemini 웹까지 막을 이유가 없어 경로 단위로 좁힘. `gemflow unblock <계정>`은 그 계정의 모든 경로 표시를 지움.)* 다른 계정은 계속 쓴다. gflow 문서상 프로필끼리는 차단 점수를 공유하지 않기 때문이다. 표시가 있는 동안에는 해당 계정의 구독 경로를 일절 시도하지 않는다. 에이전트가 같은 명령을 반복 호출해도 브라우저를 열지 않고 즉시 종료 코드 10을 돌려준다. 해제는 사람이 `gemflow unblock <계정>`으로만 한다. 자동 냉각 시간은 두지 않는다. 차단 점수가 언제 풀리는지 알 수 없어서, 사람이 확인하고 푸는 쪽이 안전하다.
- **selector 관리**: 화면 요소 위치 정보는 코드와 분리해 `selectors/gemini_web.toml` 한 파일에 둔다. 화면이 바뀌면 이 파일만 고친다.
- **플랜 감지**: 처음 로그인할 때 화면에서 플랜 등급(Plus/Pro/Ultra)을 읽어 기록한다. 실패해도 동작에는 영향이 없다.
- **`gemflow doctor --live`**: 한도를 쓰지 않는 점검이다. 로그인 상태, 도구 메뉴 존재, 필요한 selector 존재를 확인한다. 생성 요청은 보내지 않는다.

### 6.6 Flow 어댑터 (gflow 호출)

- gflow를 **CLI 하위 프로세스로 호출**하고 `--json` 출력만 해석한다. gflow의 파이썬 내부 모듈은 import하지 않는다. 내부는 업데이트마다 바뀌기 때문이다.
- 항상 다음 환경변수를 넣어 호출한다.
  - `GFLOW_CLI_UPDATE_CHECK=0`: 업데이트는 우리 updater가 맡는다.
  - `GFLOW_CLI_EXIT_CODES=2`: 신규 종료 코드 체계를 미리 쓴다.
- 실패 판별은 JSON 오류의 `type`(URI)을 1순위로, `exit_code_legacy`를 2순위로 쓴다. 매핑 예:

| gflow 오류 | Outcome |
|---|---|
| 일일·분당 모델 한도(레거시 21), RateLimit, 크레딧 부족 | `QuotaExhausted` |
| WAF·비정상 활동(10) | `Blocked` |
| 인증(3) | `AuthRequired` |
| selector·UI 도달 불가(23, 28) | `UiDrift` |
| 미지원 형태(36), 등급 거절(22) | `Unsupported` |
| 콘텐츠 정책 | `ContentRefused` |
| 크레딧 상한 초과(45) | `QuotaExhausted`가 아니라 **중단** (사용자가 정한 상한) |

- 사용하는 명령은 `image t2i`, `image i2i`, `video` 생성 명령, `credits --json`, `auth status`다. 정확한 하위 명령과 옵션 목록은 코드의 `flow/contract.py` 한 곳에 상수로 정의한다. 이 목록이 6.8절 업데이트 점검의 기준이 된다.
- 영상 생성에는 항상 `--max-credits`를 넘긴다. 기본값은 설정 파일에 둔다. Flow 크레딧도 구독에 포함된 자원이므로 한 번에 과하게 쓰지 않기 위해서다.
- 계정과 gflow 프로필의 대응은 설정으로 둔다. 기본값은 `main → main`, `backup → backup`다.
- **출력 해석은 관대하게 한다.** gflow는 `--json` 형식을 "stable contract"로 선언한다(`json_output.py`). 다만 CHANGELOG상 필드 이름 변경(`deleted`→`trashed`), 값 변경(`charged: yes`→`maybe`), 종료 코드 체계 전환(레거시 코드 제거 예정), 모델 퇴역(2026-12-05 `veo-fast` 등)이 실제로 있었다. 그래서 아래 원칙을 지킨다.
  - 모르는 필드는 무시한다.
  - 오류는 `type` URI의 마지막 부분으로 분류한다. 모르는 `type`이면 `exit_code`로, 그래도 모르면 `UiDrift("gflow 결과 해석 불가")`로 처리한다.
  - `charged` 값을 원장에 그대로 기록한다.
  - 모델은 이름을 고정하지 않는다. `gflow models --json`에서 고른다.
  - `warnings`의 `model_retiring` 경고는 사용자에게 그대로 전달한다.

### 6.7 AI Studio 공급자

- 공식 `google-genai` SDK를 쓴다.
- API 키는 `GEMINI_API_KEY` 환경변수에서 먼저 찾고, 없으면 `~/.config/gemflow/.env`(권한 0600)에서 읽는다. 키가 없으면 이 경로를 `Unsupported`로 처리한다. 즉 구독 한도가 소진되었을 때 "API 키 없음"으로 멈춘다.
- 모델 ID와 가격은 `pricing.toml`과 `models.toml`에서 읽는다.
- 실제 청구 금액은 API가 돌려주는 사용량 정보로 계산해 지출 원장에 기록한다. 사용량 정보가 없으면 예상치를 "추정"으로 표시해 기록한다.
- `gemflow spend`로 이번 달 API 지출 합계를 본다.

### 6.8 gflow 자동 업데이트

- **실행 단위**: systemd 사용자 타이머 `gemflow-gflow-update.timer`가 30분마다 `gemflow updater run`을 실행한다. 설치는 `gemflow updater install`, 제거는 `gemflow updater uninstall`로 한다.
- **확인**: GitHub API `repos/ffroliva/gflow-cli/releases/latest`를 조회한다. ETag 조건부 요청이라 rate limit을 소모하지 않는다. prerelease는 무시한다. 태그를 현재 설치 버전(`gflow --version`)과 비교한다.
- **PyPI 대기**: 해당 버전이 PyPI에 아직 없으면 다음 회차로 미룬다.
- **작업 중 대기**: gemflow나 gflow가 작업 중이면(잠금 파일 확인) 다음 회차로 미룬다.
- **설치**: `uv tool install gflow-cli==<버전> --force`로 버전을 정확히 지정해 설치한다. 이전 버전 번호는 기록해 둔다.
- **점검**: 과금·한도 소모가 없는 것만 한다.
  1. `gflow --version`이 새 버전인지
  2. `flow/contract.py`의 명령·옵션이 각 `--help`에 그대로 있는지
  3. `gflow auth status --json`이 성공 형식을 돌려주는지 (세션 만료는 업데이트 실패로 보지 않는다. 별도 알림만 보낸다.)
  4. `gflow capabilities`가 실행되는지
  5. **오류 응답 형식**: 존재하지 않는 `--ref` 파일로 `gflow image i2i --json`을 실행한다. 브라우저를 띄우지 않고 과금 없이(`charged: no`) 종료 코드 2와 오류 JSON을 돌려주는 것을 확인했다(2026-12-02, v0.107). 여기서 어댑터가 쓰는 필드(`status`, `error.type`, `charged`, `exit_code`)가 그대로인지 본다.
  6. `gflow models --json`이 해석되고, 설정한 기본 모델이 목록에 있는지 본다.
- **실패 시**: 이전 버전으로 다시 설치하고, 그 버전을 차단 목록(`~/.local/state/gemflow/gflow-blocked.json`)에 넣는다. `notify-send`로 알리고 로그에 남긴다. 차단된 버전은 다시 시도하지 않는다. 다음 새 버전이 나오면 그 버전으로 다시 시도한다. `gemflow updater unblock <버전>`으로 수동 해제할 수 있다.
- **성공 시**: 로그와 `notify-send`로 알린다(설정으로 끌 수 있다).
- **gemflow 자체 업데이트**는 이 범위가 아니다.
- **실사용 중 문제 — 자동으로 되돌리지 않는다** *(사용자 질문 후 수정)*. 실제 작업이 실패해도 원인이 gflow 새 버전인지, Google Flow 화면 변경인지 구분할 수 없다. 후자라면 새 버전이 오히려 고친 버전일 수 있다. 그래서 자동으로 되돌리면 상황을 더 나쁘게 만들 수 있다. 대신 아래처럼 처리한다.
  - Flow 어댑터가 "해석 불가"나 `UiDrift`로 실패하면, 마지막 gflow 업데이트 시각을 함께 보여 준다. 예: `gflow 0.111.0으로 3시간 전 업데이트됨. 의심되면: gemflow updater rollback`
  - `gemflow updater rollback`은 직전 버전으로 되돌리고 현재 버전을 차단 목록에 넣는다.
  - 크레딧을 쓰는 실제 생성 점검은 하지 않는다.

### 6.9 결과물과 기록

- **출력 위치**: 기본값은 `~/gemflow-output/<종류>/<YYYY-MM-DD>/`이고, `--out`과 설정으로 바꿀 수 있다.
- **파일 이름**: `<시각>_<작업ID 앞 8자>_<공급자>.<확장자>`
- **사이드카**: 결과 파일마다 같은 이름의 `.json`을 둔다. 내용은 프롬프트, 종류, 공급자, 모델, 구독/과금 구분, 비용(실제 또는 추정), 승인 ID, 가사·텍스트 응답, 시각, gemflow·gflow 버전이다.
- **SQLite** (`~/.local/state/gemflow/gemflow.db`): 아래 표를 둔다.
  - `jobs`: 상태는 queued/running/succeeded/failed/held
  - `attempts`: 경로별 시도와 Outcome
  - `approvals`
  - `spend`
  - `quota_state`
- **조회 명령**: `gemflow jobs`, `gemflow show <id>`, `gemflow retry <id>`, `gemflow spend`, `gemflow quota`

### 6.10 CLI 표면 (첫 버전)

```
gemflow auth login|status|list [--account NAME]
# 생성 명령은 모두 --account 로 계정 고정 가능
gemflow music  PROMPT [--clip] [--image REF] [--via gemini|api] [--out] [--json]
gemflow image  PROMPT [--ref FILE...] [--aspect] [-n] [--pro] [--via flow|gemini|api] [--out] [--json]
gemflow video  PROMPT [--initial-frame FILE] [--aspect] [--duration] [--via flow|gemini|api] [--max-credits] [--out] [--json]
gemflow approve APPROVAL_ID
gemflow jobs | show ID | retry ID | quota | spend
gemflow doctor [--live]
gemflow unblock ACCOUNT
gemflow updater run|install|uninstall|status|rollback|unblock VERSION
gemflow mcp            # stdio MCP 서버
```

- 공급자마다 지원하는 옵션이 다르다. 요청한 옵션을 지원하지 않는 공급자는 `Unsupported`로 건너뛴다. 모든 공급자가 지원하지 않으면 시작 전에 사용법 오류로 끝낸다.

### 6.11 MCP 도구

- 생성: `gemflow_music`, `gemflow_image`, `gemflow_video`
- 승인·작업: `gemflow_approve`, `gemflow_job`, `gemflow_retry`
- 조회: `gemflow_quota`, `gemflow_spend`
- 생성 도구는 끝날 때까지 기다린 뒤 결과를 돌려준다. 결과는 파일 경로와 사이드카 내용이다.
- **긴 작업 처리** *(내 결정, 빌더 점검 반영)*. MCP 클라이언트의 도구 호출 시간 제한은 보통 서버별 `timeout` 설정이다. 영상은 이보다 오래 걸릴 수 있다. 그래서 작업은 MCP 서버 프로세스 안에서 백그라운드로 돌린다. 생성 도구는 최대 150초(설정 가능)까지 기다린다. 그 안에 끝나지 않으면 `{"status": "running", "job_id"}`를 돌려준다. 에이전트는 `gemflow_job(job_id)`로 이어서 확인한다. 클라이언트 연결이 끊겨도 작업은 계속되고 결과는 DB와 파일로 남는다.
- **중복 방지**: 같은 요청 해시를 가진 작업이 `running`이면 새로 만들지 않고 그 `job_id`를 돌려준다. 한도를 중복으로 쓰지 않기 위해서다.

### 6.12 종료 코드 (CLI)

| 코드 | 의미 |
|---|---|
| 0 | 성공 |
| 1 | 분류되지 않은 오류 |
| 2 | 사용법·입력 오류 |
| 3 | 로그인 필요 |
| 10 | 차단(WAF·비정상 활동) |
| 20 | 승인 필요 (비대화형) |
| 21 | 모든 경로 한도 소진. 승인 거절도 포함하며, 작업은 held 상태가 된다. |
| 23 | 화면 구조 변경(UiDrift) |
| 30 | 콘텐츠 거절 |
| 40 | 일시적 오류, 재시도 후에도 실패 |

## 7. 테스트 방식

- **단위**: 가짜 공급자로 router를 검증한다.
  - 경로 순서
  - 넘어가는 조건 2가지와 멈추는 조건들
  - 승인 게이트: 비대화형에서 절대 과금하지 않는지, 만료, 해시 불일치
  - 지출 기록
- **Flow 어댑터**: 실제 gflow `--json` 성공·오류 출력 견본을 고정 파일로 저장해 매핑을 검증한다.
- **Gemini 웹 조작기**:
  - 상태 판별은 저장한 HTML 견본으로 검증한다(한도 소진, 로그인, 결과 화면).
  - 실제 생성 테스트는 `-m live`로 표시하고 수동으로만 실행한다.
- **AI Studio**: SDK 호출부를 모의 객체로 검증한다. 실제 API 호출 테스트는 `-m billed`로 표시하고 수동으로만 실행한다.
- **업데이터**: 임시 uv 도구 디렉터리에서 설치 → 점검 실패 → 되돌림 흐름을 검증한다. 가짜 릴리스 응답을 쓴다.

## 8. 단계 (권장 순서)

1. 골격, 설정, SQLite, router, 승인 게이트, AI Studio 공급자(음악 먼저). 이 단계만으로도 승인 기반 API 음악 생성이 동작한다.
2. Gemini 웹 조작기: 로그인, `doctor --live`, **음악**. 첫 버전의 핵심이다.
3. Flow 어댑터와 이미지·영상 경로.
4. Gemini 웹 이미지·영상.
5. gflow 자동 업데이터와 systemd 타이머.
6. MCP 서버. MCP 클라이언트 설정 등록은 사용자 승인 후에 한다.

## 9. 빌더에게 맡기는 것

- 모듈 내부 구조, SQLite 스키마 세부, 설정 파일 키 이름
- Gemini 웹의 실제 selector와 화면 흐름. 2단계 시작 시 사용자의 로그인 화면을 직접 정찰해 정한다.
- 대기 시간, 시간 제한 값. 고정 sleep 대신 조건 대기를 쓴다는 원칙은 지킨다.
- 로그 형식. gflow처럼 structlog를 써도 된다.

## 10. 미확정 / 확인 필요

- 사용자의 플랜 등급(Plus/Pro/Ultra)은 첫 로그인 때 자동으로 기록한다. 설계에는 영향이 없다.
- Gemini 웹 음악의 결과 길이, 다운로드 형식, 가사 제공 여부. 2단계 정찰 때 확인한다.
- Gemini 웹 영상 결과의 워터마크 여부와 다운로드 형식.
- AI Studio API 키 발급과 결제 계정 연결은 사용자가 직접 한다.
