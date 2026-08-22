import json
import gc
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
from threading import Lock
from time import perf_counter
from datetime import UTC, datetime
import logging
import cv2
import numpy as np
from sqlalchemy import delete, select
from app.config import get_settings
from app.database import SessionLocal
from app.models import Anomaly, Card, Job, JobStatus, Page, Voter
from app.services.card_detector import detect_voter_cards, draw_detection_preview, layout_matches
from app.services.coverage_service import build_anomalies, update_page_coverage
from app.services.normalization import normalize_voter
from app.services.ocr_service import ocr_device, ocr_runtime_metrics, recognize_card_bytes, serialize_segments
from app.services.runtime_monitor import ResourceLimitError, enforce_memory_limit, log_memory, memory_snapshot
from app.services.pdf_service import inspect_pdf, render_page_images
from app.services.page_classifier import calibration_metadata, classify_page
from app.services.validation import apply_serial_validation, validate_voter
from app.services.template_engine import DocumentTemplate, complete_detected_grid, coverage_metrics, slots_from_template
from app.services.voter_parser import parse_voter_card
from app.utils.hindi import normalize_digits
import re

logger = logging.getLogger(__name__)

_ocr_pool: ProcessPoolExecutor | None = None
_ocr_pool_lock = Lock()


def _get_ocr_pool() -> ProcessPoolExecutor:
    global _ocr_pool
    with _ocr_pool_lock:
        if _ocr_pool is None:
            settings = get_settings()
            import os
            os.environ.setdefault("OCR_CPU_THREADS", str(settings.ocr_cpu_threads))
            os.environ.setdefault("OCR_BATCH_SIZE", str(settings.ocr_batch_size))
            workers = 1 if ocr_device().startswith("gpu") else max(1, settings.ocr_workers)
            _ocr_pool = ProcessPoolExecutor(max_workers=workers)
        return _ocr_pool


def shutdown_fast_ocr_pool() -> None:
    global _ocr_pool
    with _ocr_pool_lock:
        if _ocr_pool is not None:
            _ocr_pool.shutdown(wait=False, cancel_futures=False)
            _ocr_pool = None


