# Google Flow Agent 운영 플레이북

> 정본 계약: [flow-agent-spec.json](flow-agent-spec.json)  
> **계정 해석**: 개인 계정명을 하드코딩하지 않는다. `gemflow accounts list` (`~/.config/gemflow/accounts.toml`), `FLOW_AGENT_ACCOUNT` 환경변수, `--account <NAME>`, 또는 선택적 로컬 설정(`~/.config/gemflow/flow-agent.local.json`)에서 동적으로 활성 구독 계정을 선택한다.

---

## Playbook 0: 계정·프로젝트 격리 설정

특정 계정을 기본값으로 쓰거나 구독이 만료된 프로필을 로컬에서만 차단하려면 `~/.config/gemflow/flow-agent.local.json`에 둔다(스킬 저장소 밖, 개인 환경 전용):

```json
{
  "default_account": "main",
  "disabled_accounts": [
    {"account": "old-profile", "reason": "Google AI 구독 해제"}
  ]
}
```

### 다른 프로젝트와 섞이지 않게 격리하기
Flow의 **메모리**와 **`@` 미디어 라이브러리**는 프로젝트 단위다. 작품/시리즈마다 전용 프로젝트를 분리한다:
1. 작업 폴더 루트에 앵커 생성: `python3 scripts/route_flow_request.py --init-project my-series --workspace . --json` (`.flow-project.json` 생성).
2. Flow에서 새 프로젝트를 만든 뒤 UUID를 레지스트리에 바인딩: `python3 scripts/route_flow_request.py --bind-project my-series --project-id <UUID> --workspace . --json` (`~/.local/state/gemflow/flow-projects-{account}.json` + `.flow-project.json` 동기화).
3. `gemflow image --project my-series ...` / `gemflow video --project my-series ...`처럼 프로젝트 키를 고정한다(지정 시 `gemini_web` 공유 스레드 폴백이 차단된다).

---

## Playbook 1: 영상 프리프로덕션(및 프로덕션) 이미지·영상 제작

영상에 필요한 레퍼런스 이미지(캐릭터·공간·소품)와 시리즈 일관성 이미지는 **하나의 Flow 프로젝트 안에서** 만든다. 후속 영상 프로덕션을 Flow 밖에서 진행하더라도 **프로젝트 메모리 + `Nano Banana 3`(`2K`·사고 수준·다중 변형) + `@` 참조** 때문에 Flow 에이전트가 유리하다. Flow 안에서 영상까지 이어갈 때는 `@` 멘션으로 즉시 연결한다.

1. **프로젝트 준비**: `https://flow.google.com/` → `프로젝트` 탭에서 전용 프로젝트 생성(또는 기존 프로젝트 열기).
2. **사전 설정 점검 (`설정`)**:
   - `일반 > 새 Flow 에이전트 사용`: **ON**
   - `일반 > 무음 동영상 반환`: 대사·내레이션·BGM이 필요하면 **OFF**, 후반에서 별도 더빙할 무음 클립이면 **ON**
   - `에이전트 > 생성하기 전에 확인`: **항상**(권장) — 의도치 않은 크레딧 대량 소진 방지
   - `에이전트 > 이미지 기본값`: `Nano Banana 3`, 원하는 비율(`9:16` / `16:9`), `2K` (`Nano Banana Pro`는 12/22 지원 중단 예정이므로 회피)
   - `에이전트 > 동영상 기본값`: `Omni 1.2 Flash` 또는 `Veo 3.1 - Lite`, 비율 고정
3. **메모리 등록 (`설정 > 메모리 > 새로 추가`)**:
   - `메모리 제목`: 프로젝트 스타일/캐릭터 식별자
   - `메모리 설명`: 화풍, 색감, 금지사항(예: 자막·텍스트·로고 금지), 인물 고정 특징
   - `참조 추가`: 기준 시트가 이미 있으면 함께 첨부
4. **프리프로덕션 이미지 생성 (Flow Agent `표준` 모드)**:
   - 에이전트에게 캐릭터 시트·배경 키프레임·소품 이미지를 요청해 프로젝트 미디어에 축적한다.
5. **프로덕션 영상 생성 (Flow Agent `표준` 또는 `심층적 사고`)**:
   - 작성기에서 `@` 또는 `+`(`프롬프트 상자에 소재 추가`)로 방금 만든 기준 이미지를 참조로 붙이고 영상 생성을 지시한다.
   - `@` 오버레이를 취소할 때는 `Backspace`가 아니라 **`Escape`**로 닫는다.

---

## Playbook 2: 멀티샷 통합 영상(최대 60초) — `심층적 사고`

내레이션, 여러 샷의 연속 서사, Lyria 배경음악, 모션그래픽이 필요한 경우:

1. 작성기 우측 `표준 settings_2` → 모드를 **`심층적 사고`** (Gemini Neon, 6시간 단위 할당량)로 전환한다.
2. 대사/내레이션/BGM이 필요하면 `설정 > 일반 > 무음 동영상 반환`이 **OFF**인지 확인한다.
3. 샷 리스트·화자·시간 배분·음향/음악 지시를 한 스레드에 명확히 제시한다.
4. 생성 결과에서 특정 샷·타이틀·오디오 타이밍만 어긋나면 전체를 다시 만들지 말고 해당 부분만 **부분 수정(Targeted Edit)**으로 지시한다.

---

## Playbook 3: 애셋 수정 · 변형 · 정리

- **부분 수정**: "방금 만든 2번 컷의 조명만 비 오는 밤 톤으로 바꿔줘"처럼 기존 미디어/샷을 지목해 수정.
- **일괄 변형**: "이 캐릭터 포즈 변형 4개 만들어줘"처럼 한 번에 변형 생성(`x1`~`x4`).
- **정리**: 에이전트에게 파일 이름 변경, 컬렉션(Collections) 묶기, 불필요한 실패 컷 정리를 지시해 프로젝트 미디어가 어지러워지지 않게 유지.

---

## Playbook 4: `/` 직접 명령 또는 `gemflow`로 전환해야 할 때

다음 경우에는 Flow 에이전트 대신 **직접 명령(`/`)** 또는 **`gemflow`**를 쓴다:

- **정확한 시작+종료 프레임 보간**: 작성기에 `/animate` 입력 (`시작`/`종료` 슬롯 고정).
- **모델·초·슬라이더를 한 치 오차 없이 고정**: `/video` + 설정 팝오버(`Veo 3.1 - Lite` 4/6/8초 또는 `Omni 1.2 Flash` 3~15초 슬라이더).
- **스틸 이미지 1~8장(프리프로덕션·시리즈·2K/특수비율 불필요, 여러 장은 `--count`로 한 번에)**: `gemflow image` (`gemini.google.com/agent`, 단발 시안·썸네일 등 속도가 최우선일 때). `--model`/`--pro` 지정 시에만 `flow` 직접(`/image`).
- **단독 음악/BGM/스템 분리**: `gemflow music` 또는 `gemflow music-stems`.

---

## 안전 및 운영 가드레일

- **락 준수**: 활성 계정의 Chrome 프로필은 `gemflow`와 `~/.local/state/gemflow/locks/gemini-{account}.lock`을 공유한다. 실행 중인 `chrome`을 `pkill`하지 않는다.
- **크레딧 보호**: 에이전트 채팅/질의·메모리 설정·스토리보드 구상은 크레딧을 쓰지 않지만, 미디어 생성은 Flow 크레딧을 소모한다(`생성하기 전에 확인 = 항상` 권장).
