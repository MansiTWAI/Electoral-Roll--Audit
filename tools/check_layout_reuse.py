"""Cheaply validate fixed-grid reuse over an entire PDF without running OCR."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.services.card_detector import detect_voter_cards, layout_matches, project_layout
from app.services.pdf_service import render_page_images


def main() -> None:
    parser = argparse.ArgumentParser(); parser.add_argument("pdf", type=Path); args = parser.parse_args()
    template = None; rows = []; started = time.perf_counter()
    for page, image in render_page_images(args.pdf, get_settings().pdf_render_dpi):
        mode = "detected"
        boxes = []
        if template:
            boxes = project_layout(template[0], template[1], image.shape)
            if layout_matches(image, boxes):
                mode = "reused"
            else:
                boxes = []
        if not boxes:
            boxes = detect_voter_cards(image)
        if boxes and template is None:
            template = (image.shape[:2], boxes)
        rows.append({"page": page, "cards": len(boxes), "layout": mode})
    print(json.dumps({"seconds": round(time.perf_counter() - started, 3), "pages": rows}, indent=2))


if __name__ == "__main__": main()
