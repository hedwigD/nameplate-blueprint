from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from xml.etree import ElementTree as ET

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from .draft_pipeline import DraftPipeline, PHASE_LABELS


class DraftJob(QObject):
    finished = Signal(str, str)
    phase_changed = Signal(str)

    def __init__(self, request, parent=None):
        super().__init__(parent)
        self.request = request
        self.process = QProcess(self)
        self.process.started.connect(self.send_prompt)
        self.process.finished.connect(self.complete)
        self.process.errorOccurred.connect(self.process_error)
        self.cancelled = False
        self.reported = False
        self.folder = None
        self.pipeline = None
        self.prompt = b""
        self.started = perf_counter()

    def start(self):
        self.folder = TemporaryDirectory(prefix="nameplate-")
        self.pipeline = DraftPipeline(self.request, Path(self.folder.name), started=self.started)
        self.start_phase()

    def start_phase(self):
        if self.reported:
            return
        try:
            invocation, folder = self.pipeline.prepare()
        except (OSError, ValueError) as error:
            self.fail_phase(error)
            return
        self.phase_changed.emit(PHASE_LABELS[self.pipeline.phase])
        self.process.setWorkingDirectory(str(folder))
        self.prompt = invocation.prompt
        self.process.start(invocation.args[0], invocation.args[1:])

    def send_prompt(self):
        self.process.write(self.prompt)
        self.process.closeWriteChannel()

    def interrupt(self):
        if self.reported:
            return
        self.cancelled = True
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.finish("cancelled", "생성을 취소했습니다.")
        else:
            self.process.kill()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.fail_phase(self.process.errorString())

    def fail_phase(self, error):
        try:
            if self.pipeline.keep_draft(error):
                self.finish(self.pipeline.result_status, "")
                return
        except (OSError, ValueError, ET.ParseError, ArithmeticError) as save_error:
            error = save_error
        self.finish("failed", str(error))

    def complete(self, code, _):
        if self.reported:
            return
        stdout = bytes(self.process.readAllStandardOutput())
        stderr = bytes(self.process.readAllStandardError())
        try:
            if self.cancelled:
                self.pipeline.stdout.extend(stdout + b"\n")
                self.finish("cancelled", "생성을 취소했습니다.")
                return
            self.pipeline.receive(code, stdout, stderr)
        except (OSError, ValueError, ET.ParseError, ArithmeticError) as error:
            self.finish("failed", str(error))
        else:
            if self.pipeline.phase is not None:
                QTimer.singleShot(0, self.start_phase)
                return
            self.finish(self.pipeline.result_status, "")

    def finish(self, status, message):
        if not self.reported:
            self.reported = True
            try:
                if self.pipeline is not None:
                    self.pipeline.record_usage(self.started, "svg_saved" if status == "ready" else status)
            except OSError:
                message = f"{message} 사용량 기록을 저장하지 못했습니다.".strip()
            finally:
                try:
                    if self.folder is not None:
                        self.folder.cleanup()
                finally:
                    self.finished.emit(status, message)
