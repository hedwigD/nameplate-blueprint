from itertools import chain, combinations

import cv2
import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage


def estimate_corners(photo):
    """Return four well-supported plate corners in original photo coordinates."""
    sample = photo
    if max(photo.width(), photo.height()) > 1000:
        sample = photo.scaled(1000, 1000, Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
    sample = sample.convertToFormat(QImage.Format.Format_RGB888)
    width, height = sample.width(), sample.height()
    if min(width, height) < 96:
        return ()
    rgb = np.ndarray((height, width, 3), dtype=np.uint8, buffer=sample.constBits(),
                     strides=(sample.bytesPerLine(), 3, 1))
    softened = cv2.GaussianBlur(rgb, (5, 5), 0)
    edges = cv2.Canny(softened, 22, 65)
    gray = cv2.cvtColor(softened, cv2.COLOR_RGB2GRAY)
    saturation = cv2.cvtColor(softened, cv2.COLOR_RGB2HSV)[:, :, 1]
    distances = cv2.distanceTransform(cv2.bitwise_not(edges), cv2.DIST_L2, 3)
    area = width * height
    outlines = []
    for mask in boundary_masks(edges, gray, saturation):
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            if 0.15 * area <= cv2.contourArea(contour) <= 0.96 * area:
                points = quadrilateral(contour)
                if points is not None:
                    outlines.append(points)
    largest_area, largest = 0.18 * area, None
    for points in chain(outlines, line_outlines(edges)):
        if not cv2.isContourConvex(points):
            continue
        outline_area = cv2.contourArea(points)
        if largest_area < outline_area <= 0.96 * area and supported_edges(points, distances):
            largest_area, largest = outline_area, points

    if largest is None:
        return ()
    substantial = [(cv2.contourArea(shape), shape) for shape in outlines]
    substantial = [(size, shape) for size, shape in substantial if size >= 0.30 * largest_area]
    for (first_area, first), (second_area, second) in combinations(substantial, 2):
        if first_area + second_area >= 0.72 * largest_area:
            overlap, _ = cv2.intersectConvexConvex(first, second)
            if overlap < 0.12 * min(first_area, second_area):
                return ()

    return tuple(QPointF(float(x) * photo.width() / width, float(y) * photo.height() / height)
                 for x, y in largest)


def boundary_masks(edges, gray, saturation):
    for size in (5, 11):
        yield cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((size, size), np.uint8))
    for channel in (gray, saturation):
        _, mask = cv2.threshold(channel, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        yield mask
        yield cv2.bitwise_not(mask)


def quadrilateral(contour):
    hull = cv2.convexHull(contour)
    perimeter = cv2.arcLength(hull, True)
    for fraction in (0.008, 0.015, 0.024):
        polygon = cv2.approxPolyDP(hull, fraction * perimeter, True)
        if len(polygon) == 4 and cv2.isContourConvex(polygon):
            points = polygon.reshape(4, 2).astype(np.float32)
            center = points.mean(axis=0)
            offsets = points - center
            points = points[np.argsort(np.arctan2(offsets[:, 1], offsets[:, 0]))]
            return np.roll(points, -int(np.argmin(points.sum(axis=1))), axis=0)
    return None


def line_outlines(edges):
    height, width = edges.shape
    short_side = min(width, height)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, 35,
                            minLineLength=round(0.13 * short_side), maxLineGap=30)
    if lines is None:
        return
    segments = sorted(lines[:, 0], key=lambda line: np.linalg.norm(line[2:] - line[:2]), reverse=True)
    horizontal = straight_sides(segments, width, height, vertical=False)
    vertical = straight_sides(segments, height, width, vertical=True)
    for top, bottom in combinations(horizontal, 2):
        if (bottom[0] - top[0]) * width / 2 + bottom[1] - top[1] < 0.22 * short_side:
            continue
        for left, right in combinations(vertical, 2):
            if (right[0] - left[0]) * height / 2 + right[1] - left[1] < 0.22 * short_side:
                continue
            points = np.array([crossing(top, left), crossing(top, right),
                               crossing(bottom, right), crossing(bottom, left)], dtype=np.float32)
            if (points >= -2).all() and (points <= (width + 1, height + 1)).all():
                yield np.clip(points, 0, (width - 1, height - 1)).astype(np.float32)


def straight_sides(segments, along, across, *, vertical):
    sides = []
    for x1, y1, x2, y2 in segments:
        if vertical:
            x1, y1, x2, y2 = y1, x1, y2, x2
        dx, dy = int(x2) - int(x1), int(y2) - int(y1)
        if abs(dx) < 0.12 * along or abs(dy) > 0.60 * abs(dx):
            continue
        slope = dy / dx
        midpoint = y1 + (along / 2 - x1) * slope
        if not 0 < midpoint < across or any(abs(midpoint - other[0]) < 9 for other in sides):
            continue
        sides.append((midpoint, slope, y1 - slope * x1))
    if not sides:
        return []
    # The outline can be fainter than long printed rules, so keep candidates near both extremes.
    by_position = sorted(sides)
    selected = set(sides[:8]) | set(by_position[:3]) | set(by_position[-3:])
    return [(slope, offset) for _, slope, offset in sorted(selected)]


def crossing(horizontal, vertical):
    rise, y_origin = horizontal
    run, x_origin = vertical
    x = (run * y_origin + x_origin) / (1 - rise * run)
    return x, rise * x + y_origin


def supported_edges(points, distances):
    height, width = distances.shape
    sides = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(sides, axis=1)
    if min(lengths) < 0.16 * min(width, height):
        return False
    unit = sides / lengths[:, None]
    if np.max(np.abs(np.sum(unit * np.roll(unit, -1, axis=0), axis=1))) > 0.70:
        return False
    # Strong foreshortening and spurious diagonal background edges need manual confirmation.
    if np.max(np.sum(unit[:2] * unit[2:], axis=1)) > -0.975:
        return False
    if max(lengths[0] / lengths[2], lengths[2] / lengths[0],
           lengths[1] / lengths[3], lengths[3] / lengths[1]) > 1.75:
        return False
    # Check the middle of each side so real rounded corners do not lower support.
    fractions = np.linspace(0.10, 0.90, 70, dtype=np.float32)
    samples = np.rint(points[:, None, :] + sides[:, None, :] * fractions[None, :, None]).astype(int)
    support = (distances[samples[:, :, 1], samples[:, :, 0]] <= 4).mean(axis=1)
    return min(support) >= 0.60 and support.mean() >= 0.78
