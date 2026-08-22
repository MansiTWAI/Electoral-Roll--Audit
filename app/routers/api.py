from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.database import get_db
from app.models import Anomaly, AuditRevision, Contract, Job, JobStatus, Page, Voter
from app.schemas import ContractUpdate, PageOverride, VoterUpdate
from app.services.excel_service import generate_excel
from app.services.household_service import group_households
from app.services.normalization import normalize_epic, normalize_house_number
from app.services.normalization import normalize_house_number_detailed
from app.services.contract_service import compare_contract, validate_contract_values
from app.services.pdf_service import PDFValidationError, inspect_pdf
from app.services.worker import is_running, submit_job, worker_diagnostics
from app.services.ocr_service import get_ocr_adapter, ocr_runtime_metrics
from app.services.runtime_monitor import log_memory, memory_snapshot
from app.services.validation import validate_voter
from app.services.coverage_service import analyze_coverage
from app.utils.files import remove_job_files, safe_filename

router = APIRouter(prefix="/api")

@router.get("/ocr/health")
def ocr_health(): return get_ocr_adapter(get_settings().ocr_language).health()

def voter_json(v: Voter) -> dict:
    return {c.name: getattr(v, c.name) for c in v.__table__.columns if c.name not in {"raw_ocr_json","original_fields_json"}}

@router.post("/upload", status_code=202)
async def upload(file: UploadFile = File(...), mode: str = Form("verified"), force: bool = Form(False), db: Session = Depends(get_db)):
    settings = get_settings()
    log_memory("upload_received")
    mode = mode.strip().lower()
    if mode not in {"fast", "verified"}: raise HTTPException(400, "Mode must be fast or verified")
    if file.content_type not in {"application/pdf","application/x-pdf"} or not file.filename.lower().endswith(".pdf"): raise HTTPException(400, "Only PDF files are accepted")
    job_id = str(uuid4()); upload_root = settings.upload_dir / job_id; upload_root.mkdir(parents=True, exist_ok=False)
    path = upload_root / safe_filename(file.filename); size = 0
    import hashlib
    digest = hashlib.sha256()
    with path.open("wb") as target:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > settings.max_upload_mb * 1024 * 1024: target.close(); path.unlink(missing_ok=True); raise HTTPException(413, "File exceeds configured upload limit")
            target.write(chunk); digest.update(chunk)
    try: pages = inspect_pdf(path)
    except PDFValidationError as exc: path.unlink(missing_ok=True); raise HTTPException(400, str(exc)) from exc
    if pages > settings.max_pdf_pages: path.unlink(missing_ok=True); raise HTTPException(400, f"PDF exceeds {settings.max_pdf_pages} page limit")
    sha256 = digest.hexdigest()
    existing = db.scalar(select(Job).where(Job.sha256 == sha256).order_by(Job.created_at.desc()))
    if existing and not force:
        path.unlink(missing_ok=True)
        if upload_root.exists() and not any(upload_root.iterdir()):
            upload_root.rmdir()
        raise HTTPException(409, {
            "message": "This PDF has already been scanned.",
            "job_id": existing.id,
            "status": existing.status.value if hasattr(existing.status, "value") else str(existing.status),
            "result_url": f"/jobs/{existing.id}",
            "processing_url": f"/jobs/{existing.id}/processing",
        })
    job = Job(id=job_id, original_filename=safe_filename(file.filename), stored_pdf_path=str(path), sha256=sha256, total_pages=pages, status=JobStatus.queued, phase="queued", processing_mode=mode); db.add(job); db.commit()
    log_memory("job_created", job_id=job_id)
    if not submit_job(job_id):
        job.status = JobStatus.failed; job.phase = "queue_failed"; job.error_message = "Could not enqueue OCR job"; db.commit()
        raise HTTPException(503, "Could not enqueue OCR job")
    return {"job_id": job_id, "status": "queued", "processing_url": f"/jobs/{job_id}/processing"}

