# Windows 설치 안내서

## 1. 준비

- 64비트 Windows와 인터넷 연결이 필요합니다. 처음 설치할 때 Python 패키지를 내려받습니다.
- 이 저장소의 GitHub 접근 권한이 필요합니다. 회사 PC에서 다운로드 또는 설치 권한이 제한되어 있으면 해당 PC의 설치 절차를 따릅니다.
- 사진으로 새 도면을 생성하려면 Codex CLI와 Codex 사용 권한이 있는 계정이 필요합니다. 합성 데모는 로그인 없이 실행할 수 있습니다. [Codex CLI 공식 안내](https://learn.chatgpt.com/docs/codex/cli/)
- Illustrator 편집과 `.ai` 저장에 Adobe Illustrator 데스크톱 앱이 필요합니다. 사진 불러오기, 겹쳐 보기, SVG 저장은 Illustrator 없이 사용할 수 있습니다.

## 2. 파일 받기

1. 저장소 링크를 열고 **Code → Download ZIP**을 누릅니다. GitHub 로그인 후에도 페이지가 열리지 않으면 저장소 초대 여부와 사용 중인 계정을 확인합니다.
2. ZIP을 풀고 안쪽의 `README.md`, `install.ps1`, `start.cmd`가 함께 있는 폴더를 엽니다. 쓰기 가능한 사용자 폴더에 압축을 풉니다.
3. 파일 탐색기 주소창에 `powershell`을 입력해 해당 폴더에서 PowerShell을 엽니다. Git이 이미 설치되어 있고 저장소 접근을 설정했다면 ZIP 대신 `git clone <저장소 URL>`을 사용할 수 있습니다.

## 3. 설치와 로그인

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

설치 스크립트는 64비트 Python 3.13을 찾고, 필요하면 WinGet으로 설치합니다. 프로젝트 폴더에 `.venv`를 만들고 PySide6와 pywin32를 설치합니다. `codex.exe`가 없으면 OpenAI의 Windows용 공식 설치 스크립트를 실행합니다. 명령의 실행 정책 옵션은 해당 PowerShell 프로세스에 적용됩니다. [Microsoft WinGet](https://learn.microsoft.com/en-us/windows/package-manager/winget/), [OpenAI Windows 설치](https://learn.chatgpt.com/docs/enterprise/windows-deployment)

설치에 성공하면 아래 명령으로 합성 명판을 엽니다.

```powershell
.\start.cmd --demo
```

데모에 **예제 명판**과 **겹쳐 보기**가 표시되면 앱이 구동된 것입니다. 보기 목록에서 **SVG**를 선택하고 **SVG 저장**으로 내보낼 수 있습니다. 데모의 프로젝트 데이터는 앱을 닫을 때 정리되므로 보관할 SVG는 본인이 지정한 폴더에 저장하세요.

실제 도면 생성에 필요한 인증은 새 PowerShell에서 진행합니다.

```powershell
codex login status
codex login
```

이미 로그인했다는 메시지가 나오면 두 번째 명령을 생략합니다. 로그인이 필요하면 브라우저에서 사용할 계정을 선택합니다. 이후 파일 탐색기에서 `start.cmd`를 더블 클릭하거나 PowerShell에서 `.\start.cmd`를 실행합니다.

## 4. 설치가 막힐 때

| 증상 | 확인할 항목 |
| --- | --- |
| WinGet 사용 불가 또는 Python 인식 실패 | [Python Windows 다운로드](https://www.python.org/downloads/windows/)에서 Python 3.13의 64비트 설치 프로그램을 실행하고 새 PowerShell에서 설치 스크립트를 다시 실행합니다. |
| Codex 설치 전 앱만 확인하고 싶음 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -AppOnly`로 Python 환경을 설치합니다. 그 뒤 `.\start.cmd --demo`를 실행합니다. |
| 설치 직후 `codex`를 찾지 못함 | 새 PowerShell을 엽니다. `Get-Command codex.exe`로 확인합니다. 설치가 감지되지 않으면 [OpenAI Windows 설치](https://learn.chatgpt.com/docs/enterprise/windows-deployment)의 Standalone CLI 안내를 따릅니다. |
| 앱에서 생성에 실패함 | 생성 이력에서 메시지를 읽고 `codex login status`, 네트워크, 계정 사용량, 입력한 모델 이름을 확인합니다. |
| `Illustrator .ai 저장`이 비활성화됨 | Illustrator 데스크톱 앱을 설치하고 로그인한 뒤 앱을 다시 실행합니다. 계속 비활성화되면 SVG를 저장하고 Illustrator에서 열어 `.ai`로 저장합니다. [Adobe 지원 파일 형식](https://helpx.adobe.com/illustrator/desktop/get-started/learn-the-basics/supported-file-formats-in-illustrator.html) |

설치 후 작업 절차는 [사용 설명서](USER_GUIDE.md)에서 확인할 수 있습니다.
