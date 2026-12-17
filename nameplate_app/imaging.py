from functools import lru_cache
from math import hypot, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem, QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView

from nameplate import check_vectors, svg_tree

from .svg_render import svg_image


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


def plate_edge_lengths(points):
    if len(points) != 4:
        raise ValueError("정면 기준 왼쪽 위부터 네 모서리를 지정하세요.")
    edges = [points[(i + 1) % 4] - p for i, p in enumerate(points)]
    for a, b in zip(edges, edges[1:] + edges[:1]):
        if a.x() * b.y() - a.y() * b.x() <= 0:
            raise ValueError("모서리는 왼쪽 위부터 시계 방향으로 지정하세요.")
    lengths = [hypot(edge.x(), edge.y()) for edge in edges]
    if min(lengths) < 20:
        raise ValueError("판 영역이 너무 작습니다.")
    return lengths


def prepare_photo(image, points=(), max_side=2200):
    if not points:
        if max(image.width(), image.height()) <= max_side:
            return image
        return image.scaled(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)

    lengths = plate_edge_lengths(points)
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


def svg_preview(reference, svg, mode, drawing_share):
    if mode == "overlay" and drawing_share <= 0:
        return reference
    markup = svg.read_text(encoding="utf-8-sig")
    drawing = drawing_preview(markup, reference.width(), reference.height())
    if mode != "overlay" or drawing_share >= 1:
        return drawing

    result = reference.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    with QPainter(result) as painter:
        painter.setOpacity(drawing_share)
        painter.drawImage(0, 0, drawing)
    return result


@lru_cache(maxsize=6)
def drawing_preview(markup, width, height):
    check_vectors(svg_tree(markup))
    return svg_image(markup, width=width, height=height, background="#d4d5d3")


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
        self.corner_drag = None
        self.auto_fit = True
        self.viewport().setMouseTracking(True)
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
        self.corner_drag = None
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
            position = event.position().toPoint()
            point = self.mapToScene(position)
            corner = self.corner_at(position)
            if corner is not None:
                self.corner_drag = corner, point - self.corners[corner]
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            elif len(self.corners) < 4 and self.sceneRect().contains(point):
                self.corners.append(point)
                self.draw_corners()
                self.corners_changed.emit(len(self.corners))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.picking:
            position = event.position().toPoint()
            if self.corner_drag is None:
                self.update_corner_cursor(position)
            else:
                self.move_corner(position)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.corner_drag is not None and event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint()
            self.move_corner(position)
            self.corner_drag = None
            self.update_corner_cursor(position)
            self.corners_changed.emit(len(self.corners))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def corner_at(self, position):
        distances = (((self.mapFromScene(point) - position).manhattanLength(), index)
                     for index, point in enumerate(self.corners))
        distance, index = min(distances, default=(14, None))
        return index if distance < 14 else None

    def update_corner_cursor(self, position):
        cursor = Qt.CursorShape.OpenHandCursor if self.corner_at(position) is not None else Qt.CursorShape.CrossCursor
        self.viewport().setCursor(cursor)

    def move_corner(self, position):
        index, offset = self.corner_drag
        point = self.mapToScene(position) - offset
        bounds = self.sceneRect()
        points = self.corners.copy()
        points[index] = QPointF(max(bounds.left(), min(bounds.right(), point.x())),
                                max(bounds.top(), min(bounds.bottom(), point.y())))
        if len(points) == 4:
            try:
                plate_edge_lengths(points)
            except ValueError:
                return
        self.corners[:] = points
        self.draw_corners()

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
            marker = QGraphicsEllipseItem(-4, -4, 8, 8)
            marker.setBrush(color)
            marker.setPen(QPen(Qt.PenStyle.NoPen))
            marker.setPos(point)
            marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            label = QGraphicsSimpleTextItem(str(number), marker)
            label.setBrush(color)
            label.setPos(7, -label.boundingRect().height() / 2)
            self.scene().addItem(marker)
            self.marks.append(marker)