@router.get("/jobs/{job_id}")
def job_status(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    data = {c.name: getattr(job, c.name) for c in job.__table__.columns
            if c.name not in {"stored_pdf_path", "sha256", "timing_json"}}
    import json
    try: data["timing"] = json.loads(job.timing_json or "{}")
    except ValueError: data["timing"] = {}
    data["progress"] = round(job.progress_percent or 0, 1)
    coverage = analyze_coverage(job.pages, job.voters)
    data.update({"expected_slots": coverage.expected_slots, "accounted_slots": coverage.accounted_slots,
                 "ocr_failed_slots": coverage.ocr_failed_slots, "coverage_percent": coverage.coverage_percent})
    return data

@router.get("/jobs/{job_id}/coverage")
def job_coverage(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    summary = analyze_coverage(job.pages, job.voters)
    return {"summary": {**summary.__dict__, "coverage_percent": summary.coverage_percent}, "pages": [{"page_number": p.page_number, "classification": p.classification,
            "expected_slots": p.expected_slots, "accounted_slots": p.accounted_slots,
            "ocr_failed_slots": p.ocr_failed_slots, "coverage_percent": p.coverage_percent,
            "structural_status": p.structural_status} for p in sorted(job.pages, key=lambda item:item.page_number)]}

@router.post("/jobs/{job_id}/retry", status_code=202)
def retry_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    active_statuses = {JobStatus.queued, JobStatus.processing, JobStatus.rendering, JobStatus.detecting, JobStatus.ocr, JobStatus.validating}
    if job.status in active_statuses or is_running(job_id):
        raise HTTPException(409, "Job is already queued or processing")
    job.status = JobStatus.queued; job.phase = "queued"; job.error_message = None; db.commit()
    if not submit_job(job_id): raise HTTPException(409, "Job is already queued or processing")
    return {"job_id": job_id, "status": "queued", "processing_url": f"/jobs/{job_id}/processing"}


@router.get("/system/diagnostics")
def system_diagnostics(x_diagnostics_token: str | None = Header(default=None)):
    settings = get_settings()
    if settings.app_env == "production":
        import secrets
        if not settings.diagnostics_token or not x_diagnostics_token or not secrets.compare_digest(settings.diagnostics_token, x_diagnostics_token):
            raise HTTPException(403, "Diagnostics token required")
    import platform
    from app import __version__
    return {
        **memory_snapshot(),
        **ocr_runtime_metrics(),
        **worker_diagnostics(),
        "python_version": platform.python_version(),
        "app_version": __version__,
    }

@router.get("/jobs/{job_id}/voters")
def voters(job_id: str, q: str | None = None, gender: str | None = None, needs_review: bool | None = None, limit: int = Query(100, le=500), offset: int = 0, db: Session = Depends(get_db)):
    stmt = select(Voter).where(Voter.job_id == job_id)
    if q: stmt = stmt.where(or_(Voter.name.contains(q), Voter.epic_number.contains(q), Voter.house_number_normalized.contains(q)))
    if gender: stmt = stmt.where(Voter.gender == gender)
    if needs_review is not None: stmt = stmt.where(Voter.needs_review == needs_review)
    return [voter_json(v) for v in db.scalars(stmt.offset(offset).limit(limit))]

@router.get("/jobs/{job_id}/houses")
def job_houses(job_id: str, db: Session = Depends(get_db)):
    if not db.get(Job, job_id): raise HTTPException(404, "Job not found")
    rows = list(db.scalars(select(Voter).where(Voter.job_id == job_id)))
    return [{"house_number": h.house_number, "total_voters": h.total_voters, "primary_voter": h.primary_voter, "primary_voter_serial": h.primary_voter_serial, "member_ids": [v.id for v in h.members]} for h in group_households(rows)]

@router.get("/jobs/{job_id}/review")
def review_records(job_id: str, db: Session = Depends(get_db)):
    if not db.get(Job, job_id): raise HTTPException(404, "Job not found")
    return [voter_json(v) for v in db.scalars(select(Voter).where(Voter.job_id == job_id, Voter.needs_review == True).order_by(Voter.page_number, Voter.card_index))]  # noqa: E712

@router.get("/voters/{voter_id}")
def get_voter(voter_id: int, db: Session = Depends(get_db)):
    voter = db.get(Voter, voter_id)
    if not voter: raise HTTPException(404, "Voter not found")
    return voter_json(voter)

@router.put("/voters/{voter_id}")
def update_voter(voter_id: int, payload: VoterUpdate, db: Session = Depends(get_db)):
    voter = db.get(Voter, voter_id)
    if not voter: raise HTTPException(404, "Voter not found")
    updates = payload.model_dump(exclude_unset=True, exclude={"correction_reason"})
    try: source = __import__("json").loads(voter.original_fields_json or "{}")
    except ValueError: source = {}
    for key, value in updates.items():
        old = getattr(voter, key)
        if old != value:
            db.add(AuditRevision(job_id=voter.job_id, voter_id=voter.id, field_name=key, source_value=str(source.get(key)) if source.get(key) is not None else None, old_value=str(old) if old is not None else None, new_value=str(value) if value is not None else None, reason=payload.correction_reason or "Manual correction"))
            setattr(voter, key, value)
    house, _numeric, ambiguous = normalize_house_number_detailed(voter.house_number_raw)
    voter.house_number_normalized = house; voter.epic_number = normalize_epic(voter.epic_number); voter.was_corrected = True
    data = validate_voter({"serial_number": voter.serial_number,"name": voter.name,"house_number_normalized": voter.house_number_normalized,"house_ambiguous":ambiguous,"age": voter.age,"gender": voter.gender,"epic_number": voter.epic_number,"confidences":{"name":1,"house_number":1,"age":1,"epic_number":1}})
    voter.needs_review = data["needs_review"]; voter.review_reason = data["review_reason"]
    db.flush()
    job = db.get(Job, voter.job_id)
    if job: job.needs_review_count = db.scalar(select(func.count(Voter.id)).where(Voter.job_id == voter.job_id, Voter.needs_review == True)) or 0  # noqa: E712
    db.commit(); return voter_json(voter)

@router.get("/jobs/{job_id}/contract")
def get_contract(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    contract = job.contract
    values = {field: getattr(contract, field) for field in ContractUpdate.model_fields} if contract else None
    return {"contract": values, "checks": [check.__dict__ for check in compare_contract(contract, job.voters)]}

@router.put("/jobs/{job_id}/contract")
def save_contract(job_id: str, payload: ContractUpdate, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    values = payload.model_dump(); errors = validate_contract_values(values)
    if errors: raise HTTPException(422, {"message":"Published contract is internally inconsistent", "errors":errors})
    contract = job.contract or Contract(job_id=job_id)
    for key, value in values.items(): setattr(contract, key, value)
    db.add(contract); db.commit(); db.refresh(contract)
    return {"contract": values, "checks": [check.__dict__ for check in compare_contract(contract, job.voters)]}

@router.get("/jobs/{job_id}/pages")
def job_pages(job_id: str, db: Session = Depends(get_db)):
    if not db.get(Job, job_id): raise HTTPException(404, "Job not found")
    return [{"id": page.id,"page_number":page.page_number,"classification":page.classification,"section_type":page.section_type,"card_count":page.card_count,"classification_confidence":page.classification_confidence,"expected_slots":page.expected_slots,"accounted_slots":page.accounted_slots,"ocr_failed_slots":page.ocr_failed_slots,"coverage_percent":page.coverage_percent,"structural_status":page.structural_status,"preview_url":f"/jobs/{job_id}/pages/{page.page_number}/preview" if page.detection_preview_path else None} for page in db.scalars(select(Page).where(Page.job_id == job_id).order_by(Page.page_number))]


@router.put("/jobs/{job_id}/pages/{page_number}")
def override_page(job_id: str, page_number: int, payload: PageOverride, db: Session = Depends(get_db)):
    page = db.scalar(select(Page).where(Page.job_id == job_id, Page.page_number == page_number))
    if not page:
        raise HTTPException(404, "Page not found")
    if payload.classification is not None:
        page.classification = payload.classification
    if payload.section_type is not None:
        page.section_type = payload.section_type
        for card in page.cards:
            if card.voter:
                card.voter.section_type = payload.section_type
                card.voter.is_active = payload.section_type != "deletion"
    if payload.calibration is not None:
        import json
        page.calibration_json = json.dumps(payload.calibration, ensure_ascii=False)
    page.manual_override = True
    db.commit()
    return {
        "page_number": page.page_number,
        "classification": page.classification,
        "section_type": page.section_type,
        "manual_override": page.manual_override,
    }

@router.post("/voters/{voter_id}/verify")
def verify(voter_id: int, db: Session = Depends(get_db)):
    voter = db.get(Voter, voter_id)
    if not voter: raise HTTPException(404, "Voter not found")
    voter.is_reviewed = True; voter.needs_review = False; voter.review_status = "VERIFIED"; db.flush()
    for anomaly in db.scalars(select(Anomaly).where(Anomaly.job_id == voter.job_id, Anomaly.category == "OCR uncertainty", Anomaly.page_number == voter.page_number)):
        if anomaly.serials == voter.serial_number:
            anomaly.disposition = "VERIFIED"
    job = db.get(Job, voter.job_id)
    if job:
        job.needs_review_count = db.scalar(select(func.count(Voter.id)).where(Voter.job_id == voter.job_id, Voter.needs_review == True)) or 0  # noqa: E712
        unverified = db.scalar(select(func.count(Voter.id)).where(Voter.job_id == voter.job_id, Voter.is_reviewed == False)) or 0  # noqa: E712
        blocking = db.scalar(select(func.count(Anomaly.id)).where(Anomaly.job_id == voter.job_id, Anomaly.disposition == "REVIEW_REQUIRED")) or 0
        job.status = JobStatus.verified if unverified == 0 and blocking == 0 else JobStatus.review_required
    db.commit(); return voter_json(voter)

@router.get("/jobs/{job_id}/export")
def export(job_id: str, provisional: bool = False, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    unverified = db.scalar(select(func.count(Voter.id)).where(Voter.job_id == job_id, Voter.is_reviewed == False)) or 0  # noqa: E712
    if unverified and not provisional:
        raise HTTPException(409, f"Final export blocked: {unverified} voter records still require human verification")
    blocking = db.scalar(select(func.count(Anomaly.id)).where(Anomaly.job_id == job_id, Anomaly.disposition == "REVIEW_REQUIRED")) or 0
    if blocking and not provisional:
        raise HTTPException(409, f"Final export blocked: {blocking} structural/data anomalies still require review")
    path = get_settings().export_dir / f"voter_list_{job_id}.xlsx"; generate_excel(job_id, list(job.voters), path, job.contract, list(job.audit_revisions), list(job.anomalies), list(job.pages))
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

@router.delete("/jobs/{job_id}", status_code=204)
def delete(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    settings = get_settings(); remove_job_files(job_id, job.stored_pdf_path, settings.upload_dir, settings.job_dir, settings.export_dir); db.delete(job); db.commit()
