from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from nameplate import ROOT, find_codex


class CodexConnection(QWidget):
    # Status, available action and guidance shown when generation is requested.
    STATES = {
        "check": ("연결 확인 중", "Codex 로그인", "Codex 연결을 확인 중입니다."),
        "ready": ("로그인됨", "Codex 연결 확인", "Codex 로그인 상태를 다시 확인합니다."),
        "signed_out": ("로그인 필요", "Codex 로그인", "앱 상단에서 Codex 로그인을 누르세요."),
        "login": ("브라우저 인증 대기", "로그인 취소", "브라우저에서 ChatGPT 로그인을 완료하세요."),
        "missing": ("CLI 미설치", "Codex 설치", "앱 상단에서 Codex 설치를 누르세요."),
        "install": ("CLI 설치 중", "Codex 설치", "Codex CLI를 설치 중입니다."),
        "install_failed": ("CLI 설치 실패", "Codex 설치", "인터넷 연결을 확인한 뒤 Codex 설치를 다시 누르세요."),
        "error": ("연결 확인 실패", "Codex 연결 확인", "앱 상단에서 Codex 연결 확인을 다시 누르세요."),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 4, 0)
        self.label = QLabel(objectName="muted")
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.button = QPushButton()
        self.button.clicked.connect(self.activate)
        layout.addWidget(self.label)
        layout.addWidget(self.button)

        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(ROOT))
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed_to_start)
        self.timeout = QTimer(self, interval=10_000, singleShot=True)
        self.timeout.timeout.connect(self.process.kill)
        self.set_state("check")
        QTimer.singleShot(0, self, self.refresh)

    @property
    def can_generate(self):
        return self.state == "ready"

    def set_state(self, state):
        self.state = state
        status, action, self.guidance = self.STATES[state]
        self.label.setText(status)
        self.label.setAccessibleName(f"Codex {status}")
        self.button.setText(action)
        self.button.setToolTip(self.guidance)
        self.button.setEnabled(state not in {"check", "install"})

    def activate(self):
        if self.state == "login":
            self.process.kill()
        elif self.state in {"missing", "install_failed"}:
            if find_codex():
                self.refresh()
                return
            self.start("install", "powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                                    str(ROOT / "install.ps1"), "-CodexOnly"])
        elif self.state == "signed_out" and (cli := find_codex()):
            self.start("login", cli, ["login"])
        else:
            self.refresh()

    def refresh(self):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            return
        cli = find_codex()
        if cli:
            self.start("check", cli, ["login", "status"])
        else:
            self.set_state("missing")

    def start(self, state, program, arguments):
        self.set_state(state)
        if state == "check":
            self.timeout.start()
        self.process.start(program, arguments)
        self.process.closeWriteChannel()

    def finished(self, code, exit_status):
        self.timeout.stop()
        stdout = bytes(self.process.readAllStandardOutput())
        stderr = bytes(self.process.readAllStandardError())
        success = exit_status == QProcess.ExitStatus.NormalExit and code == 0
        if self.state == "login" or (self.state == "install" and success):
            self.refresh()
        elif self.state == "install":
            self.set_state("install_failed")
        elif success:
            self.set_state("ready")
        elif exit_status == QProcess.ExitStatus.NormalExit and b"not logged in" in (stdout + stderr).lower():
            self.set_state("signed_out")
        else:
            self.set_state("error")

    def failed_to_start(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.timeout.stop()
            self.set_state("install_failed" if self.state == "install" else "error")

    def stop(self):
        self.timeout.stop()
        self.process.blockSignals(True)
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)
