#!/usr/bin/env python3
"""Measure OCR model and one-page memory use without starting the web server."""
from __future__ import annotations

import argparse
import gc
from pathlib import Path
import sys
import threading
import time

import cv2
import numpy as np
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.services.ocr_service import _engine, ocr_runtime_metrics, run_ocr
from app.services.pdf_service import render_page_images
from app.services.runtime_monitor import memory_snapshot


def rss_mb() -> float:
    return psutil.Process().memory_info().rss / 1024 / 1024


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", type=Path, help="Render page 1 from a representative PDF")
    args = parser.parse_args()
    settings = get_settings()
    settings.ensure_directories()
    peak = rss_mb()
    stopped = threading.Event()

    def sample_peak() -> None:
        nonlocal peak
        while not stopped.wait(0.05):
            peak = max(peak, rss_mb())

    sampler = threading.Thread(target=sample_peak, daemon=True)
    sampler.start()
    baseline = rss_mb()
    print(f"Baseline                 {baseline:.1f} MB")
    _engine(settings.ocr_language)
    loaded = rss_mb()
    print(f"OCR model loaded         {loaded:.1f} MB")
    if args.pdf:
        renderer = render_page_images(args.pdf, 150)
        _page_number, image = next(renderer)
        renderer.close()
    else:
        # Approximate one RGB A4/letter page at 150 DPI. A representative PDF
        # is strongly preferred because blank input understates inference work.
        image = np.full((1754, 1240, 3), 255, dtype=np.uint8)
        cv2.putText(image, "ABC1234567 123", (80, 180), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    rendered = rss_mb()
    print(f"Rendered page            {rendered:.1f} MB")
    roi = image[: max(1, image.shape[0] // 3), : max(1, image.shape[1] // 2)]
    run_ocr(roi, settings.ocr_language)
    inference = rss_mb()
    print(f"OCR inference            {inference:.1f} MB")
    del roi, image
    gc.collect()
    time.sleep(0.1)
    final = rss_mb()
    stopped.set(); sampler.join(timeout=1)
    peak = max(peak, float(memory_snapshot()["peak_rss_mb"]))
    print(f"Peak RSS                 {peak:.1f} MB")
    print(f"After cleanup            {final:.1f} MB")
    print(f"OCR model RSS increase   {loaded - baseline:.1f} MB")
    print(f"OCR initializations      {ocr_runtime_metrics()['ocr_model_initialization_count']}")
    if peak >= 450:
        print(f"VERDICT                   NOT VIABLE (measured minimum > {peak:.0f} MB)")
        return 2
    print("VERDICT                   SAFE" if peak < 400 else "VERDICT                   MARGINAL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
