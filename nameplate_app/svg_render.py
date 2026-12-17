from functools import lru_cache
from math import isfinite
from xml.etree import ElementTree as ET

import numpy as np
from PySide6.QtGui import QImage
from resvg_py import svg_to_bytes


def svg_image(markup, **options):
    image = QImage.fromData(bytes(svg_to_bytes(svg_string=markup, **options)), "PNG")
    if image.isNull():
        raise ValueError("SVG 미리보기를 열 수 없습니다.")
    return image


def svg_number(value):
    number = float(value.strip().removesuffix("px"))
    if not isfinite(number):
        raise ValueError("유한한 SVG 좌표와 길이가 필요합니다.")
    return number


@lru_cache(maxsize=128)
def measure_ink(svg_tag, text, font, tracking_em):
    # Measure at a fixed, larger font size so small print is not rounded to whole pixels.
    size, anchor = 96, 96
    width = min(8192, size * (len(text) * 2 + 4))
    probe = ET.Element(svg_tag, width=str(width), height="256")
    line = ET.SubElement(probe, svg_tag.removesuffix("svg") + "text", dict(font))
    line.attrib.update({"x": str(anchor), "y": "144", "font-size": str(size),
                        "letter-spacing": f"{tracking_em * size:.8g}px", "fill": "#000"})
    line.text = text
    image = svg_image(ET.tostring(probe, encoding="unicode")).convertToFormat(QImage.Format.Format_RGBA8888)
    pixels = np.ndarray((image.height(), image.width(), 4), dtype=np.uint8, buffer=image.constBits(),
                        strides=(image.bytesPerLine(), 4, 1))
    columns = np.flatnonzero(np.any(pixels[:, :, 3] >= 64, axis=0))
    if not columns.size or columns[0] == 0 or columns[-1] == image.width() - 1:
        raise ValueError("서체의 글자 폭을 측정할 수 없습니다.")
    return (int(columns[0]) - anchor) / size, int(columns[-1] - columns[0] + 1) / size


def fit_text_lines(root):
    checks = []
    for line in root.iter(root.tag.removesuffix("svg") + "text"):
        left = line.attrib.pop("data-ink-left", None)
        width = line.attrib.pop("data-ink-width", None)
        if left is None and width is None:
            continue
        name = line.get("id") or (line.text or "").strip()[:48] or "텍스트"
        try:
            fit_text_line(root.tag, line, left, width)
        except ValueError as error:
            checks.append(f"{name} · 글자 폭 확인 필요. {error}")
    return checks


def fit_text_line(svg_tag, line, left, width):
    if left is None or width is None:
        raise ValueError("인쇄된 글자 줄의 왼쪽 위치와 폭이 모두 필요합니다.")
    other_layout = ("transform", "style", "textLength", "lengthAdjust", "dx", "dy", "rotate", "writing-mode")
    if len(line) or not (line.text or "").strip() or any(
        key in line.attrib for key in other_layout
    ):
        raise ValueError("가로 보정은 별도 변형이 없는 한 줄의 텍스트에 적용할 수 있습니다.")

    target_left, target_width = svg_number(left), svg_number(width)
    font_size = svg_number(line.get("font-size", "0"))
    if target_width <= 0 or font_size <= 0 or not line.get("font-family", "").strip():
        raise ValueError("양수인 글자 폭과 글자 크기, 서체명이 필요합니다.")

    spacing = line.get("letter-spacing", "0")
    tracking = 0 if spacing.strip() == "normal" else svg_number(spacing)
    font = tuple((key, line.attrib[key]) for key in ("font-family", "font-weight", "font-style", "font-stretch")
                 if key in line.attrib)
    ink_offset, ink_width = measure_ink(svg_tag, line.text, font, tracking / font_size)
    scale = target_width / (ink_width * font_size)
    if not 0.15 <= scale <= 4:
        raise ValueError("측정한 글자 폭과 서체의 폭 차이가 커서 원본을 확인해야 합니다.")
    origin = target_left - scale * ink_offset * font_size
    line.set("x", "0")
    line.set("text-anchor", "start")
    line.set("letter-spacing", f"{tracking:.8g}px")
    line.set("transform", f"matrix({scale:.9g} 0 0 1 {origin:.9g} 0)")
