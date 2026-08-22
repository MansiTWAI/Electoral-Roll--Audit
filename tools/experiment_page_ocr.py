"""Measure page-region OCR and geometric assignment on a real voter page."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np
import pymupdf

from app.services.card_detector import detect_voter_cards
from app.services.ocr_service import run_ocr
from app.services.voter_parser import parse_voter_card


def render(path: Path, dpi: int = 300) -> np.ndarray:
    with pymupdf.open(path) as document:
        pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), alpha=False)
    return cv2.cvtColor(np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n), cv2.COLOR_RGB2BGR)


def center(segment) -> tuple[float, float]:
    points = np.asarray(segment.box, dtype=float)
    return float(points[:, 0].mean()), float(points[:, 1].mean())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    started = time.perf_counter()
    image = render(args.pdf)
    rendered = time.perf_counter()
    boxes = detect_voter_cards(image)
    detected = time.perf_counter()
    if not boxes:
        raise SystemExit("No voter grid")
    left = min(box.x for box in boxes)
    top = min(box.y for box in boxes)
    right = max(box.x + box.width for box in boxes)
    bottom = max(box.y + box.height for box in boxes)
    region = image[top:bottom, left:right].copy()
    # Repeated photographs occupy the right half of each card. Mask them in
    # page coordinates while preserving the serial/EPIC header strip.
    for box in boxes:
        x1 = box.x - left + round(box.width * 0.50)
        x2 = box.x - left + box.width
        y1 = box.y - top + round(box.height * 0.18)
        y2 = box.y - top + round(box.height * 0.78)
        region[y1:y2, x1:x2] = 255
    segments = run_ocr(region)
    ocr_done = time.perf_counter()
    assigned = [[] for _ in boxes]
    for segment in segments:
        x, y = center(segment)
        x += left
        y += top
        for index, box in enumerate(boxes):
            if box.x <= x <= box.x + box.width and box.y <= y <= box.y + box.height:
                shifted = type(segment)(segment.text, segment.confidence, [[px + left, py + top] for px, py in segment.box])
                assigned[index].append(shifted)
                break
    parsed = [parse_voter_card(card) for card in assigned]
    finished = time.perf_counter()
    complete = sum(bool(row.get("name") and row.get("house_number_raw") and row.get("age") and row.get("epic_number")) for row in parsed)
    print(json.dumps({
        "cards": len(boxes), "segments": len(segments), "complete_records": complete,
        "render_seconds": round(rendered - started, 3),
        "detect_seconds": round(detected - rendered, 3),
        "ocr_seconds": round(ocr_done - detected, 3),
        "assign_parse_seconds": round(finished - ocr_done, 3),
        "total_seconds": round(finished - started, 3),
        "sample": parsed[:3],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
