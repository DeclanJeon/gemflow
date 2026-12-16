# flow.google.com 라이브 정찰 (2026-12-16, 읽기 전용 · 크레딧 0)

계정: 기본 gflow 프로필(로그인 상태 정상).

## 1. 홈페이지(`https://flow.google.com/`) 신규 UI

- 새 홈페이지: "빠른 흐름(Quick Flows)" 그리드 + 워크스루 온보딩 + "Layers and SVGs in Flow Tools" 배너.
- *모두 보기* 기준 확인된 Quick Flows 14종:
  Create Image, Create Video, 이미지 수정, Animate Image, Create Character, 스타일 지정,
  Edit Video, Swap Subject, Remove Background, Extend Video, Create Poster, Try Outfit,
  Relight, Remove Object.
- `https://flow.google.com/tools` 는 404 (도구 목록은 홈의 `Explore Tools` / `/about#tools` 에서 노출).

## 2. Flow Tools(애플릿) 카탈로그 — `/about#tools` 확인분

| 도구 | 설명 | 공유 링크의 tool id |
|---|---|---|
| 텍스트 오버레이 | 동영상에 애니메이션 텍스트 추가 | `075ead65-520a-4f5e-88bd-f150caa24dc4` |
| Video Resizer | 동영상 가로세로 비율 조절 | `b78766c3-4cd7-4c1e-b597-769d4cfcf37a` |
| Image Editor | 레이어 기반 편집(객체 변환·텍스트·크기 조절) | `1b12bbd4-51d7-4c76-8b62-24ac2473e07e` |
| Storyboard Studio | 스크립트·출연진·스토리보드 시각화 | `79c9d2e6-4ad6-4636-ad05-22022f8a5a74` |
| Shader Effects | 이미지/영상 커스텀 시각 필터 | `63ca3af5-0058-4c7f-b104-dfc417db2e22` |
| Mockup | 다양한 환경에 이미지 합성 | `611fa902-797c-457d-92de-71a3dc714894` |
| Ribbit | 비트에 맞춰 재생되는 라이브 동영상 | `46270263-54a1-46fb-a68c-dae111f650fb` |
| Converge | 스케치 렌더링 | `f260ed2b-2a14-4ece-a8d3-88b8cf6e660f` |
| 캐릭터 엑스레이 | 캐릭터·배경 스토리 개발 | `32f2b8f8-a1a9-43ed-899f-c0fbff2e9599` |
| pixelBento | 로파이·글리치 등 후처리 효과 | `44b73cc0-ad82-49a6-b118-86c31ec49a71` |
| Grid Architect | 이미지 그리드 생성·개별 추출 | `52da09f1-1da1-4a40-96c6-41d36b3b2392` |
| Scout360 | 이미지에서 360도 환경 캡처 | `2102cb9f-a06e-4590-8a53-aa34bdcb0dff` |
| Image Extract (기존 gemflow 구현) | 레이어 분리 | `619edd60-ed09-4302-a567-2acbd7a59006` |

## 3. `flow-sdk` 모듈 표면 (Image Extract 애플릿 프레임에서 조회)

```
Flow.media:    select, selectMultiple, getBase64, getUrl, getLayeredSvg,
               getOpenedMedia, onOpen, onDrop, registerDropTarget
Flow.collections: create, getOrCreate
Flow.save, Flow.upload, Flow.download
Flow.generate: image, imageLayers, svgLayers, video, videoExperimental, text
Flow.camera:   capture, stream
Flow.microphone: record
Flow.storage:  getItem, setItem, removeItem, clear, keys
```

- `gflow-cli 0.119.0`은 `image svg`/`image layers`/`video edit`/`video extend`/`video upscale`/`character`/
  `voice tts`/`spect`/`instructions`/`credits` 등을 이미 CLI로 제공 → gemflow에 래핑 완료.
- 위 12개 Flow Tools 애플릿은 `gflow-cli`에 아직 없음 → Flow 웹 전용(브라우저 `flow-sdk` 직접 호출 필요).
  기존 `gemflow extract.py`의 `AppletSession`(gflow 프로필 리스 + `flow-sdk` import) 패턴을 일반화하면
  `applet_id` + `Flow.generate.*` 호출로 확장 가능.
