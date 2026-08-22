#!/usr/bin/env python
"""Run production extraction and report structural coverage separately from OCR accuracy."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.models import Job, JobStatus
from app.services.coverage_service import analyze_coverage
from app.services.processing_service import process_job, shutdown_fast_ocr_pool


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--mode", choices=("fast", "verified"), default="verified")
    args = parser.parse_args()
    if not args.pdf.is_file():
        raise SystemExit(f"PDF not found: {args.pdf}")
    init_db(); settings = get_settings(); job_id = f"coverage-{uuid4()}"
    job_root = (settings.job_dir / job_id).resolve()
    try:
        with SessionLocal() as db:
            db.add(Job(id=job_id, original_filename=args.pdf.name, stored_pdf_path=str(args.pdf.resolve()), status=JobStatus.uploaded, processing_mode=args.mode)); db.commit()
        process_job(job_id)
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if not job or job.status == JobStatus.failed:
                raise SystemExit(f"Coverage run failed: {getattr(job, 'error_message', 'job missing')}")
            voters = sorted(job.voters, key=lambda row: (row.page_number, row.card_index))
            report = analyze_coverage(job.pages, voters)
            numeric = [int(row.serial_number) for row in voters if row.serial_number and str(row.serial_number).isdigit()]
            payload = {
                "first_voter_found": bool(numeric and min(numeric) == 1),
                "last_voter_found": bool(voters and voters[-1].serial_number),
                "expected_card_slots": report.expected_slots,
                "accounted_card_slots": report.accounted_slots,
                "ocr_failed_card_slots": report.ocr_failed_slots,
                "missing_card_positions": list(report.missing_positions),
                "missing_serial_candidates": list(report.missing_serial_candidates),
                "duplicate_serial_candidates": list(report.duplicate_serial_candidates),
                "coverage_percent": report.coverage_percent,
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            db.delete(job); db.commit()
    finally:
        shutdown_fast_ocr_pool()
        if job_root.is_relative_to(settings.job_dir.resolve()) and job_root.name == job_id:
            shutil.rmtree(job_root, ignore_errors=True)


if __name__ == "__main__":
    main()
