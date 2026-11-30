from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from xml.etree import ElementTree as ET

from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from PySide6.QtSvg import QSvgRenderer

from nameplate import prepare_draft, record_usage, save_draft


class DraftJob(QObject):
    finished = Signal(str, str)

    def __init__(self, request, parent=None):
        super().__init__(parent)
        self.request = request
        self.process = QProcess(self)
        self.process.finished.connect(self.complete)
        self.process.errorOccurred.connect(self.process_error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.interrupt("timeout"))
        self.stop_reason = None
        self.reported = False
        self.folder = None
        self.started = perf_counter()

    def start(self):
        self.folder = TemporaryDirectory(prefix="nameplate-")
        try:
            command = prepare_draft(self.request, Path(self.folder.name))
        except (OSError, ValueError) as error:
            self.finish("failed", str(error))
            return
        self.process.setWorkingDirectory(self.folder.name)
        self.timer.start(240_000)
        self.process.start(command[0], command[1:])
        self.process.closeWriteChannel()

    def interrupt(self, reason="cancelled"):
        if not self.reported and self.process.state() != QProcess.ProcessState.NotRunning:
            self.stop_reason = reason
            self.process.kill()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.finish("failed", self.process.errorString())

    def complete(self, code, _):
        if self.reported:
            return
        stdout = bytes(self.process.readAllStandardOutput())
        stderr = bytes(self.process.readAllStandardError())
        try:
            if self.stop_reason:
                message = "생성을 취소했습니다." if self.stop_reason == "cancelled" else "240초 안에 도면을 받지 못했습니다."
                record_usage(self.request.output, stdout, self.request.model, self.request.effort,
                             self.started, self.stop_reason)
                self.finish(self.stop_reason, message)
                return
            save_draft(self.request, Path(self.folder.name), code, stdout, stderr, self.started)
            if not QSvgRenderer(str(self.request.output)).isValid():
                raise ValueError("저장된 도면을 SVG 미리보기에서 열 수 없습니다.")
        except (OSError, ValueError, ET.ParseError, ArithmeticError) as error:
            self.finish("failed", str(error))
        else:
            self.finish("ready", "")

    def finish(self, status, message):
        if not self.reported:
            self.reported = True
            self.timer.stop()
            if self.folder is not None:
                self.folder.cleanup()
            self.finished.emit(status, message)
