#!/usr/bin/env python
"""Run the production pipeline and print a reproducible stage benchmark."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.models import Job, JobStatus, Voter
from app.services.excel_service import generate_excel
from app.services.coverage_service import analyze_coverage
from app.services.processing_service import process_job, shutdown_fast_ocr_pool


FIELDS = ("serial_number", "name", "relative_name", "house_number_normalized", "age", "gender", "epic_number")


def accuracy(rows: list[Voter], ground_truth: Path | None) -> dict:
    if not ground_truth:
        return {"status": "not measured; pass --ground-truth with manually verified JSON"}
    expected = json.loads(ground_truth.read_text(encoding="utf-8"))
    actual = {(row.page_number, row.card_index): row for row in rows}
    report = {}
    for field in FIELDS:
        checked = correct = 0
        for item in expected:
            if field not in item:
                continue
            checked += 1
            row = actual.get((item["page_number"], item["card_index"]))
            correct += bool(row and str(getattr(row, field)) == str(item[field]))
        mismatches = []
        for item in expected:
            if field not in item:
                continue
            row = actual.get((item["page_number"], item["card_index"]))
            actual_value = getattr(row, field) if row else None
            if str(actual_value) != str(item[field]):
                mismatches.append({"page": item["page_number"], "card": item["card_index"], "expected": item[field], "actual": actual_value})
        report[field] = {"correct": correct, "checked": checked, "accuracy_percent": round(100 * correct / checked, 2) if checked else None, "mismatches": mismatches}
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--ground-truth", type=Path)
    parser.add_argument("--mode", choices=("fast", "verified"), default="verified")
    args = parser.parse_args()
    if not args.pdf.is_file():
        raise SystemExit(f"PDF not found: {args.pdf}")
    init_db()
    settings = get_settings()
    job_id = f"benchmark-{uuid4()}"
    export_path = settings.export_dir / f"{job_id}.xlsx"
    job_root = (settings.job_dir / job_id).resolve()
    try:
        with SessionLocal() as db:
            db.add(Job(id=job_id, original_filename=args.pdf.name, stored_pdf_path=str(args.pdf.resolve()), status=JobStatus.uploaded, processing_mode=args.mode))
            db.commit()
        process_job(job_id)
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            rows = sorted(job.voters, key=lambda row: (row.page_number, row.card_index))
            pages = list(job.pages)
            coverage = analyze_coverage(pages, rows)
            report = json.loads(job.timing_json or "{}")
            page_details = report.pop("pages", [])
            excel_started = time.perf_counter()
            generate_excel(job_id, rows, export_path, job.contract, list(job.audit_revisions), list(job.anomalies), list(job.pages))
            excel_seconds = time.perf_counter() - excel_started
            report.setdefault("stages_seconds", {})["excel_generation"] = round(excel_seconds, 4)
            report["pages"] = job.total_pages
            report["voter_pages"] = sum(page.classification == "voter" for page in pages)
            report["non_voter_pages"] = sum(page.classification != "voter" for page in pages)
            report["expected_slots"] = coverage.expected_slots
            report["accounted_slots"] = coverage.accounted_slots
            report["ocr_failed_slots"] = coverage.ocr_failed_slots
            report["coverage_percent"] = coverage.coverage_percent
            report["page_timings"] = page_details
            report["voters_detected"] = len(rows)
            report["high_confidence"] = sum(not row.needs_review for row in rows)
            report["needs_review"] = sum(bool(row.needs_review) for row in rows)
            report["manual_review_records"] = report["needs_review"]
            report.setdefault("targeted_retry_records", 0)
            report["review_percent"] = round(100 * report["needs_review"] / max(1, len(rows)), 2)
            report["accuracy"] = accuracy(rows, args.ground_truth)
            report["status"] = job.status.value
            print(json.dumps(report, ensure_ascii=False, indent=2))
            db.delete(job); db.commit()
    finally:
        shutdown_fast_ocr_pool()
        export_path.unlink(missing_ok=True)
        if job_root.is_relative_to(settings.job_dir.resolve()) and job_root.name == job_id:
            shutil.rmtree(job_root, ignore_errors=True)


if __name__ == "__main__":
    main()
