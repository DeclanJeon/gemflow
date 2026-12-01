# Gemini 웹 정찰 기록 (2026-12-02, ko-KR UI, main = Ultra)

- 로그인: gflow `profile_main`을 복사하면 그대로 로그인 유지 (`--password-store=basic`이라 쿠키 이식 가능).
- 입력창: `div.ql-editor[contenteditable=true]` (aria "Gemini 프롬프트 입력"). Enter로 제출.
- 도구: 버튼 "업로드 및 도구" → menuitemcheckbox "이미지 만들기" / "동영상 만들기" / "음악 만들기" / Canvas.
  업로드는 같은 메뉴의 menuitem "파일 업로드" (file chooser).
- 음악 결과: 마지막 `model-response` 안에 `<video>`(커버 이미지 포함 트랙)와 버튼 "트랙 다운로드".
  누르면 메뉴: "동영상 (커버 이미지가 포함된 오디오)" / "오디오만 (MP3 트랙)" → MP3 44.1kHz 192kbps.
  응답 텍스트에 곡 설명과 길이("0:00 / 2:01")가 들어 있음. 30초 요청에도 1:00 길이로 생성됨.
- 이미지 결과: `img.image` + 버튼 "원본 크기 이미지 다운로드" → PNG 1024x1024.
- 영상 결과: 아직 라이브 확인 전. 버튼 aria에 "다운로드"가 포함된다고 가정 (`selectors.toml [download].video`).
- 플랜 표시: 사이드바 하단 링크 aria "Google 계정: <표시 이름>(<이메일>)", 텍스트 "<표시 이름>
<플랜>".
- 라이브 음악 1회: 73초, Success (구독 한도 사용, 과금 없음).
- 한도 소진 문구는 아직 실제로 보지 못함 → `selectors.toml [states]`의 추정 문구. 실제 문구를 보면 추가할 것.
