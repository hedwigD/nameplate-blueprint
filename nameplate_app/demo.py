import json
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPolygonF, QTransform
from PySide6.QtSvg import QSvgRenderer

from nameplate import svg_tree, write_svg

from .imaging import save_reference
from .projects import Project


WIDTH, HEIGHT = 800, 480
DRAWING = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 480"
                  width="800" height="480">
  <title>Sample panel</title>
  <g id="panel">
    <rect width="800" height="480" rx="24" fill="#e4e9eb"/>
    <rect x="42" y="38" width="716" height="404" rx="18" fill="#172e41"/>
  </g>
  <g id="mounting-holes" fill="#45545b" stroke="#f6f9f8" stroke-width="3">
    <circle cx="25" cy="25" r="9"/><circle cx="775" cy="25" r="9"/>
    <circle cx="25" cy="455" r="9"/><circle cx="775" cy="455" r="9"/>
  </g>
  <g id="emblem" fill="none" stroke="#7be4c9" stroke-width="5" stroke-linejoin="round">
    <path d="M85 101 L114 73 L143 101 L114 129 Z"/>
    <path d="M88 101 H104 L114 90 L126 111 L137 101"/>
  </g>
  <g id="heading" fill="#fbfcfc" font-family="sans-serif">
    <text x="163" y="104" font-size="32" font-weight="bold">SAMPLE PANEL</text>
    <text x="164" y="132" font-size="16" fill="#a9c6d5" letter-spacing="2">VECTOR WORKSTATION DEMO</text>
  </g>
  <g id="specification-table" stroke="#9ab3bf" stroke-width="2" fill="none">
    <rect x="83" y="172" width="634" height="178" rx="4"/>
    <path d="M83 230 H717 M83 290 H717 M307 172 V350"/>
  </g>
  <g id="specification-labels" fill="#fbfcfc" font-family="sans-serif" font-size="21">
    <text x="108" y="210">PROFILE</text><text x="333" y="210">STANDARD</text>
    <text x="108" y="269">FINISH</text><text x="333" y="269">MATTE</text>
    <text x="108" y="329">REVISION</text><text x="333" y="329">A</text>
    <text x="83" y="401" font-size="15" letter-spacing="1.5" fill="#a9c6d5">SYNTHETIC TRAINING SAMPLE</text>
  </g>
</svg>
"""


def demo_images():
    front = QImage(WIDTH, HEIGHT, QImage.Format.Format_ARGB32_Premultiplied)
    front.fill(QColor("#485a65"))
    renderer = QSvgRenderer(DRAWING.encode("utf-8"))
    glare = QLinearGradient(0, HEIGHT, WIDTH, 0)
    glare.setColorAt(0, QColor(0, 0, 0, 32))
    glare.setColorAt(0.5, QColor(235, 246, 255, 36))
    glare.setColorAt(1, QColor(8, 26, 38, 20))
    with QPainter(front) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(front.rect()))
        painter.fillRect(front.rect(), glare)

    photo = QImage(990, 620, QImage.Format.Format_RGB32)
    photo.fill(QColor("#53636c"))
    source = QPolygonF([QPointF(0, 0), QPointF(WIDTH, 0), QPointF(WIDTH, HEIGHT), QPointF(0, HEIGHT)])
    corners = QPolygonF([QPointF(136, 63), QPointF(891, 103), QPointF(854, 552), QPointF(85, 534)])
    transform = QTransform()
    QTransform.quadToQuad(source, corners, transform)
    with QPainter(photo) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setTransform(transform)
        painter.drawImage(0, 0, front)
    return photo, front


def create_demo(folder: Path):
    source = folder / "sample.png"
    photo, front = demo_images()
    if not photo.save(str(source)):
        raise OSError("합성 명판 사진을 저장하지 못했습니다.")
    library = folder / "projects"
    project = Project.create(library, "예제 명판", source)
    save_reference(front, project.reference)
    run_id = project.start_run(project.reference, WIDTH, HEIGHT, "160", None, "medium", "전체 명판을 구성하세요.")
    run = project.run_path(run_id)
    write_svg(svg_tree(DRAWING), run / "drawing.svg")
    checks = ["합성 예제입니다. 이 이력은 Codex 호출 없이 준비했습니다.",
              "네 모서리의 타공과 표 선을 사진에 겹쳐 확인할 수 있습니다."]
    (run / "drawing.checks.json").write_text(json.dumps(checks, ensure_ascii=False), encoding="utf-8")
    project.end_run(run_id, "ready")
    return library, project
