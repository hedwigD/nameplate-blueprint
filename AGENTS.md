# 명판 도면 작업실

## Windows 설치 요청

1. [설치 안내서](docs/INSTALL.md)를 읽고 이 저장소 루트에서 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1`을 실행한다. Codex CLI가 없는 PC에서는 공식 설치를 사용한다.
2. `.\start.cmd --demo`로 합성 명판을 열고 미리보기와 SVG 저장을 확인한다. 합성 예제 확인에 Codex 로그인이나 Illustrator가 필요하지 않다.
3. GitHub 저장소 접근이나 Codex 로그인에 사용자 인증이 필요한 경우 해당 단계를 알려 준다. 실제 회사 사진을 설치 확인에 사용하지 않는다.
4. 확인한 결과와 남은 계정 또는 Adobe 설치 단계를 전달한다.

## 도면 작성 및 배포

- 새 도면에는 [공용 프롬프트](prompts/nameplate-v1.md)를 적용한다. 원본 비율과 글자·로고의 위치, 크기, 윤곽을 보존하고, 판독이 어려운 제작 정보는 확인 항목으로 남긴다.
- `python nameplate.py validate <파일>`로 벡터 요소와 참조를 검사한다. 기계 출력 전에 사진 렌더링과 치수를 대조한다.
- 사진, 실제 도면, 고객명, 제작 정보, 계정 정보 및 생성 로그를 저장소에 추가하지 않는다. 문서의 화면과 예제에는 합성 자료를 사용한다.
