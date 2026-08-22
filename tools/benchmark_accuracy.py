#!/usr/bin/env python
"""Measure OCR field accuracy only against a manually verified card manifest."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.services.normalization import normalize_voter
from app.services.ocr_service import recognize_card_paths
from app.services.validation import validate_voter
from app.services.voter_parser import parse_voter_card

FIELDS = {
    "serial": "serial_number", "name": "name", "house": "house_number_normalized",
    "age": "age", "gender": "gender", "epic": "epic_number",
}


def load_manifest(root: Path) -> list[dict]:
    files = [root] if root.is_file() else ([root / "manifest.json"] if (root / "manifest.json").is_file() else sorted(root.glob("*.json")))
    items: list[dict] = []
    for path in files:
        content = json.loads(path.read_text(encoding="utf-8"))
        items.extend(content if isinstance(content, list) else content.get("cards", []))
    if not items:
        raise SystemExit("No ground-truth cards found. Supply manifest.json with a cards array.")
    return items


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("ground_truth", type=Path)
    args = parser.parse_args(); items = load_manifest(args.ground_truth)
    root = args.ground_truth.parent if args.ground_truth.is_file() else args.ground_truth
    image_items = [item for item in items if item.get("image") and not item.get("prediction")]
    if image_items:
        paths = [str((root / item["image"]).resolve()) for item in image_items]
        batches = recognize_card_paths(paths)
        for item, segments in zip(image_items, batches, strict=True):
            parsed = validate_voter(normalize_voter(parse_voter_card(segments)))
            parsed["targeted_retry"] = any(segment.retry_attempted for segment in segments)
            item["prediction"] = parsed
    measured: dict[str, tuple[int, int]] = {}
    for label, field in FIELDS.items():
        checked = correct = 0
        for item in items:
            expected = item.get(field, item.get(label))
            if expected is None: continue
            checked += 1
            actual = (item.get("prediction") or {}).get(field)
            correct += str(actual) == str(expected)
        measured[label] = (correct, checked)
    predictions = [item.get("prediction") or {} for item in items]
    manual = sum(bool(row.get("needs_review", True)) for row in predictions)
    retry = sum(bool(row.get("targeted_retry")) and not row.get("needs_review", True) for row in predictions)
    auto = len(items) - manual - retry
    percent = lambda count, total: 100 * count / total if total else 0.0
    print(f"Card coverage          {percent(sum(bool(row) for row in predictions), len(items)):7.2f}%")
    for label, (correct, checked) in measured.items():
        print(f"{label.title()} exact{''.ljust(max(1, 18-len(label)))}{percent(correct, checked):7.2f}%  ({correct}/{checked})")
    print(f"\nAuto-approved         {percent(auto, len(items)):7.2f}%")
    print(f"Targeted retry        {percent(retry, len(items)):7.2f}%")
    print(f"Manual review         {percent(manual, len(items)):7.2f}%")


if __name__ == "__main__":
    main()
