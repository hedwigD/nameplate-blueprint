import json
import sqlite3
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from xml.etree import ElementTree as ET

from pypdfium2 import PdfDocument, PdfiumError
from PySide6.QtCore import QProcess, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from nameplate import DEFAULT_EFFORT, DraftRequest, physical_size, svg_tree, write_svg

from .codex_connection import CodexConnection
from .corners import estimate_corners
from .illustrator import available as illustrator_available, desktop_ai_destination
from .imaging import Canvas, open_photo, prepare_photo, render_pdf_page, save_reference, svg_preview
from .jobs import DraftJob
from .projects import Project


THEME = """
QWidget { color: #202b3d; font-size: 13px; }
QMainWindow { background: #f1f4f8; }
QLabel#title { font-size: 22px; font-weight: 700; }
QLabel#section { font-weight: 700; }
QLabel#muted { color: #526177; }
QLabel#drawingShare { color: #2558aa; font-weight: 700; }
QWidget#panel { background: #fff; border: 1px solid #dce4ee; border-radius: 8px; }
QPushButton, QLineEdit, QComboBox, QDoubleSpinBox, QListWidget, QPlainTextEdit {
    background: #fff; border: 1px solid #cbd5e2; border-radius: 5px; padding: 6px;
}
QPushButton:hover:enabled { background: #eef5ff; border-color: #6790cf; }
QPushButton#primary { background: #2558aa; color: #fff; border-color: #2558aa; font-weight: 700; }
QPushButton#primary:hover:enabled { background: #17468f; }
QPushButton:disabled, QPushButton#primary:disabled { color: #68768b; background: #e9edf3; border-color: #dce4ee; }
QSlider#blendSlider::groove:horizontal { background: #cbd5e2; height: 6px; border-radius: 3px; }
QSlider#blendSlider::handle:horizontal {
    background: #2558aa; border: 1px solid #fff; border-radius: 8px; width: 15px; margin: -5px 0;
}
QSlider#blendSlider::handle:horizontal:hover { background: #17468f; }
QListWidget::item { padding: 5px; }
QListWidget::item:selected { background: #ddeaff; color: #17468f; }
"""
RUN_LABELS = {"pending": "완료 기록 없음", "ready": "검토 가능", "failed": "실패",
              "needs_review": "검수 미완료", "cancelled": "취소", "timeout": "시간 초과"}
RESULT_STATUSES = {"ready", "needs_review"}
DATA_ERRORS = (OSError, ValueError, sqlite3.Error, ET.ParseError, ArithmeticError)
DEFAULT_DRAWING_SHARE = 50


