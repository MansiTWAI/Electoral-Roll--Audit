from dataclasses import asdict
import json

from app.services.card_detector import CardBox


def classify_page(page_number: int, total_pages: int, boxes: list[CardBox]) -> tuple[str, str, float]:
    if len(boxes) >= 1:
        return "voter", "base", min(0.99, 0.75 + len(boxes) / 120)
    if page_number == 1:
        return "cover", "unknown", 0.65
    if page_number >= total_pages - 1:
        return "summary", "unknown", 0.55
    return "unknown", "unknown", 0.35


def calibration_metadata(image_shape: tuple[int, ...], boxes: list[CardBox]) -> str:
    height, width = image_shape[:2]
    payload = {
        "image_width": width,
        "image_height": height,
        "boxes": [{**asdict(box), "x_norm": box.x / width, "y_norm": box.y / height, "w_norm": box.width / width, "h_norm": box.height / height} for box in boxes],
        "columns": 3 if boxes else 0,
    }
    return json.dumps(payload, ensure_ascii=False)
