"""Auditable house-centric Excel output with validation and anomaly disclosure."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.services.contract_service import extracted_counts
from app.services.coverage_service import analyze_coverage
from app.services.household_service import group_households

GENDER_HI = {"M": "पुरुष", "F": "महिला", "O": "अन्य", "U": "अज्ञात"}
RELATION_HI = {"father": "पिता", "husband": "पति", "mother": "माता", "other": "अन्य"}


def _finish(ws) -> None:
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for cell in ws[1]: cell.font = Font(name="Nirmala UI", bold=True)
    for row in ws.iter_rows(min_row=2):
        for cell in row: cell.font = Font(name="Nirmala UI")
    for column in ws.columns:
        width = min(60, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
        ws.column_dimensions[get_column_letter(column[0].column)].width = width


def _difference(extracted: int, printed: int | None) -> int | None:
    return extracted - printed if printed is not None else None


def generate_excel(job_id: str, voters: list[Any], path: Path, contract: Any | None = None,
                   revisions: list[Any] | None = None, anomalies: list[Any] | None = None,
                   pages: list[Any] | None = None) -> Path:
    households = group_households(voters)
    anomaly_rows = list(anomalies or [])
    page_rows = list(pages or [])
    coverage = analyze_coverage(page_rows, voters)
    extracted = extracted_counts(voters)

    wb = Workbook()
    summary = wb.active; summary.title = "House Summary"
    summary_headers = ["House Number", "First Voter (Serial)", "Name of First Voter", "Age of First Voter", "Total Voters in House", "Serials Covered", "Section", "Printed House Variants"]
    summary.append(summary_headers)
    for house in households:
        summary.append([house.house_number, house.primary_voter_serial, house.primary_voter, house.primary_voter_age, house.total_voters, house.serials_covered, house.section_type, " | ".join(house.raw_variants)])
    for row in range(2, summary.max_row + 1):
        summary.cell(row, 1).number_format = "@"; summary.cell(row, 2).number_format = "@"

    validation = wb.create_sheet("Validation")
    validation.append(["Metric", "Printed", "Extracted", "Difference", "Status"])
    metrics = [
        ("Male", getattr(contract, "net_m", None) if contract else None, extracted["net_m"]),
        ("Female", getattr(contract, "net_f", None) if contract else None, extracted["net_f"]),
        ("Other", getattr(contract, "net_t", None) if contract else None, extracted["net_t"]),
        ("Total", getattr(contract, "net_total", None) if contract else None, extracted["net_total"]),
    ]
    for metric, printed, actual in metrics:
        difference = _difference(actual, printed)
        validation.append([metric, printed, actual, difference, "NOT AVAILABLE" if printed is None else "PASS" if difference == 0 else "MISMATCH"])
    house_formula = f"=SUM('House Summary'!E2:E{max(2, summary.max_row)})"
    validation.append(["House Summary Total", None, house_formula, None, "FORMULA"])
    validation.append(["Expected Card Slots", None, coverage.expected_slots, None, "STRUCTURAL"])
    validation.append(["Accounted Card Slots", None, coverage.accounted_slots, coverage.accounted_slots - coverage.expected_slots, "PASS" if coverage.coverage_percent == 100 else "MISMATCH"])
    validation.append(["Coverage %", 100, coverage.coverage_percent, coverage.coverage_percent - 100, "PASS" if coverage.coverage_percent == 100 else "MISMATCH"])
    validation.append(["Missing Serial Candidates", None, len(coverage.missing_serial_candidates), None, ", ".join(coverage.missing_serial_candidates) or "NONE"])
    validation.append(["Duplicate Serial Candidates", None, len(coverage.duplicate_serial_candidates), None, ", ".join(coverage.duplicate_serial_candidates) or "NONE"])
    validation.append(["OCR Failed Slots", 0, coverage.ocr_failed_slots, coverage.ocr_failed_slots, "PASS" if not coverage.ocr_failed_slots else "REVIEW_REQUIRED"])
    unresolved = sum(bool(getattr(voter, "needs_review", False)) for voter in voters)
    blocking = sum(getattr(anomaly, "disposition", "") == "REVIEW_REQUIRED" for anomaly in anomaly_rows)
    validation.append(["Unresolved Fields / Records", 0, unresolved, unresolved, "PASS" if not unresolved else "REVIEW_REQUIRED"])
    validation.append(["Final Status", None, "VERIFIED" if not unresolved and not blocking and coverage.coverage_percent == 100 else "REVIEW_REQUIRED", None, "FINAL"])

    notes = wb.create_sheet("Anomalies & Notes")
    notes_headers = ["#", "Category", "Page", "Serial(s)", "House / Field", "Raw Value", "Normalized / Corrected Value", "Observation", "Disposition"]
    notes.append(notes_headers); number = 0
    for anomaly in anomaly_rows:
        number += 1
        notes.append([number, anomaly.category, anomaly.page_number, anomaly.serials, anomaly.field_name, anomaly.raw_value, anomaly.normalized_value, anomaly.observation, anomaly.disposition])
    for voter in voters:
        try: flags = json.loads(getattr(voter, "normalization_flags_json", "[]") or "[]")
        except ValueError: flags = []
        for flag in flags:
            if flag == "unchanged-house": continue
            number += 1
            notes.append([number, "house normalization", voter.page_number, voter.serial_number, "house", voter.house_number_raw, voter.house_number_normalized, flag, "DISCLOSED"])
    by_voter = {getattr(voter, "id", None): voter for voter in voters}
    for revision in list(revisions or []):
        voter = by_voter.get(revision.voter_id); number += 1
        notes.append([number, "manual correction", getattr(voter, "page_number", None), getattr(voter, "serial_number", None), revision.field_name, revision.old_value, revision.new_value, revision.reason, "VERIFIED" if getattr(voter, "is_reviewed", False) else "PENDING"])
    if notes.max_row == 1:
        notes.append([1, "none", None, None, None, None, None, "No anomalies recorded", "CLEAR"])

    raw = wb.create_sheet("Raw Voters")
    raw_headers = ["Page", "Slot", "Row", "Column", "Serial Raw", "Serial", "Name Raw", "Name", "Relative Raw", "Relative", "Relationship Raw", "Relationship", "House Raw", "House Normalized", "Age Raw", "Age", "Gender Raw", "Gender", "EPIC Raw", "EPIC", "Confidence", "Structural Status", "Review Status", "Review Reason"]
    raw.append(raw_headers)
    for voter in sorted(voters, key=lambda item: (item.page_number, item.card_index)):
        raw.append([voter.page_number, voter.card_index, getattr(voter, "row_number", None), getattr(voter, "column_number", None), getattr(voter, "serial_raw", None), voter.serial_number, getattr(voter, "name_raw", None), voter.name, getattr(voter, "relative_raw", None), voter.relative_name, getattr(voter, "relationship_raw", None), RELATION_HI.get(voter.relationship_type, voter.relationship_type), voter.house_number_raw, voter.house_number_normalized, getattr(voter, "age_raw", None), voter.age, getattr(voter, "gender_raw", None), GENDER_HI.get(voter.gender, voter.gender), getattr(voter, "epic_raw", None), voter.epic_number, voter.overall_confidence, getattr(voter, "structural_status", None), getattr(voter, "review_status", None), voter.review_reason])
    for row in range(2, raw.max_row + 1):
        for column in (5, 6, 13, 14, 19, 20): raw.cell(row, column).number_format = "@"

    for worksheet in wb.worksheets: _finish(worksheet)
    path.parent.mkdir(parents=True, exist_ok=True); wb.save(path)
    _verify_workbook(path, len(voters), len(households), summary_headers, raw_headers)
    return path


def _verify_workbook(path: Path, voter_count: int, household_count: int, summary_headers: list[str], raw_headers: list[str]) -> None:
    workbook = load_workbook(path, read_only=False, data_only=False)
    expected = ["House Summary", "Validation", "Anomalies & Notes", "Raw Voters"]
    if workbook.sheetnames != expected: raise ValueError(f"Workbook sheet mismatch: {workbook.sheetnames}")
    if [cell.value for cell in workbook["House Summary"][1]] != summary_headers: raise ValueError("House Summary headers failed verification")
    if [cell.value for cell in workbook["Raw Voters"][1]] != raw_headers: raise ValueError("Raw Voters headers failed verification")
    if workbook["Raw Voters"].max_row - 1 != voter_count: raise ValueError("Raw Voters row count failed verification")
    if workbook["House Summary"].max_row - 1 != household_count: raise ValueError("House Summary row count failed verification")
    for name in expected:
        if not workbook[name].auto_filter.ref or workbook[name].freeze_panes != "A2": raise ValueError(f"Formatting verification failed for {name}")