def _recognize_page_cards(encoded_cards: list[bytes], language: str, progress_callback=None) -> list[list]:
    """Recognize balanced card chunks concurrently on reliable CPU kernels."""
    if not encoded_cards:
        return []
    configured = 1 if ocr_device().startswith("gpu") else get_settings().ocr_workers
    if configured == 1:
        batch_size = max(1, get_settings().ocr_batch_size)
        results = []
        total = (len(encoded_cards) + batch_size - 1) // batch_size
        for offset in range(0, len(encoded_cards), batch_size):
            results.extend(recognize_card_bytes(encoded_cards[offset:offset + batch_size], language))
            if progress_callback:
                progress_callback(offset // batch_size + 1, total)
        return results
    worker_count = min(configured, len(encoded_cards))
    chunks = [encoded_cards[index::worker_count] for index in range(worker_count)]
    future_indexes = {
        _get_ocr_pool().submit(recognize_card_bytes, chunk, language): index
        for index, chunk in enumerate(chunks)
    }
    results: list[list[list] | None] = [None] * worker_count
    for completed, future in enumerate(as_completed(future_indexes), 1):
        chunk_index = future_indexes[future]
        try:
            results[chunk_index] = future.result()
        except Exception:
            # Preserve every expected slot. A worker/chunk failure becomes
            # explicit OCR_FAILED manifests, never missing voters.
            logger.exception("OCR worker chunk %d failed; preserving %d OCR_FAILED slots", chunk_index, len(chunks[chunk_index]))
            results[chunk_index] = [[] for _ in chunks[chunk_index]]
        if progress_callback:
            progress_callback(completed, worker_count)
    # Chunks are strided; restore the original row-major card ordering.
    output: list[list] = []
    for card_index in range(len(encoded_cards)):
        chunk_index = card_index % worker_count
        within_chunk = card_index // worker_count
        output.append(results[chunk_index][within_chunk])  # type: ignore[index]
    return output


def _serial_sequence_is_reliable(parsed_cards: list[dict]) -> bool:
    """Avoid a redundant serial-only OCR pass only for a strong page sequence."""
    numbers: list[int] = []
    for parsed in parsed_cards:
        raw = parsed.get("serial_number")
        confidence = parsed.get("confidences", {}).get("serial_number", 0.0)
        if raw is None or not str(raw).isdigit() or confidence < 0.80:
            return False
        numbers.append(int(raw))
    return bool(numbers) and len(set(numbers)) == len(numbers) and all(right == left + 1 for left, right in zip(numbers, numbers[1:]))


def _heartbeat(job: Job, stage: str) -> None:
    values = memory_snapshot()
    job.last_heartbeat = datetime.now(UTC).replace(tzinfo=None)
    job.rss_mb = float(values["rss_mb"])
    job.peak_rss_mb = max(job.peak_rss_mb or 0.0, float(values["peak_rss_mb"]))
    logger.info("JOB %s heartbeat stage=%s page=%s/%s rss=%.1fMB", job.id[:8], stage, job.current_page, job.total_pages, job.rss_mb)

def process_job(job_id: str) -> None:
    settings = get_settings()
    total_started = perf_counter()
    totals = {name: 0.0 for name in ("pdf_rendering", "page_preprocessing", "card_detection", "ocr_inference", "parsing", "database", "image_saving", "validation", "excel_generation")}
    page_timings: list[dict] = []
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        if not job:
            return
        try:
            log_memory("job_start", job_id=job_id)
            stage = perf_counter()
            db.execute(delete(Voter).where(Voter.job_id == job_id))
            db.execute(delete(Page).where(Page.job_id == job_id))
            db.execute(delete(Anomaly).where(Anomaly.job_id == job_id))
            job.status = JobStatus.rendering; job.phase = "rendering"
            job.pages_processed = job.cards_detected = job.voters_extracted = job.needs_review_count = 0
            job.error_message = None; job.current_page = 0; job.progress_percent = 0; job.timing_json = "{}"
            _heartbeat(job, "job_start"); db.commit(); totals["database"] += perf_counter() - stage

            root = settings.job_dir / job_id
            cards_dir = root / "cards"
            cards_dir.mkdir(parents=True, exist_ok=True)
            enforce_memory_limit("before_pdf_open", job_id=job_id)
            job.total_pages = inspect_pdf(Path(job.stored_pdf_path))
            log_memory("after_pdf_open", job_id=job_id)
            db.commit()
            layout_template: DocumentTemplate | None = None
            renderer = iter(render_page_images(Path(job.stored_pdf_path), settings.pdf_render_dpi))
            while True:
                page_stats = {name: 0.0 for name in totals}
                stage = perf_counter()
                try:
                    enforce_memory_limit("before_page_render", job_id=job_id)
                    page_no, image = next(renderer)
                except StopIteration:
                    break
                enforce_memory_limit("after_page_render", job_id=job_id)
                page_stats["pdf_rendering"] = perf_counter() - stage
                job.status = JobStatus.detecting; job.phase = "detecting"; job.current_page = page_no

                stage = perf_counter()
                boxes = []
                projected_boxes = slots_from_template(layout_template, image.shape) if settings.reuse_layout and layout_template else []
                layout_source = "contours"
                detected = detect_voter_cards(image)
                if detected:
                    boxes, detected_template = complete_detected_grid(image.shape, detected)
                    if detected_template is not None and (layout_template is None or len(slots_from_template(detected_template, image.shape)) > len(projected_boxes)):
                        layout_template = detected_template
                    if detected_template is not None:
                        layout_source = "completed-contours"
                elif projected_boxes and 1 < page_no < job.total_pages:
                    if layout_matches(image, projected_boxes):
                        boxes = projected_boxes
                        layout_source = "validated-template"
                    else:
                        partial = detect_voter_cards(image, minimum_rows=1)
                        if partial:
                            # Short final rows/pages legitimately contain one or two
                            # voters. Strong local rectangles beat a full-page template.
                            boxes = partial
                            layout_source = "partial-contours"
                        else:
                            # A learned grid is stronger evidence than faint/broken
                            # borders. Preserve its slots and flag unreadable cells.
                            boxes = projected_boxes
                            layout_source = "unverified-template-fallback"
                page_stats["card_detection"] = perf_counter() - stage

                classification, section_type, classification_confidence = classify_page(page_no, job.total_pages, boxes)
                grid = coverage_metrics(boxes)
                preview_path = root / f"detected_page_{page_no:04d}.jpg"
                keep_debug = settings.debug_ocr or settings.save_debug_images
                if boxes and keep_debug:
                    stage = perf_counter(); draw_detection_preview(image, boxes, preview_path)
                    page_stats["image_saving"] += perf_counter() - stage
                page_record = Page(
                    job_id=job_id, page_number=page_no, classification=classification, section_type=section_type,
                    rendered_image_path=None, detection_preview_path=str(preview_path) if boxes and keep_debug else None,
                    calibration_json=json.dumps({**json.loads(calibration_metadata(image.shape, boxes)), "layout_source": layout_source}), card_count=len(boxes),
                    classification_confidence=classification_confidence,
                    rows_detected=grid["rows_detected"], columns_detected=grid["columns_detected"],
                    expected_slots=grid["expected_slots"], structural_status="EXPECTED" if boxes else "NO_SLOTS",
                )
                stage = perf_counter(); db.add(page_record); db.flush(); page_stats["database"] += perf_counter() - stage
                job.status = JobStatus.ocr; job.phase = "ocr"

                stage = perf_counter()
                log_memory("before_preprocessing", job_id=job_id)
                prepared_cards = []
                card_records = []
                encoded_cards: list[bytes] = []
                for card_index, box in enumerate(boxes, 1):
                    crop = image[box.y:box.y + box.height, box.x:box.x + box.width]
                    # Lossless, in-memory transfer protects compact EPIC digits
                    # without writing intermediate card files to disk.
                    ok, encoded = cv2.imencode(".png", crop, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                    if not ok:
                        raise RuntimeError(f"Could not encode voter card {page_no}/{card_index}")
                    card_record = Card(
                        job_id=job_id, page_id=page_record.id, page_number=page_no, card_index=card_index,
                        row_index=(card_index - 1) // 3, column_index=(card_index - 1) % 3, crop_path="",
                        preprocessed_path=None,
                        bbox_json=json.dumps({"x": box.x, "y": box.y, "width": box.width, "height": box.height}),
                        detection_confidence=classification_confidence, structural_status="EXPECTED_SLOT",
                    )
                    encoded_bytes = encoded.tobytes()
                    prepared_cards.append((card_index, encoded_bytes, card_record))
                    card_records.append(card_record); encoded_cards.append(encoded_bytes)
                    del crop, encoded
                page_stats["page_preprocessing"] = perf_counter() - stage
                log_memory("after_preprocessing", job_id=job_id)
                stage = perf_counter(); db.add_all(card_records); db.flush(); page_stats["database"] += perf_counter() - stage

                job.progress_percent = round(100 * ((page_no - 1) + 0.15) / job.total_pages, 2)
                db.commit()
                def update_ocr_progress(completed: int, total: int) -> None:
                    job.progress_percent = round(100 * ((page_no - 1) + 0.15 + 0.55 * completed / total) / job.total_pages, 2)
                    _heartbeat(job, "ocr_inference")
                    db.commit()

                stage = perf_counter()
                segment_batches = _recognize_page_cards(encoded_cards, settings.ocr_language, update_ocr_progress)
                page_stats["ocr_inference"] = perf_counter() - stage
                stage = perf_counter()
                parsed_batches = [parse_voter_card(segments) for segments in segment_batches]
                targeted_retry_records = sum(any(getattr(segment, "retry_attempted", False) for segment in segments) for segments in segment_batches)
                voters_for_page = []
                for (card_index, encoded_bytes, card_record), segments, parsed in zip(prepared_cards, segment_batches, parsed_batches, strict=True):
                    if segments:
                        match = re.search(r"\d{1,5}", normalize_digits(segments[0].text))
                        if match and segments[0].confidence >= 0.55:
                            parsed["serial_number"] = match.group()
                            parsed.setdefault("serial_raw", segments[0].text)
                            parsed.setdefault("confidences", {})["serial_number"] = segments[0].confidence
                    threshold = settings.ocr_review_threshold if job.processing_mode == "verified" else min(0.70, settings.ocr_review_threshold)
                    checked = validate_voter(normalize_voter(parsed), threshold)
                    meaningful = any(checked.get(field) not in (None, "") for field in ("serial_number", "name", "house_number_normalized", "age", "gender", "epic_number"))
                    structural_status = "PARSED" if meaningful else "OCR_FAILED"
                    if structural_status == "OCR_FAILED":
                        checked["needs_review"] = True
                        checked["review_reason"] = "; ".join(filter(None, [checked.get("review_reason"), "Expected voter slot produced no usable OCR"]))
                    checked["structural_confidence"] = classification_confidence
                    checked["overall_confidence"] = round(checked.get("overall_confidence", 0.0) * 0.9 + classification_confidence * 0.1, 6)
                    original = {key: value for key, value in parsed.items() if key != "confidences"}
                    card_path = None
                    if checked["needs_review"] or keep_debug:
                        save_started = perf_counter()
                        target = cards_dir / f"p{page_no:04d}_c{card_index:03d}.jpg"
                        review_crop = cv2.imdecode(np.frombuffer(encoded_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
                        cv2.imwrite(str(target), review_crop, [cv2.IMWRITE_JPEG_QUALITY, 94])
                        del review_crop
                        card_path = str(target); card_record.crop_path = card_path
                        page_stats["image_saving"] += perf_counter() - save_started
                    voter = Voter(
                        job_id=job_id, card_id=card_record.id, page_number=page_no, card_index=card_index,
                        row_number=(card_index - 1) // 3 + 1, column_number=(card_index - 1) % 3 + 1,
                        section_type=section_type, card_image_path=card_path,
                        raw_ocr_text="\n".join(s.text for s in segments),
                        raw_ocr_json=json.dumps(serialize_segments(segments), ensure_ascii=False),
                        original_fields_json=json.dumps(original, ensure_ascii=False),
                        field_confidences_json=json.dumps(parsed.get("confidences", {}), ensure_ascii=False),
                        normalization_flags_json=json.dumps(checked.get("house_normalization_flags", []), ensure_ascii=False),
                        structural_status=structural_status,
                        review_status="REVIEW_REQUIRED" if checked["needs_review"] else "AUTO_ACCEPTED",
                    )
                    for field in ("serial_number", "serial_raw", "epic_number", "epic_raw", "name", "name_raw", "relative_name", "relative_raw", "relationship_type", "relationship_raw", "house_number_raw", "house_number_normalized", "age", "age_raw", "gender", "gender_raw", "serial_confidence", "name_confidence", "relative_confidence", "house_confidence", "age_confidence", "gender_confidence", "epic_confidence", "structural_confidence", "overall_confidence", "needs_review", "review_reason"):
                        setattr(voter, field, checked.get(field))
                    voters_for_page.append(voter)
                page_stats["parsing"] = perf_counter() - stage

                stage = perf_counter()
                db.add_all(voters_for_page)
                suspicious_layout = layout_source == "unverified-template-fallback" or any(v.structural_status == "OCR_FAILED" for v in voters_for_page)
                if boxes and (keep_debug or suspicious_layout):
                    save_started = perf_counter()
                    draw_detection_preview(image, boxes, preview_path,
                                           [v.serial_number for v in voters_for_page],
                                           [v.structural_status for v in voters_for_page])
                    page_record.detection_preview_path = str(preview_path)
                    page_stats["image_saving"] += perf_counter() - save_started
                job.cards_detected += len(voters_for_page); job.voters_extracted += len(voters_for_page)
                job.needs_review_count += sum(bool(v.needs_review) for v in voters_for_page)
                job.pages_processed = page_no; job.progress_percent = round(100 * page_no / job.total_pages, 2)
                _heartbeat(job, "page_result_saved"); db.commit(); page_stats["database"] += perf_counter() - stage
                log_memory("after_page_result_saved", job_id=job_id)
                for key, value in page_stats.items(): totals[key] += value
                page_timings.append({"page": page_no, "cards": len(boxes), "targeted_retry_records": targeted_retry_records, **{key: round(value, 4) for key, value in page_stats.items() if value}})
                del image, prepared_cards, card_records, encoded_cards, segment_batches, parsed_batches, voters_for_page
                gc.collect()
                cleanup = log_memory("after_page_cleanup", job_id=job_id)
                job.rss_mb = float(cleanup["rss_mb"]); job.peak_rss_mb = max(job.peak_rss_mb or 0.0, float(cleanup["peak_rss_mb"]))
                job.last_heartbeat = datetime.now(UTC).replace(tzinfo=None); db.commit()

            stage = perf_counter()
            voters = list(db.scalars(select(Voter).where(Voter.job_id == job_id).order_by(Voter.page_number, Voter.card_index)))
            pages = list(db.scalars(select(Page).where(Page.job_id == job_id).order_by(Page.page_number)))
            if job.processing_mode == "verified":
                apply_serial_validation(voters)
            update_page_coverage(pages, voters)
            anomalies = build_anomalies(job_id, pages, voters, job.contract)
            db.add_all(anomalies)
            if not voters:
                raise RuntimeError("No voter cards were detected. Enable DEBUG_OCR to inspect detection previews.")
            job.status = JobStatus.validating; job.phase = "validating"
            job.needs_review_count = sum(bool(v.needs_review) for v in voters)
            page_validation = perf_counter() - stage; totals["validation"] += page_validation
            blocking_anomalies = sum(anomaly.disposition == "REVIEW_REQUIRED" for anomaly in anomalies)
            job.status = JobStatus.review_required if job.needs_review_count or blocking_anomalies else JobStatus.verified
            job.phase = "review_required" if job.status == JobStatus.review_required else "verified"; job.progress_percent = 100
            total_seconds = perf_counter() - total_started
            job.timing_json = json.dumps({
                "stages_seconds": {key: round(value, 4) for key, value in totals.items()},
                "total_seconds": round(total_seconds, 4),
                "seconds_per_page": round(total_seconds / max(1, job.total_pages), 4),
                "seconds_per_card": round(total_seconds / max(1, len(voters)), 4),
                "cards_per_second": round(len(voters) / max(total_seconds, 0.001), 4),
                "ocr_model_initialization_count": ocr_runtime_metrics()["ocr_model_initialization_count"],
                "ocr_model_rss_increase_mb": ocr_runtime_metrics()["ocr_model_rss_increase_mb"],
                "peak_rss_mb": job.peak_rss_mb,
                "targeted_retry_records": sum(entry.get("targeted_retry_records", 0) for entry in page_timings),
                "device": ocr_device(), "dpi": settings.pdf_render_dpi, "mode": job.processing_mode, "pages": page_timings,
            })
            _heartbeat(job, "job_completed"); db.commit(); log_memory("job_completed", job_id=job_id)
        except ResourceLimitError as exc:
            db.rollback(); job = db.get(Job, job_id)
            if job:
                job.status = JobStatus.failed_resource_limit; job.phase = "failed_resource_limit"; job.error_message = str(exc)[:1000]
                _heartbeat(job, exc.stage)
                job.timing_json = json.dumps({"stages_seconds": totals, "total_seconds": round(perf_counter() - total_started, 4), "failed": True, "resource_limit": True, "stage": exc.stage})
                db.commit()
            logger.exception("JOB %s FAILED_RESOURCE_LIMIT stage=%s", job_id[:8], exc.stage)
            log_memory("job_failed_resource_limit", job_id=job_id)
        except Exception as exc:
            db.rollback(); job = db.get(Job, job_id)
            if job:
                job.status = JobStatus.failed; job.phase = "failed"; job.error_message = str(exc)[:1000]
                _heartbeat(job, "job_failed")
                job.timing_json = json.dumps({"stages_seconds": totals, "total_seconds": round(perf_counter() - total_started, 4), "failed": True})
                db.commit()
            logger.exception("JOB %s failed", job_id[:8])
            log_memory("job_failed", job_id=job_id)
        finally:
            gc.collect()
