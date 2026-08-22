"""Time the exact multiprocessing OCR call used by the application."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.processing_service import _recognize_page_cards, shutdown_fast_ocr_pool


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("cards", type=Path)
    args = parser.parse_args()
    paths = list(sorted(args.cards.glob("p*_c???.png")))
    encoded = []
    for path in paths:
        ok, payload = cv2.imencode(".jpg", cv2.imread(str(path)), [cv2.IMWRITE_JPEG_QUALITY, 96])
        if not ok:
            raise RuntimeError(f"Could not encode {path}")
        encoded.append(payload.tobytes())
    started = time.perf_counter()
    results = _recognize_page_cards(encoded, "hi")
    seconds = time.perf_counter() - started
    shutdown_fast_ocr_pool()
    print(json.dumps({"cards": len(results), "seconds": round(seconds, 3), "cards_per_second": round(len(results) / seconds, 3)}, indent=2))


if __name__ == "__main__":
    main()
