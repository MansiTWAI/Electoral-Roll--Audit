from dataclasses import dataclass
from pathlib import Path
import cv2
import numpy as np

@dataclass(frozen=True)
class CardBox:
    x: int
    y: int
    width: int
    height: int

def _row_major(boxes: list[CardBox], tolerance: int) -> list[CardBox]:
    rows: list[list[CardBox]] = []
    for box in sorted(boxes, key=lambda b: b.y):
        row = next((r for r in rows if abs(r[0].y - box.y) <= tolerance), None)
        if row is None:
            rows.append([box])
        else:
            row.append(box)
    return [box for row in rows for box in sorted(row, key=lambda b: b.x)]

def detect_voter_cards(image: np.ndarray, minimum_rows: int = 4) -> list[CardBox]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = gray.shape
    horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, w // 18), 1)))
    vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(25, h // 35))))
    grid = cv2.dilate(cv2.bitwise_or(horizontal, vertical), np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(grid, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    candidates: list[CardBox] = []
    for contour in contours:
        x, y, cw, ch = cv2.boundingRect(contour)
        area_ratio = (cw * ch) / (w * h)
        if 0.018 <= area_ratio <= 0.16 and 0.22 <= cw / w <= 0.38 and 0.055 <= ch / h <= 0.22 and y > h * 0.015:
            candidates.append(CardBox(x, y, cw, ch))
    # Remove overlapping inner rectangles such as photograph boxes.
    kept: list[CardBox] = []
    for box in sorted(candidates, key=lambda b: b.width * b.height, reverse=True):
        if not any(abs(box.x-k.x) < 12 and abs(box.y-k.y) < 12 and abs(box.width-k.width) < 20 for k in kept):
            kept.append(box)
    tolerance = max(20, h // 100)
    ordered = _row_major(kept, tolerance)
    rows: list[list[CardBox]] = []
    for box in ordered:
        row = next((item for item in rows if abs(item[0].y - box.y) <= tolerance), None)
        if row is None:
            rows.append([box])
        else:
            row.append(box)

    # A voter-data page has a repeated grid. Isolated rectangles on maps and
    # summary pages are not voter cards. Four repeated rows is conservative
    # enough to reject those pages while accepting normal and short roll pages.
    if len(rows) < minimum_rows:
        return []
    if minimum_rows >= 4 and sum(len(row) for row in rows) < 12:
        return []

    # Scans often contain broken vertical rules, causing contour detection to
    # expose only one of the three boxes in each otherwise reliable row. Once
    # repeated rows establish the grid, reconstruct the three equal columns.
    if minimum_rows >= 4 and sum(len(row) for row in rows) < len(rows) * 2:
        card_width = int(np.median([box.width for row in rows for box in row]))
        margin = int(np.median([min(box.x, max(0, w - box.x - box.width)) for row in rows for box in row]))
        step = (w - 2 * margin - card_width) / 2
        reconstructed: list[CardBox] = []
        for row in sorted(rows, key=lambda item: item[0].y):
            y = int(np.median([box.y for box in row]))
            height = int(np.median([box.height for box in row]))
            reconstructed.extend(CardBox(int(round(margin + column * step)), y, card_width, height) for column in range(3))
        return reconstructed
    return ordered

def draw_detection_preview(image: np.ndarray, boxes: list[CardBox], path: Path,
                           serials: list[str | None] | None = None,
                           statuses: list[str] | None = None) -> None:
    preview = image.copy()
    if boxes:
        x1, y1 = min(box.x for box in boxes), min(box.y for box in boxes)
        x2 = max(box.x + box.width for box in boxes); y2 = max(box.y + box.height for box in boxes)
        cv2.rectangle(preview, (x1, y1), (x2, y2), (255, 120, 0), 5)
    for index, box in enumerate(boxes, 1):
        status = statuses[index - 1] if statuses and index <= len(statuses) else "EXPECTED"
        color = (0, 0, 255) if status == "OCR_FAILED" else (0, 170, 0)
        serial = serials[index - 1] if serials and index <= len(serials) else None
        cv2.rectangle(preview, (box.x, box.y), (box.x + box.width, box.y + box.height), color, 4)
        cv2.putText(preview, f"Card {index} / Serial {serial or '?'}", (box.x + 8, box.y + 30), cv2.FONT_HERSHEY_SIMPLEX, .65, color, 2)
    cv2.imwrite(str(path), preview)


def project_layout(template_shape: tuple[int, int], boxes: list[CardBox], image_shape: tuple[int, ...]) -> list[CardBox]:
    """Scale a previously validated fixed-grid layout to a matching page."""
    old_h, old_w = template_shape
    new_h, new_w = image_shape[:2]
    sx, sy = new_w / old_w, new_h / old_h
    return [CardBox(round(box.x * sx), round(box.y * sy), round(box.width * sx), round(box.height * sy)) for box in boxes]


def layout_matches(image: np.ndarray, boxes: list[CardBox]) -> bool:
    """Cheaply verify that projected card borders still exist."""
    if len(boxes) < 12:
        return False
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    h, w = gray.shape
    matched = 0
    for box in boxes[::max(1, len(boxes) // 9)]:
        x1, x2 = max(0, box.x), min(w, box.x + box.width)
        y1, y2 = max(0, box.y), min(h, box.y + box.height)
        thickness = max(2, min(box.width, box.height) // 100)
        if x2 <= x1 or y2 <= y1:
            continue
        top = gray[y1:min(y2, y1 + thickness), x1:x2]
        bottom = gray[max(y1, y2 - thickness):y2, x1:x2]
        score = max(float(np.mean(top < 180)), float(np.mean(bottom < 180)))
        matched += score >= 0.18
    return matched >= 6