class MainWindow(QMainWindow):
    def __init__(self, library=None):
        super().__init__()
        default = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        self.library = library or Path(default) / "projects"
        self.project = None
        self.original = None
        self.selected = None
        self.job = None
        self.ai_process = None
        self.setWindowTitle("명판 도면 작업실")
        self.resize(1350, 830)
        self.setMinimumSize(980, 690)
        self.setStyleSheet(THEME)
        self.build_window()
        self.generation_timer = QTimer(self, interval=200)
        self.generation_timer.timeout.connect(self.update_generation_elapsed)
        self.refresh_projects()
        self.update_controls()

    @staticmethod
    def label(text, style="muted"):
        label = QLabel(text)
        label.setObjectName(style)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        return label

    @staticmethod
    def button(text, action, primary=False):
        button = QPushButton(text)
        button.clicked.connect(action)
        if primary:
            button.setObjectName("primary")
        return button

    def build_window(self):
        area = QWidget()
        self.setCentralWidget(area)
        outer = QVBoxLayout(area)
        outer.setContentsMargins(14, 12, 14, 12)
        links = QHBoxLayout()
        self.heading = self.label("명판 도면 작업실", "title")
        links.addWidget(self.heading, 1)
        self.codex_connection = CodexConnection(self)
        links.addWidget(self.codex_connection)
        self.new_button = self.button("새 프로젝트", self.new_project, True)
        self.open_button = self.button("프로젝트 열기", self.open_directory)
        links.addWidget(self.new_button)
        links.addWidget(self.open_button)
        outer.addLayout(links)

        panels = QHBoxLayout()
        panels.setSpacing(8)
        outer.addLayout(panels, 1)
        library = QWidget(objectName="panel")
        library.setFixedWidth(185)
        left = QVBoxLayout(library)
        left.addWidget(self.label("최근 프로젝트", "section"))
        self.recent = QListWidget()
        self.recent.itemActivated.connect(lambda item: self.open_project(Path(item.data(Qt.ItemDataRole.UserRole))))
        left.addWidget(self.recent, 1)
        panels.addWidget(library)

        workspace = QWidget()
        middle = QVBoxLayout(workspace)
        middle.setContentsMargins(0, 0, 0, 0)
        display = QHBoxLayout()
        self.view = QComboBox()
        for label, mode in (("원본 사진", "original"), ("정면 보정", "reference"),
                            ("겹쳐 보기", "overlay"), ("SVG", "svg")):
            self.view.addItem(label, mode)
        self.view.currentIndexChanged.connect(self.render)
        display.addWidget(self.view)
        self.blend_controls = QWidget()
        self.blend_controls.setMaximumWidth(365)
        balance = QHBoxLayout(self.blend_controls)
        balance.setContentsMargins(8, 0, 0, 0)
        self.photo_share = self.label(f"원본 {100 - DEFAULT_DRAWING_SHARE}%", "section")
        self.photo_share.setToolTip("정면 보정된 원본 사진의 비율")
        self.drawing_share = self.label(f"생성본 {DEFAULT_DRAWING_SHARE}%", "drawingShare")
        for label, longest in ((self.photo_share, "원본 100%"), (self.drawing_share, "생성본 100%")):
            label.setWordWrap(False)
            label.setMinimumWidth(label.fontMetrics().horizontalAdvance(longest) + 8)
        self.blend_slider = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=DEFAULT_DRAWING_SHARE)
        self.blend_slider.setObjectName("blendSlider")
        self.blend_slider.setMinimumWidth(76)
        self.blend_slider.setAccessibleName("생성본 비율")
        self.blend_slider.setToolTip("왼쪽은 정면 보정된 원본, 오른쪽은 생성한 도면")
        self.blend_slider.valueChanged.connect(self.change_blend)
        balance.addWidget(self.photo_share)
        balance.addWidget(self.blend_slider, 1)
        balance.addWidget(self.drawing_share)
        self.blend_controls.hide()
        display.addWidget(self.blend_controls, 1)
        display.addStretch()
        self.fit_button = self.button("화면 맞춤", lambda: self.canvas.fit())
        display.addWidget(self.fit_button)
        middle.addLayout(display)
        self.canvas = Canvas()
        self.canvas.corners_changed.connect(self.corners_changed)
        middle.addWidget(self.canvas, 1)
        self.status = self.label("새 프로젝트를 만들거나 최근 작업을 열어 사진을 불러오세요.")
        middle.addWidget(self.status)
        panels.addWidget(workspace, 1)

        control = QWidget(objectName="panel")
        control.setFixedWidth(295)
        side = QVBoxLayout(control)
        side.addWidget(self.label("사진과 도면 생성", "section"))
        crop_buttons = QHBoxLayout()
        self.pick_button = self.button("모서리 직접 보정", self.pick_corners)
        self.auto_crop_button = self.button("모서리 자동 보정", self.auto_pick_corners)
        crop_buttons.addWidget(self.pick_button)
        crop_buttons.addWidget(self.auto_crop_button)
        side.addLayout(crop_buttons)
        self.apply_crop = self.button("확인", self.apply_corners)
        side.addWidget(self.apply_crop)
        form = QFormLayout()
        self.width_mm = QDoubleSpinBox(minimum=0, maximum=100_000, decimals=3, specialValueText="미입력")
        form.addRow("출력 가로 (mm)", self.width_mm)
        side.addLayout(form)
        self.brief = QPlainTextEdit(placeholderText="제작 요청이 있으면 입력하세요.")
        self.brief.setFixedHeight(55)
        side.addWidget(self.brief)
        self.go_button = self.button("도면 생성", self.generate, True)
        self.cancel_button = self.button("생성 취소", self.cancel)
        side.addWidget(self.go_button)
        self.generation_progress = QWidget()
        progress = QHBoxLayout(self.generation_progress)
        progress.setContentsMargins(0, 2, 0, 2)
        self.generation_label = self.label("초안 생성 중", "section")
        self.generation_label.setWordWrap(False)
        progress.addWidget(self.generation_label)
        self.generation_bar = QProgressBar(minimum=0, maximum=0, textVisible=False)
        self.generation_bar.setAccessibleName("도면 생성 중")
        self.generation_bar.setFixedHeight(10)
        progress.addWidget(self.generation_bar, 1)
        self.generation_elapsed = self.label("00:00", "section")
        self.generation_elapsed.setWordWrap(False)
        self.generation_elapsed.setToolTip("도면 생성 시작 후 경과한 시간")
        progress.addWidget(self.generation_elapsed)
        side.addWidget(self.generation_progress)
        side.addWidget(self.cancel_button)
        self.controls = (self.pick_button, self.auto_crop_button, self.width_mm, self.brief)

        side.addWidget(self.label("생성 이력", "section"))
        self.history = QListWidget()
        self.history.currentItemChanged.connect(self.change_run)
        side.addWidget(self.history, 1)
        self.metrics = self.label("")
        side.addWidget(self.metrics)
        self.notes = QPlainTextEdit(readOnly=True, placeholderText="Codex 확인 항목과 실패 원인이 표시됩니다.")
        side.addWidget(self.notes, 1)
        self.export_button = self.button("SVG 저장", self.export)
        side.addWidget(self.export_button)
        self.ai_button = self.button("Illustrator .ai 저장", self.export_ai)
        side.addWidget(self.ai_button)
        self.folder_button = self.button("프로젝트 폴더 열기", self.open_project_folder)
        side.addWidget(self.folder_button)
        panels.addWidget(control)

    def refresh_projects(self):
        self.recent.clear()
        files = list(self.library.glob("*/project.sqlite"))
        for database in sorted(files, key=lambda path: path.stat().st_mtime, reverse=True):
            try:
                project = Project.open(database.parent)
            except DATA_ERRORS:
                continue
            row = QListWidgetItem(project.name)
            row.setData(Qt.ItemDataRole.UserRole, str(project.root))
            self.recent.addItem(row)

    def new_project(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "명판 사진 또는 PDF 선택", "",
            "사진 및 PDF (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.pdf);;PDF (*.pdf)",
        )
        if not filename:
            return
        file = Path(filename)
        try:
            if file.suffix.lower() == ".pdf":
                imported = self.import_pdf(file)
                if imported is None:
                    return
                project, photo = imported
            else:
                name, confirmed = QInputDialog.getText(self, "새 프로젝트", "프로젝트 이름", text=file.stem)
                if not confirmed:
                    return
                photo = open_photo(file)
                project = Project.create(self.library, name, file)
            self.load_project(project, photo)
            self.refresh_projects()
        except PdfiumError as error:
            self.show_error(f"PDF를 열거나 페이지를 불러올 수 없습니다. {error}")
        except DATA_ERRORS as error:
            self.show_error(error)

    def import_pdf(self, file):
        with PdfDocument(file) as document:
            pages = len(document)
            if not pages:
                raise ValueError("PDF에 불러올 페이지가 없습니다.")
            page = 1
            if pages > 1:
                page, confirmed = QInputDialog.getInt(self, "PDF 페이지 선택", f"불러올 페이지 (1–{pages})", 1, 1, pages)
                if not confirmed:
                    return None
            suggested = file.stem if pages == 1 else f"{file.stem} - {page}쪽"
            name, confirmed = QInputDialog.getText(self, "새 프로젝트", "프로젝트 이름", text=suggested)
            if not confirmed:
                return None
            photo = render_pdf_page(document, page - 1)

        with TemporaryDirectory(prefix="nameplate-pdf-") as directory:
            source = Path(directory) / "page.png"
            reference = Path(directory) / "reference.png"
            save_reference(photo, source)
            save_reference(prepare_photo(photo), reference)
            project = Project.create(self.library, name, source, reference=reference)
        return project, photo

    def open_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "명판 프로젝트 폴더")
        if folder:
            self.open_project(Path(folder))

    def open_project(self, folder):
        if self.job is not None or self.ai_process is not None:
            return
        try:
            project = Project.open(folder)
            self.load_project(project, open_photo(project.photo))
        except DATA_ERRORS as error:
            self.show_error(error)

    def load_project(self, project, photo):
        self.project, self.original, self.selected = project, photo, None
        self.canvas.corners.clear()
        self.canvas.set_picking(False)
        self.blend_slider.setValue(DEFAULT_DRAWING_SHARE)
        self.brief.clear()
        self.width_mm.setValue(0)
        self.heading.setText(project.name)
        self.refresh_runs()
        if not self.selected:
            self.set_view("reference" if project.reference.is_file() else "original")
            if project.reference.is_file():
                self.status.setText("저장된 정면 이미지를 사용합니다. 모서리를 다시 지정할 수 있습니다.")
            else:
                self.status.setText("모서리 직접 보정 또는 모서리 자동 보정을 선택한 뒤 확인하세요.")
        else:
            self.status.setText("저장된 생성 이력과 도면을 열었습니다.")
        self.update_controls()

    def set_view(self, mode):
        self.view.blockSignals(True)
        self.view.setCurrentIndex(self.view.findData(mode))
        self.view.blockSignals(False)
        self.render()

    def pick_corners(self):
        self.preview_corners(())

    def auto_pick_corners(self):
        points = estimate_corners(self.original)
        self.preview_corners(points)
        if points:
            self.status.setText("자동으로 찍힌 점을 판재의 바깥 모서리로 끌어 맞춘 뒤 확인을 누르세요.")
        else:
            self.status.setText("판의 모서리를 자동으로 확정하기 어렵습니다. 왼쪽 위부터 네 점을 직접 선택하세요.")

    def preview_corners(self, points):
        self.canvas.corners[:] = points
        self.canvas.set_picking(True)
        self.set_view("original")
        self.corners_changed(len(points))

    def corners_changed(self, count):
        if count == 4:
            self.status.setText("각 점을 끌어 모서리를 조정할 수 있습니다. 맞으면 확인을 누르세요.")
        else:
            self.status.setText(f"정면 방향의 왼쪽 위부터 시계 방향으로 선택하세요. {count}/4")
        self.update_controls()

    def apply_corners(self):
        if len(self.canvas.corners) != 4:
            return
        try:
            prepared = prepare_photo(self.original, self.canvas.corners)
            save_reference(prepared, self.project.reference)
            self.canvas.corners.clear()
            self.canvas.set_picking(False)
            self.history.setCurrentRow(-1)
            self.set_view("reference")
            self.status.setText(f"정면 이미지 {prepared.width()} × {prepared.height()} · "
                                "생성을 누르면 이 이미지가 Codex에 전달됩니다.")
        except DATA_ERRORS as error:
            self.show_error(error)
        self.update_controls()

    def reference_path(self):
        if self.selected:
            return self.project.run_path(self.selected.id) / "reference.png"
        return self.project.reference

    def result_path(self):
        if self.selected and self.selected.status in RESULT_STATUSES:
            path = self.project.run_path(self.selected.id) / "drawing.svg"
            if path.is_file():
                return path
        return None

    def change_blend(self, value):
        self.photo_share.setText(f"원본 {100 - value}%")
        self.drawing_share.setText(f"생성본 {value}%")
        self.render(reset=False)

    def render(self, *_args, reset=True):
        if self.original is None:
            return
        mode = self.view.currentData()
        try:
            reference = self.reference_path()
            has_reference = reference.is_file()
            result = self.result_path() if mode in ("overlay", "svg") and has_reference else None
            self.blend_controls.setVisible(mode == "overlay" and result is not None)
            image = self.original if mode == "original" or not has_reference else open_photo(reference)
            if result is not None:
                image = svg_preview(image, result, mode, self.blend_slider.value() / 100)
            self.canvas.show_image(image, reset)
        except DATA_ERRORS as error:
            self.status.setText(str(error))

    def generate(self):
        if self.job is not None or self.ai_process is not None:
            return
        if not self.codex_connection.can_generate:
            self.status.setText(self.codex_connection.guidance)
            self.codex_connection.button.setFocus()
            return
        try:
            path = self.reference_path()
            image = open_photo(path)
            brief = self.brief.toPlainText().strip() or "전체 명판을 구성하세요."
            mm = str(self.width_mm.value()) if self.width_mm.value() > 0 else None
            run_id = self.project.start_run(path, image.width(), image.height(), mm, None, DEFAULT_EFFORT, brief)
            folder = self.project.run_path(run_id)
            request = DraftRequest(folder / "reference.png", image.width(), image.height(),
                                   folder / "drawing.svg", DEFAULT_EFFORT, brief)
            self.job = DraftJob(request, self)
            self.job.finished.connect(lambda status, message: self.finish_run(run_id, status, message))
            self.job.phase_changed.connect(self.generation_label.setText)
            self.job.phase_changed.connect(self.status.setText)
            self.generation_label.setText("초안 생성 중")
            self.status.setText("초안 생성 중")
            self.generation_elapsed.setText("00:00")
            self.refresh_runs(run_id)
            self.update_controls()
            self.generation_timer.start()
            self.job.start()
        except DATA_ERRORS as error:
            self.show_error(error)

    def update_generation_elapsed(self):
        if self.job is not None:
            minutes, seconds = divmod(int(perf_counter() - self.job.started), 60)
            self.generation_elapsed.setText(f"{minutes:02d}:{seconds:02d}")

    def cancel(self):
        if self.job is not None:
            self.job.interrupt()

    def finish_run(self, run_id, status, message):
        self.generation_timer.stop()
        job, self.job = self.job, None
        job.deleteLater()
        try:
            self.project.end_run(run_id, status, message)
            if status in RESULT_STATUSES:
                self.blend_slider.setValue(DEFAULT_DRAWING_SHARE)
            self.refresh_runs(run_id)
            self.refresh_projects()
        except DATA_ERRORS as error:
            self.show_error(error)
        if status == "ready":
            self.status.setText("도면 생성 완료 · 사진과 도면을 겹쳐 확인하세요.")
        elif status == "needs_review":
            self.status.setText("검수 미완료 · 보존된 도면을 원본과 겹쳐 보고 확인 항목을 확인하세요.")
        else:
            self.status.setText(message)
            if status == "failed":
                self.codex_connection.refresh()
        self.update_controls()

    def refresh_runs(self, focus=None):
        self.history.blockSignals(True)
        self.history.clear()
        runs = self.project.runs()
        if focus is None and runs:
            focus = next((run.id for run in runs if run.status in RESULT_STATUSES), runs[0].id)
        for run in runs:
            label = RUN_LABELS.get(run.status, run.status)
            if self.job is not None and run.id == focus and run.status == "pending":
                label = "생성 중"
            # SQLite CURRENT_TIMESTAMP stores UTC without a timezone suffix.
            created = datetime.fromisoformat(run.created).replace(tzinfo=UTC).astimezone()
            item = QListWidgetItem(f"{created:%m-%d %H:%M} · {label}")
            item.setData(Qt.ItemDataRole.UserRole, run)
            self.history.addItem(item)
            if run.id == focus:
                self.history.setCurrentItem(item)
        self.history.blockSignals(False)
        self.change_run(self.history.currentItem())

    def change_run(self, item, *_):
        self.selected = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.canvas.set_picking(False)
        self.canvas.corners.clear()
        self.notes.clear()
        self.metrics.clear()
        if self.selected:
            run = self.selected
            self.width_mm.setValue(float(run.width_mm or 0))
            self.brief.setPlainText("" if run.brief == "전체 명판을 구성하세요." else run.brief)
            folder = self.project.run_path(run.id)
            try:
                checks = folder / "drawing.checks.json"
                notes = json.loads(checks.read_text(encoding="utf-8")) if checks.is_file() else []
                if run.message:
                    notes.insert(0, run.message)
                self.notes.setPlainText("\n\n".join(notes))
                record = folder / "drawing.usage.json"
                if record.is_file():
                    info = json.loads(record.read_text(encoding="utf-8"))
                    usage = info.get("usage") or {}
                    formatted = " · ".join(self.metric_text(usage, key, label) for key, label in (
                        ("input_tokens", "입력"), ("cached_input_tokens", "캐시"), ("output_tokens", "출력"),
                    ))
                    self.metrics.setText(f"{formatted}\n{info['elapsed_seconds']}초")
            except (ValueError, OSError, KeyError) as error:
                self.notes.setPlainText(str(error))
        self.set_view("overlay" if self.result_path() else "reference")
        self.update_controls()

    @staticmethod
    def metric_text(usage, key, label):
        value = usage.get(key)
        return f"{label} {value:,}" if isinstance(value, int) else f"{label} 미집계"

    def export(self):
        result = self.result_path()
        if result is None:
            return
        file, _ = QFileDialog.getSaveFileName(self, "편집용 SVG 저장", f"{self.project.name}.svg", "SVG (*.svg)")
        if not file:
            return
        try:
            root = svg_tree(result.read_text(encoding="utf-8"))
            width = Decimal(str(self.width_mm.value())) if self.width_mm.value() > 0 else None
            physical_size(root, width)
            write_svg(root, Path(file))
            self.status.setText(f"SVG 저장 완료 · {Path(file).name}")
        except DATA_ERRORS as error:
            self.show_error(error)

    def export_ai(self):
        source = self.result_path()
        if source is None or self.ai_process is not None or self.job is not None:
            return
        try:
            desktop = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
            if not desktop:
                raise ValueError("Windows 바탕화면 위치를 찾을 수 없습니다.")
            destination = desktop_ai_destination(source, Path(desktop), self.project.name)
            destination.parent.mkdir(parents=True, exist_ok=True)
        except DATA_ERRORS as error:
            self.show_error(error)
            return
        args = [str(source), str(destination), "--unique", "--open"]
        if self.width_mm.value() > 0:
            args.extend(["--width-mm", str(self.width_mm.value())])
        process = QProcess(self)
        self.ai_process = process
        process.finished.connect(self.finish_ai_export)
        process.errorOccurred.connect(self.ai_process_error)
        process.setWorkingDirectory(str(Path(__file__).resolve().parent.parent))
        self.status.setText("Illustrator에서 도면을 열고 AI로 저장·재열기 검증 중입니다.")
        self.update_controls()
        process.start(sys.executable, ["-m", "nameplate_app.illustrator", *args])
        process.closeWriteChannel()

    def ai_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self.ai_process is not None:
            message = self.ai_process.errorString()
            self.release_ai_process()
            self.show_error(message)

    def finish_ai_export(self, code, _exit_status):
        process = self.ai_process
        if process is None:
            return
        stdout = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
        stderr = bytes(process.readAllStandardError()).decode("utf-8", errors="replace")
        self.release_ai_process()
        try:
            if code:
                raise ValueError(json.loads(stderr).get("error", "Illustrator 저장에 실패했습니다."))
            result = json.loads(stdout)
            status = result["warning"] or "AI 저장 완료 · Illustrator에서 열었습니다."
            self.status.setText(f"{status} · {result['output']}")
        except (ValueError, KeyError) as error:
            self.show_error(stderr.strip() if code and not stderr.startswith("{") else error)

    def release_ai_process(self):
        process, self.ai_process = self.ai_process, None
        process.deleteLater()
        self.update_controls()

    def open_project_folder(self):
        if self.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.root)))

    def update_controls(self):
        generating = self.job is not None
        busy = generating or self.ai_process is not None
        has_project = self.project is not None
        self.generation_progress.setVisible(generating)
        self.cancel_button.setVisible(generating)
        self.new_button.setEnabled(not busy)
        self.open_button.setEnabled(not busy)
        self.recent.setEnabled(not busy)
        self.history.setEnabled(has_project and not busy)
        for control in self.controls:
            control.setEnabled(has_project and not busy)
        self.view.setEnabled(has_project and not self.canvas.picking)
        self.fit_button.setEnabled(has_project)
        self.apply_crop.setEnabled(has_project and not busy and len(self.canvas.corners) == 4)
        self.go_button.setEnabled(has_project and self.reference_path().is_file() and not busy
                                  and not self.canvas.picking)
        has_result = self.result_path() is not None
        illustrator = illustrator_available()
        self.export_button.setEnabled(has_result and not busy)
        self.ai_button.setEnabled(has_result and not busy and illustrator)
        self.ai_button.setToolTip("설치된 Illustrator에서 저장하고 재열어 확인합니다." if illustrator else
                                  "이 PC에서 Illustrator 자동 저장 연결을 찾을 수 없습니다.")
        self.folder_button.setEnabled(has_project)

    def closeEvent(self, event):
        if self.job is not None or self.ai_process is not None:
            event.ignore()
            self.status.setText("생성 또는 Illustrator 저장이 끝나면 창을 닫을 수 있습니다.")
        elif self.codex_connection.state == "install":
            event.ignore()
            self.status.setText("Codex CLI 설치가 끝나면 창을 닫을 수 있습니다.")
        else:
            self.codex_connection.stop()
            super().closeEvent(event)

    def show_error(self, error):
        self.status.setText(str(error))
        QMessageBox.warning(self, "명판 도면", str(error))
