"""Fixed electoral-roll grid templates and accountable card-slot generation."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from statistics import median

from app.services.card_detector import CardBox


@dataclass(frozen=True)
class DocumentTemplate:
    image_height: int
    image_width: int
    columns: int
    column_x: tuple[int, ...]
    row_y: tuple[int, ...]
    card_width: int
    card_height: int
    roi: tuple[int, int, int, int]

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


def _cluster_rows(boxes: list[CardBox], tolerance: int) -> list[list[CardBox]]:
    rows: list[list[CardBox]] = []
    for box in sorted(boxes, key=lambda item: item.y):
        row = next((candidate for candidate in rows if abs(median(item.y for item in candidate) - box.y) <= tolerance), None)
        if row is None:
            rows.append([box])
        else:
            row.append(box)
    return sorted(rows, key=lambda row: median(item.y for item in row))


def build_template(image_shape: tuple[int, ...], detected: list[CardBox], columns: int = 3, padding: tuple[int, int, int, int] = (15, 30, 15, 30)) -> DocumentTemplate | None:
    """Build a document template from a reliable repeated grid."""
    if len(detected) < columns * 4:
        return None
    height, width = image_shape[:2]
    tolerance = max(16, height // 120)
    rows = _cluster_rows(detected, tolerance)
    if len(rows) < 4:
        return None
    card_width = round(median(box.width for box in detected))
    card_height = round(median(box.height for box in detected))
    # Page thirds are more robust than requiring every contour to exist.
    column_groups = [[] for _ in range(columns)]
    for box in detected:
        center = box.x + box.width / 2
        index = min(columns - 1, max(0, int(center / width * columns)))
        column_groups[index].append(box.x)
    if any(not group for group in column_groups):
        margin = round(median(min(box.x, max(0, width - box.x - box.width)) for box in detected))
        step = (width - 2 * margin - card_width) / max(1, columns - 1)
        column_x = tuple(round(margin + index * step) for index in range(columns))
    else:
        column_x = tuple(round(median(group)) for group in column_groups)
    row_y = tuple(round(median(box.y for box in row)) for row in rows)
    left_pad, top_pad, right_pad, bottom_pad = padding
    x1 = max(0, min(column_x) - left_pad)
    y1 = max(0, min(row_y) - top_pad)
    x2 = min(width, max(column_x) + card_width + right_pad)
    y2 = min(height, max(row_y) + card_height + bottom_pad)
    return DocumentTemplate(height, width, columns, column_x, row_y, card_width, card_height, (x1, y1, x2, y2))


def slots_from_template(template: DocumentTemplate, image_shape: tuple[int, ...]) -> list[CardBox]:
    """Project every logical row/column slot; borders are not required."""
    height, width = image_shape[:2]
    sx, sy = width / template.image_width, height / template.image_height
    return [
        CardBox(round(x * sx), round(y * sy), round(template.card_width * sx), round(template.card_height * sy))
        for y in template.row_y for x in template.column_x
    ]


def complete_detected_grid(image_shape: tuple[int, ...], detected: list[CardBox], columns: int = 3) -> tuple[list[CardBox], DocumentTemplate | None]:
    """Turn partial contour evidence into explicit expected slots."""
    template = build_template(image_shape, detected, columns)
    if template is None:
        return detected, None
    rows = _cluster_rows(detected, max(16, image_shape[0] // 120))
    if rows and len(rows[-1]) < columns and all(len(row) >= columns for row in rows[:-1]):
        # A short last row is printed structure, not a broken contour. Keep
        # one/two-card endings exact instead of fabricating empty cells.
        ordered = [box for row in rows for box in sorted(row, key=lambda item: item.x)]
        return ordered, template
    return slots_from_template(template, image_shape), template


def coverage_metrics(slots: list[CardBox], columns: int = 3) -> dict[str, int | float]:
    rows = (len(slots) + columns - 1) // columns if slots else 0
    return {"rows_detected": rows, "columns_detected": min(columns, len(slots)) if slots else 0, "expected_slots": len(slots)}
