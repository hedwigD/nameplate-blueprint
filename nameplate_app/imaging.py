from math import hypot, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsItem, QGraphicsScene, QGraphicsView


def open_photo(path):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError(f"사진을 열 수 없습니다. {reader.errorString()}")
    return image


def render_pdf_page(document, index):
    page = document[index]
    try:
        size = page.get_size()
        if not all(isfinite(side) and side > 0 for side in size):
            raise ValueError("PDF 페이지 크기를 확인할 수 없습니다.")
        bitmap = page.render(scale=2400 / max(size), rev_byteorder=True)
        try:
            image = QImage(bitmap.buffer, bitmap.width, bitmap.height, bitmap.stride, QImage.Format.Format_RGB888)
            if image.isNull():
                raise ValueError("PDF 페이지를 이미지로 열 수 없습니다.")
            return image.copy()
        finally:
            bitmap.close()
    finally:
        page.close()


def prepare_photo(image, points=(), max_side=1400):
    if not points:
        if max(image.width(), image.height()) <= max_side:
            return image
        return image.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)

    if len(points) != 4:
        raise ValueError("정면 기준 왼쪽 위부터 네 모서리를 지정하세요.")
    edges = [points[(i + 1) % 4] - p for i, p in enumerate(points)]
    for a, b in zip(edges, edges[1:] + edges[:1]):
        if a.x() * b.y() - a.y() * b.x() <= 0:
            raise ValueError("모서리는 왼쪽 위부터 시계 방향으로 지정하세요.")
    lengths = [hypot(edge.x(), edge.y()) for edge in edges]
    if min(lengths) < 20:
        raise ValueError("판 영역이 너무 작습니다.")
    wide = (lengths[0] + lengths[2]) / 2
    tall = (lengths[1] + lengths[3]) / 2
    factor = min(1.0, max_side / max(wide, tall))
    width, height = round(wide * factor), round(tall * factor)
    if min(width, height) < 1:
        raise ValueError("판의 비율을 계산할 수 없습니다.")
    target = QPolygonF([QPointF(0, 0), QPointF(width, 0), QPointF(width, height), QPointF(0, height)])
    transform = QTransform()
    if not QTransform.quadToQuad(QPolygonF(list(points)), target, transform):
        raise ValueError("선택한 영역을 정면으로 펼칠 수 없습니다.")
    result = QImage(width, height, QImage.Format.Format_RGB32)
    result.fill(QColor("white"))
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setTransform(transform)
        painter.drawImage(0, 0, image)
    return result


def save_reference(image, path):
    with TemporaryDirectory(dir=path.parent) as directory:
        staging = Path(directory) / "reference.png"
        if not image.save(str(staging)):
            raise OSError("정면 이미지를 저장하지 못했습니다.")
        staging.replace(path)


def svg_preview(reference, svg, mode, opacity):
    renderer = QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise ValueError("SVG 미리보기를 열 수 없습니다.")
    result = QImage(reference.size(), QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(QColor("#d4d5d3"))
    with QPainter(result) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if mode == "overlay":
            painter.drawImage(0, 0, reference)
            painter.setOpacity(opacity)
        renderer.render(painter, QRectF(result.rect()))
    return result


class Canvas(QGraphicsView):
    corners_changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#27303e"))
        self.setFrameShape(self.Shape.NoFrame)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(self.ViewportAnchor.AnchorUnderMouse)
        self.preview = None
        self.corners = []
        self.marks = []
        self.picking = False
        self.auto_fit = True
        self.set_picking(False)

    def show_image(self, image, reset=True):
        self.marks.clear()
        self.scene().clear()
        self.preview = self.scene().addPixmap(QPixmap.fromImage(image))
        self.scene().setSceneRect(self.preview.boundingRect())
        if self.picking:
            self.draw_corners()
        if reset:
            self.fit()

    def set_picking(self, active):
        self.picking = active
        self.setDragMode(self.DragMode.NoDrag if active else self.DragMode.ScrollHandDrag)
        if active:
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().unsetCursor()

    def fit(self):
        if self.preview is not None:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            self.auto_fit = True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.auto_fit:
            self.fit()

    def wheelEvent(self, event):
        if self.preview is not None and event.angleDelta().y():
            scale = 1.18 if event.angleDelta().y() > 0 else 1 / 1.18
            size = max(self.sceneRect().width(), self.sceneRect().height()) * self.transform().m11() * scale
            if 100 < size < 50_000:
                self.scale(scale, scale)
                self.auto_fit = False
            event.accept()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        if self.picking and event.button() == Qt.MouseButton.LeftButton:
            point = self.mapToScene(event.position().toPoint())
            if len(self.corners) < 4 and self.sceneRect().contains(point):
                self.corners.append(point)
                self.draw_corners()
                self.corners_changed.emit(len(self.corners))
            return
        super().mousePressEvent(event)

    def draw_corners(self):
        for mark in self.marks:
            self.scene().removeItem(mark)
        self.marks.clear()
        color = QColor("#5af5cf")
        pen = QPen(color, 2)
        pen.setCosmetic(True)
        if len(self.corners) > 1:
            self.marks.append(self.scene().addPolygon(QPolygonF(self.corners), pen))
        for number, point in enumerate(self.corners, start=1):
            marker = self.scene().addSimpleText(f"● {number}")
            marker.setBrush(color)
            marker.setPos(point)
            marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            self.marks.append(marker)
