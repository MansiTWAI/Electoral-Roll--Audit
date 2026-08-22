"""Benchmark EasyOCR on the same voter-card sample as PaddleOCR."""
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
import easyocr
import numpy as np

from app.services.ocr_service import OCRSegment
from app.services.voter_parser import parse_voter_card


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("cards", type=Path)
    args = parser.parse_args()
    paths = sorted(args.cards.glob("p*_c???.png"))
    images = []
    for path in paths:
        image = cv2.imread(str(path))
        height, width = image.shape[:2]
        image[round(height * 0.18):round(height * 0.79), round(width * 0.52):width] = 255
        images.append(cv2.resize(image, (1600, 650), interpolation=cv2.INTER_AREA))
    init_started = time.perf_counter()
    reader = easyocr.Reader(["hi", "en"], gpu=False, model_storage_directory=str(Path("data/easyocr").resolve()), verbose=False)
    init_seconds = time.perf_counter() - init_started
    started = time.perf_counter()
    results = reader.readtext_batched(np.stack(images), batch_size=8, workers=0, detail=1, canvas_size=1600, mag_ratio=1.0)
    ocr_seconds = time.perf_counter() - started
    parsed = []
    for card in results:
        segments = [OCRSegment(text, float(confidence), box) for box, text, confidence in card]
        parsed.append(parse_voter_card(segments))
    required = ("serial_number", "epic_number", "name", "relative_name", "house_number", "age", "gender")
    print(json.dumps({
        "cards": len(images), "model_init_seconds": round(init_seconds, 3), "ocr_seconds": round(ocr_seconds, 3),
        "seconds_per_card": round(ocr_seconds / max(1, len(images)), 3),
        "completeness": {key: sum(bool(row.get(key)) for row in parsed) for key in required},
        "sample": parsed[:6],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
