# 명판 도면 작업실

명판 사진에서 편집 가능한 SVG 도면을 만드는 Windows 데스크톱 앱입니다. 사진의 정면을 보정한 뒤 Codex CLI가 판 외곽, 타공, 인쇄선, 표, 글자, 로고를 벡터로 다시 그립니다. 앱에서 사진과 도면을 겹쳐 확인하고, SVG를 Illustrator에서 수정해 `.ai`로 저장할 수 있습니다.

![합성 명판으로 실행한 사진과 도면 겹쳐 보기](docs/images/overlay.png)

## 새 Windows PC에서 시작하기

1. GitHub에 이 저장소를 열 수 있는 계정으로 로그인하고 **Code → Download ZIP**을 눌러 압축을 풉니다. Git이 설치되어 있으면 복제해도 됩니다.
2. 압축을 푼 폴더에서 PowerShell을 열고 아래 두 줄을 순서대로 실행합니다.

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
   .\start.cmd --demo
   ```

3. 합성 명판 화면을 확인한 다음 `start.cmd`로 작업 앱을 엽니다. 도면을 생성하기 전에 `codex login status`로 로그인 상태를 확인합니다. 필요한 경우 `codex login`을 실행하고 브라우저에서 인증합니다.

- [설치 안내서](docs/INSTALL.md)에서 설치되는 항목, 빈 PC 설치 순서, 로그인을 포함한 문제 해결을 확인할 수 있습니다.
- [화면으로 보는 사용 설명서](docs/USER_GUIDE.md)에서 사진 불러오기부터 Illustrator 저장까지 확인할 수 있습니다.

다른 PC의 Codex에 저장소 링크를 줄 때는 이렇게 요청하세요.

> 이 저장소를 현재 Windows PC에 설치해 줘. AGENTS.md와 docs/INSTALL.md를 따라 설치하고, start.cmd --demo로 합성 예제를 열어 겹쳐 보기와 SVG 저장을 확인해 줘. GitHub나 Codex 인증이 필요하면 알려 줘.

## 제작 기준

- 보정 사진의 비율을 도면의 기준으로 사용합니다. 실제 가로(mm)를 입력하면 같은 축척으로 세로가 정해집니다. 사진에 원근 왜곡이 있거나 실측값이 없으면 실제 크기와 비율은 별도로 확인하세요.
- 생성 결과는 `viewBox`와 SVG 요소를 검사합니다. 배치, 글자 크기·서체, 로고, 가공 치수는 **겹쳐 보기**와 실측값으로 검토합니다. 판독이 어려운 부분은 생성 이력의 확인 항목에서 볼 수 있습니다.
- 작업 파일은 Windows 사용자 폴더에 저장됩니다. **도면 생성**을 누르면 정면 보정 이미지와 제작 요청 문구가 Codex에 전달됩니다. 저장소에는 합성 예제와 사용 화면이 들어 있습니다.

## 개발 구성

| 구성 | 용도 |
| --- | --- |
| Python 3.13, PySide6 | Windows 작업 화면, 정면 보정, SVG 미리보기 |
| SQLite | 프로젝트와 생성 이력 보관 |
| Codex CLI, JSON Schema | 정면 이미지에서 SVG와 확인 항목 생성 |
| pywin32, Illustrator COM | Adobe Illustrator가 설치된 PC에서 `.ai` 내보내기 |
| [공용 도면 작성 프롬프트](prompts/nameplate-v1.md) | 비율, 글자, 로고, 손상 복원과 검수의 기준 |

앱은 `nameplate_app` 디렉터리에 있고, SVG 검사와 CLI 생성 명령은 `nameplate.py`에 있습니다. `start.cmd`는 프로젝트별 가상 환경에서 앱을 실행합니다.
