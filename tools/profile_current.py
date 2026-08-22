"""Profile the current production OCR path without changing its behaviour."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2

from app.config import get_settings
from app.services.card_detector import detect_voter_cards
from app.services.normalization import normalize_voter
from app.services.ocr_service import recognize_card_paths
from app.services.pdf_service import render_pages
from app.services.validation import validate_voter
from app.services.voter_parser import parse_voter_card


def elapsed(start: float) -> float:
    return time.perf_counter() - start


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--pages", type=int, default=1)
    args = parser.parse_args()
    settings = get_settings()
    timings = {key: 0.0 for key in (
        "pdf_rendering", "page_read", "card_detection", "image_saving",
        "ocr_model_and_inference", "parsing_validation", "database", "excel",
    )}
    cards = 0
    started = time.perf_counter()
    temp = Path(tempfile.mkdtemp(prefix="voter-profile-"))
    try:
        iterator = render_pages(args.pdf, temp / "pages", settings.pdf_render_dpi)
        for index in range(args.pages):
            stage = time.perf_counter()
            try:
                page_no, page_path = next(iterator)
            except StopIteration:
                break
            timings["pdf_rendering"] += elapsed(stage)

            stage = time.perf_counter()
            image = cv2.imread(str(page_path))
            timings["page_read"] += elapsed(stage)
            if image is None:
                raise RuntimeError(f"Cannot read page {page_no}")

            stage = time.perf_counter()
            boxes = detect_voter_cards(image)
            timings["card_detection"] += elapsed(stage)

            paths: list[str] = []
            stage = time.perf_counter()
            for card_index, box in enumerate(boxes, 1):
                path = temp / f"p{page_no:04d}_c{card_index:03d}.png"
                cv2.imwrite(str(path), image[box.y:box.y + box.height, box.x:box.x + box.width])
                paths.append(str(path))
            timings["image_saving"] += elapsed(stage)
            cards += len(paths)

            stage = time.perf_counter()
            batches = recognize_card_paths(paths, settings.ocr_language)
            timings["ocr_model_and_inference"] += elapsed(stage)

            stage = time.perf_counter()
            for segments in batches:
                validate_voter(normalize_voter(parse_voter_card(segments)), settings.ocr_review_threshold)
            timings["parsing_validation"] += elapsed(stage)
    finally:
        shutil.rmtree(temp, ignore_errors=True)

    total = elapsed(started)
    pages = min(args.pages, index + 1) if "index" in locals() else 0
    report = {
        "pages": pages,
        "cards": cards,
        "timings_seconds": {key: round(value, 3) for key, value in timings.items()},
        "total_seconds": round(total, 3),
        "seconds_per_page": round(total / max(1, pages), 3),
        "seconds_per_card": round(total / max(1, cards), 3),
        "cards_per_second": round(cards / max(total, 0.001), 3),
        "note": "OCR timing includes the one-time model initialization in this fresh process",
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
