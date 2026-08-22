"""Benchmark fixed-template, detection-free field recognition."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import cv2

from app.services.ocr_service import OCRSegment, recognize_text_crops
from app.services.voter_parser import parse_voter_card


FIELDS = (
    ("serial", 0.02, 0.33, 0.02, 0.19),
    ("epic", 0.72, 0.99, 0.02, 0.19),
    ("name", 0.02, 0.55, 0.20, 0.35),
    ("relative", 0.02, 0.61, 0.34, 0.49),
    ("house", 0.02, 0.42, 0.47, 0.62),
    ("age_gender", 0.02, 0.58, 0.58, 0.75),
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("cards", type=Path)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    paths = sorted(args.cards.glob("p*_c???.png"))
    if args.limit:
        paths = paths[:args.limit]
    images = [cv2.imread(str(path)) for path in paths]
    crops = []
    boxes = []
    for image in images:
        height, width = image.shape[:2]
        for _, x1, x2, y1, y2 in FIELDS:
            left, right = round(width * x1), round(width * x2)
            top, bottom = round(height * y1), round(height * y2)
            crops.append(image[top:bottom, left:right])
            boxes.append([[left, top], [right, top], [right, bottom], [left, bottom]])
    started = time.perf_counter()
    results = recognize_text_crops(crops)
    elapsed = time.perf_counter() - started
    parsed = []
    width = len(FIELDS)
    for start in range(0, len(results), width):
        segments = [OCRSegment(result.text, result.confidence, boxes[start + offset]) for offset, result in enumerate(results[start:start + width]) if result]
        parsed.append(parse_voter_card(segments))
    required = ("serial_number", "epic_number", "name", "relative_name", "house_number", "age", "gender")
    completeness = {key: sum(bool(row.get(key)) for row in parsed) for key in required}
    print(json.dumps({
        "cards": len(images), "fields": len(crops), "ocr_seconds": round(elapsed, 3),
        "fields_per_second": round(len(crops) / elapsed, 2), "completeness": completeness,
        "raw_sample": [
            {FIELDS[offset][0]: (results[start + offset].text if results[start + offset] else None) for offset in range(width)}
            for start in range(0, min(len(results), width * 6), width)
        ],
        "sample": parsed[:6],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
