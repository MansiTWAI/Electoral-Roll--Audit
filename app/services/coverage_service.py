"""Structural slot coverage, serial continuity, and anomaly localization."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Iterable

from app.models import Anomaly


@dataclass(frozen=True)
class CoverageReport:
    expected_slots: int
    accounted_slots: int
    ocr_failed_slots: int
    missing_positions: tuple[str, ...]
    missing_serial_candidates: tuple[str, ...]
    duplicate_serial_candidates: tuple[str, ...]

    @property
    def coverage_percent(self) -> float:
        return round(100 * self.accounted_slots / self.expected_slots, 2) if self.expected_slots else 100.0


def compress_serial_ranges(serials: Iterable[int | str]) -> str:
    numbers = sorted({int(value) for value in serials if str(value).isdigit()})
    if not numbers:
        return ""
    ranges: list[str] = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number; continue
        ranges.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = number
    ranges.append(str(start) if start == previous else f"{start}-{previous}")
    return ", ".join(ranges)


def analyze_coverage(pages: Iterable[Any], voters: Iterable[Any]) -> CoverageReport:
    page_rows: dict[int, list[Any]] = defaultdict(list)
    all_voters = list(voters)
    for voter in all_voters:
        page_rows[voter.page_number].append(voter)
    missing_positions: list[str] = []
    expected = accounted = failed = 0
    for page in pages:
        expected += int(getattr(page, "expected_slots", 0) or 0)
        rows = page_rows.get(page.page_number, [])
        accounted += len(rows)
        failed += sum(getattr(row, "structural_status", "") == "OCR_FAILED" for row in rows)
        present = {(getattr(row, "row_number", None), getattr(row, "column_number", None)) for row in rows}
        for index in range(int(getattr(page, "expected_slots", 0) or 0)):
            position = (index // max(1, int(getattr(page, "columns_detected", 3) or 3)) + 1, index % max(1, int(getattr(page, "columns_detected", 3) or 3)) + 1)
            if position not in present:
                missing_positions.append(f"p{page.page_number}:r{position[0]}:c{position[1]}")
    sections: dict[str, list[Any]] = defaultdict(list)
    for voter in sorted(all_voters, key=lambda row: (row.page_number, row.card_index)):
        sections[str(getattr(voter, "section_type", "base"))].append(voter)
    missing_serials: list[str] = []
    duplicates: list[str] = []
    for section, rows in sections.items():
        numeric = [(row, int(row.serial_number)) for row in rows if row.serial_number and str(row.serial_number).isdigit()]
        counts = Counter(value for _, value in numeric)
        duplicates.extend(f"{section}:{value}" for value, count in counts.items() if count > 1)
        if section == "base" and numeric and numeric[0][1] > 1:
            missing_serials.append(f"{section}:1-{numeric[0][1] - 1}")
        for (_, left), (_, right) in zip(numeric, numeric[1:]):
            if right > left + 1:
                missing_serials.append(f"{section}:{left + 1}-{right - 1}")
    return CoverageReport(expected, accounted, failed, tuple(missing_positions), tuple(missing_serials), tuple(duplicates))


def update_page_coverage(pages: Iterable[Any], voters: Iterable[Any]) -> None:
    by_page: dict[int, list[Any]] = defaultdict(list)
    for voter in voters:
        by_page[voter.page_number].append(voter)
    for page in pages:
        rows = sorted(by_page.get(page.page_number, []), key=lambda row: row.card_index)
        page.accounted_slots = len(rows)
        page.ocr_failed_slots = sum(getattr(row, "structural_status", "") == "OCR_FAILED" for row in rows)
        page.coverage_percent = round(100 * len(rows) / page.expected_slots, 2) if page.expected_slots else 100.0
        serials = [str(row.serial_number) for row in rows if row.serial_number]
        page.first_serial = serials[0] if serials else None
        page.last_serial = serials[-1] if serials else None
        if page.expected_slots and len(rows) != page.expected_slots:
            page.structural_status = "COVERAGE_MISMATCH"
        elif page.ocr_failed_slots:
            page.structural_status = "OCR_FAILED_SLOTS"
        elif page.classification == "unknown":
            page.structural_status = "REVIEW_REQUIRED"
        else:
            page.structural_status = "ACCOUNTED"


def build_anomalies(job_id: str, pages: list[Any], voters: list[Any], contract: Any | None = None) -> list[Anomaly]:
    report = analyze_coverage(pages, voters)
    anomalies: list[Anomaly] = []
    for position in report.missing_positions:
        page = int(position.split(":", 1)[0][1:])
        anomalies.append(Anomaly(job_id=job_id, category="missing card slot", page_number=page, observation=f"Expected slot {position} has no manifest record"))
    for candidate in report.missing_serial_candidates:
        anomalies.append(Anomaly(job_id=job_id, category="missing serial candidate", serials=candidate, observation="Serial gap detected; source values were not changed"))
    for candidate in report.duplicate_serial_candidates:
        anomalies.append(Anomaly(job_id=job_id, category="duplicate serial", serials=candidate, observation="Duplicate serial retained exactly as extracted"))
    for page in pages:
        if page.classification == "unknown":
            anomalies.append(Anomaly(job_id=job_id, category="page-layout anomaly", page_number=page.page_number, observation="Page geometry was not confidently classified; manual page review required"))
        if page.ocr_failed_slots:
            anomalies.append(Anomaly(job_id=job_id, category="failed OCR", page_number=page.page_number, observation=f"{page.ocr_failed_slots} expected slots produced no usable OCR"))
    raw_by_normalized: dict[tuple[str, str], set[str]] = defaultdict(set)
    for voter in voters:
        normalized = getattr(voter, "house_number_normalized", None)
        raw = getattr(voter, "house_number_raw", None)
        if normalized and raw:
            raw_by_normalized[(getattr(voter, "section_type", "base"), normalized)].add(raw)
    for (section, normalized), variants in raw_by_normalized.items():
        if len(variants) > 1:
            anomalies.append(Anomaly(job_id=job_id, category="normalization collision", field_name="house", raw_value=" | ".join(sorted(variants)), normalized_value=normalized, observation=f"Different printed houses merge in section {section}; grouping is disclosed", disposition="DISCLOSED"))
    for voter in voters:
        if getattr(voter, "needs_review", False):
            anomalies.append(Anomaly(job_id=job_id, category="OCR uncertainty", page_number=voter.page_number, serials=voter.serial_number, observation=voter.review_reason or "Record requires review"))
    printed_total = getattr(contract, "net_total", None) if contract else None
    if printed_total is not None and printed_total != len(voters):
        anomalies.append(Anomaly(job_id=job_id, category="summary mismatch", raw_value=str(printed_total), normalized_value=str(len(voters)), observation=f"Printed total differs from manifested voters by {len(voters) - printed_total}"))
    return anomalies
