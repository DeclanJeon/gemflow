# Google Flow 에이전트 정찰 기록 (2026-12-19, Ultra 플랜, ko-KR)

> **계정 경계**: 반드시 **활성 Google AI Ultra 구독 계정** 프로필만 사용한다. 구독이 해제된 계정은 Flow 에이전트·크레딧 생성에 사용하지 않는다.  
> **정본 스펙 & 스킬**: [SKILL.md](../skills/flow-agent/SKILL.md) · [flow-agent-spec.json](../skills/flow-agent/references/flow-agent-spec.json)

## 1. 화면 및 작성기 구조

- **프로젝트 채팅 URL**: `https://flow.google.com/project/{project_id}/chat/new` 및 `/chat/{chat_id}`
- **작성기 (`flow-creative-agent-prompt-box`)**:
  - 입력창: `div[role='textbox'][contenteditable='true']` (`"목표를 설명하고, @ 기호를 입력하여 미디어를 추가하고, / 기호를 입력하여 직접 프롬프트를 작성하세요."`)
  - `+` 버튼(`프롬프트 상자에 소재 추가`) 및 `@` 멘션: `전체`, `스타일`, `이미지`, `동영상`, `음성`, `캐릭터`, `아바타`, `업로드` 탭 + `미디어 업로드` + `애셋 검색`. (`@` 오버레이를 닫을 때는 `Backspace`가 아니라 **`Escape`** 사용.)
  - `/` 직접 생성(`직접 생성 · 에이전트 건너뛰기`): `/image`, `/video`, `/animate`.
  - 우측 설정(`Agent settings`): `표준 settings_2` ↔ `심층적 사고`.

## 2. 설정 탭 (`설정`) 실측

| 탭 | 주요 항목 및 실측 기본값 (Ultra 계정) | 주의사항 |
|---|---|---|
| **일반** | `새 Flow 에이전트 사용` (`true`), `마우스 오버 시 사운드 재생` (`false`), `카드 세부정보 표시` (`false`), `무음 동영상 반환` (`true`), `제출 시 프롬프트 지우기` (`true`), `워터마크 표시` (`false`), `프로젝트 다운로드/삭제` | **오디오·대사·내레이션·BGM 영상 제작 전 `무음 동영상 반환`을 반드시 `false`로 확인** |
| **에이전트** | `생성하기 전에 확인`: `항상`(`true`, 생성 전 확인 요청) / `안 함`(`false`, 자동 크레딧 사용)<br>**이미지 기본값**: `Nano Banana 3`(선택됨), `Nano Banana 2.1`, `Nano Banana 2 Lite`, `Nano Banana Pro`(12/22 지원 중단 예정); 비율 14종(`16:9`), 출력 `x1~x4`(`x2`), 해상도 `1K/2K`(`2K`), 사고 `낮음/보통/높음`(`보통`)<br>**동영상 기본값**: `Omni 1.2 Flash`(선택됨), `Veo 3.1 - Lite`, `Veo 3.1 - Lite [Lower Priority]`; 비율 `16:9`/`9:16`(`16:9`), 출력 `x1~x4`(`x1`)<br>**모드**: `표준`(Gemini Hydrogen) / `심층적 사고`(Gemini Neon, 6시간 단위 할당량) | 기본은 `항상` 유지 권장. `Nano Banana Pro` 대신 `Nano Banana 3` 사용 |
| **메모리** | 프로젝트 단위 규칙·스타일·컨텍스트 저장 (`새로 추가` → `input[aria-label='메모리 제목']`, `textarea[aria-label='메모리 설명']`, `참조 추가`) | 영상 프리프로덕션 시작 시 캐릭터·스타일·금지사항 등록 |
| **아바타** | 짧은 얼굴 인증 동영상으로 본인 아바타 생성 (`아바타 만들기`) | 프레젠터/토킹헤드 제작 시 활용 |

## 3. DOM 커스텀 태그 (채팅 피드)

- 피드: `flow-chat-feed` → `.feed-scroller.has-prompt-dock`
- 요청 버블: `flow-chat-request-bubble`, `flow-chat-ingredient-row`, `flow-image-ingredient-chip`, `flow-structured-prompt-text`
- 결과 갤러리: `flow-chat-media-gallery`, `flow-image-tile`, `flow-video-tile`
- *미검증 항목*: 라이브 크레딧 미소모 원칙에 따라, `생성하기 전에 확인='항상'`일 때 나타나는 에이전트 확인 카드의 승인 버튼 셀렉터와 텍스트 전용 응답 버블 태그는 `unverified_live`로 유지한다.

## 4. 라우팅 원칙 요약

1. **영상 프리프로덕션 → 프로덕션**: 같은 Flow 프로젝트 안에서 Flow 에이전트로 이미지(레퍼런스/캐릭터/배경)와 영상을 **모두** 만든다(메모리 → 프리프로덕션 이미지 → `@` 연결 → 영상).
2. **프리프로덕션·시리즈·2K·다중 변형 이미지**: 후속 영상 프로덕션을 Flow 밖에서 하더라도 Flow 에이전트(`Nano Banana 3`, `2K`, 메모리)로 생성한다.
3. **일반 영상**: Flow 에이전트 기본 (`표준` 또는 60초 멀티샷·내레이션·리서치·모션그래픽 시 `심층적 사고`).
4. **직접 명령(`/`) 예외**: 시작+종료 프레임 보간(`/animate`)이나 Veo/Omni 정확한 모델·초 슬라이더 고정(`/video`)만 `flow_direct` 사용.
5. **단일 스틸 이미지 / 단독 음악**: 프리프로덕션·시리즈가 아닌 단일 이미지는 `gemflow image` (`gemini.google.com/agent`), 단독 음악은 `gemflow music`.
