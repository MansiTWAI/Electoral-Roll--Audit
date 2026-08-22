from types import SimpleNamespace

from app.services.coverage_service import analyze_coverage, compress_serial_ranges
from app.services.card_detector import CardBox
from app.services.template_engine import build_template, complete_detected_grid, coverage_metrics, slots_from_template


def test_serial_ranges_are_compact_and_sorted():
    assert compress_serial_ranges([5, 2, 3, 4, 9, 9]) == "2-5, 9"


def test_coverage_localizes_missing_slot_and_serial_without_fabrication():
    page = SimpleNamespace(page_number=3, expected_slots=3, columns_detected=3)
    voters = [
        SimpleNamespace(page_number=3, row_number=1, column_number=1, serial_number="1", section_type="base", structural_status="ACCOUNTED", card_index=1),
        SimpleNamespace(page_number=3, row_number=1, column_number=3, serial_number="3", section_type="base", structural_status="OCR_FAILED", card_index=3),
    ]
    report = analyze_coverage([page], voters)
    assert report.expected_slots == 3
    assert report.accounted_slots == 2
    assert report.ocr_failed_slots == 1
    assert report.missing_positions == ("p3:r1:c2",)
    assert report.missing_serial_candidates == ("base:2-2",)


def test_template_completes_a_partially_detected_three_column_row():
    boxes = [CardBox(20 + column * 300, 40 + row * 180, 280, 170) for row in range(5) for column in range(3)]
    boxes.pop(7)
    template = build_template((1000, 1000, 3), boxes, columns=3)
    assert template is not None
    completed, _ = complete_detected_grid((1000, 1000, 3), boxes)
    assert len(completed) == 15
    assert slots_from_template(template, (1000, 1000, 3))[0].x == 20


def test_short_page_counts_only_printed_partial_row_slots():
    slots = [CardBox(20, 40, 280, 170), CardBox(320, 40, 280, 170)]
    assert coverage_metrics(slots) == {"rows_detected": 1, "columns_detected": 2, "expected_slots": 2}
