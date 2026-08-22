from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Anomaly, Job, Page, Voter
from app.services.household_service import group_households
from app.services.coverage_service import analyze_coverage

router = APIRouter(); templates = Jinja2Templates(directory="app/templates")

@router.get("/")
@router.get("/jobs")
def index(request: Request, db: Session = Depends(get_db)):
    jobs = list(db.scalars(select(Job).order_by(Job.created_at.desc()).limit(10)))
    return templates.TemplateResponse(request, "index.html", {"jobs": jobs})

@router.get("/upload")
def upload_page(request: Request): return templates.TemplateResponse(request, "upload.html")

@router.get("/jobs/{job_id}/processing")
def processing(request: Request, job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    return templates.TemplateResponse(request, "processing.html", {"job": job, "coverage": analyze_coverage(job.pages, job.voters), "active_page": "overview"})

@router.get("/jobs/{job_id}")
def results(request: Request, job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    voters = list(job.voters); counts = {g: sum(v.gender == g for v in voters) for g in ("M","F","O")}
    return templates.TemplateResponse(request, "results.html", {"job": job,"voters": voters,"houses": group_households(voters),"counts": counts,"verified_count": sum(v.is_reviewed for v in voters), "coverage": analyze_coverage(job.pages, voters), "anomalies": list(job.anomalies), "active_page": "overview"})

@router.get("/jobs/{job_id}/voters")
def voter_page(request: Request, job_id: str, q: str = "", gender: str = "", needs_review: bool | None = None, age_min: int | None = None, age_max: int | None = None, page: int = 1, per_page: int = 50, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    stmt = select(Voter).where(Voter.job_id == job_id)
    if q: stmt = stmt.where(Voter.name.contains(q) | Voter.epic_number.contains(q) | Voter.house_number_normalized.contains(q))
    if gender: stmt = stmt.where(Voter.gender == gender)
    if needs_review is not None: stmt = stmt.where(Voter.needs_review == needs_review)
    if age_min is not None: stmt = stmt.where(Voter.age >= age_min)
    if age_max is not None: stmt = stmt.where(Voter.age <= age_max)
    per_page = max(10, min(per_page, 200)); page = max(1, page)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(db.scalars(stmt.order_by(Voter.page_number,Voter.card_index).offset((page-1)*per_page).limit(per_page)))
    pages = max(1, (total + per_page - 1) // per_page)
    from urllib.parse import urlencode
    base = urlencode({k:v for k,v in {"q":q,"gender":gender,"needs_review":needs_review,"age_min":age_min,"age_max":age_max,"per_page":per_page}.items() if v not in (None, "")})
    return templates.TemplateResponse(request, "voters.html", {"job":job,"job_id": job_id,"voters": rows,"q": q,"gender":gender,"needs_review":needs_review,"age_min":age_min,"age_max":age_max,"page":page,"pages":pages,"per_page":per_page,"total":total,"query_string":base + ("&" if base else ""),"coverage":analyze_coverage(job.pages, job.voters),"active_page":"voters"})

@router.get("/jobs/{job_id}/houses")
def houses(request: Request, job_id: str, q: str = "", page: int = 1, per_page: int = 50, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    voters = list(db.scalars(select(Voter).where(Voter.job_id == job_id)))
    rows = group_households(voters)
    if q: rows = [h for h in rows if q.lower() in h.house_number.lower() or q.lower() in (h.primary_voter or "").lower()]
    per_page=max(10,min(per_page,200)); page=max(1,page); total=len(rows); pages=max(1,(total+per_page-1)//per_page)
    return templates.TemplateResponse(request, "houses.html", {"job":job,"job_id": job_id,"houses":rows[(page-1)*per_page:page*per_page],"q":q,"page":page,"pages":pages,"total":total,"query_string":f"q={q}&per_page={per_page}&","coverage":analyze_coverage(job.pages,voters),"active_page":"houses"})

@router.get("/jobs/{job_id}/review")
def review(request: Request, job_id: str, voter_id: int | None = None, all: bool = False, filter: str = "needs_review", db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    stmt = select(Voter).where(Voter.job_id == job_id)
    if not all:
        if filter == "low_confidence": stmt = stmt.where(Voter.overall_confidence < .80)
        elif filter == "ocr_failed": stmt = stmt.where(Voter.structural_status == "OCR_FAILED")
        elif filter == "house": stmt = stmt.where(or_(Voter.house_number_normalized.is_(None), Voter.review_reason.contains("House")))
        else: stmt = stmt.where(Voter.needs_review == True)  # noqa: E712
    records = list(db.scalars(stmt.order_by(Voter.page_number,Voter.card_index)))
    voter = db.get(Voter, voter_id) if voter_id else (records[0] if records else None)
    index = records.index(voter) if voter in records else 0
    import json
    try: field_confidences = json.loads(voter.field_confidences_json or "{}") if voter else {}
    except ValueError: field_confidences = {}
    return templates.TemplateResponse(request, "review.html", {"job":job,"job_id": job_id,"voter": voter,"previous": records[index-1] if voter and index else None,"next": records[index+1] if voter and index+1 < len(records) else None,"all_records": all,"filter":filter,"queue_total":len(records),"queue_index":index+1 if voter else 0,"field_confidences": field_confidences,"coverage":analyze_coverage(job.pages,job.voters),"active_page":"review"})

@router.get("/jobs/{job_id}/cards/{voter_id}")
def card_image(job_id: str, voter_id: int, db: Session = Depends(get_db)):
    voter = db.get(Voter, voter_id)
    if not voter or voter.job_id != job_id or not voter.card_image_path: raise HTTPException(404)
    return FileResponse(voter.card_image_path)

@router.get("/jobs/{job_id}/debug")
@router.get("/jobs/{job_id}/coverage")
def debug_pages(request: Request, job_id: str, page: int | None = None, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    page_rows=sorted(job.pages,key=lambda item:item.page_number)
    selected=next((item for item in page_rows if item.page_number==page),None)
    return templates.TemplateResponse(request, "debug.html", {"job":job,"pages":page_rows,"selected":selected,"coverage":analyze_coverage(job.pages,job.voters),"active_page":"coverage"})

@router.get("/jobs/{job_id}/pages/{page_number}/preview")
def page_preview(job_id: str, page_number: int, db: Session = Depends(get_db)):
    page = db.scalar(select(Page).where(Page.job_id == job_id, Page.page_number == page_number))
    if not page or not page.detection_preview_path: raise HTTPException(404)
    return FileResponse(page.detection_preview_path)

@router.get("/jobs/{job_id}/contract")
@router.get("/jobs/{job_id}/reconciliation")
def contract_page(request: Request, job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404)
    return templates.TemplateResponse(request, "contract.html", {"job":job,"contract":job.contract,"coverage":analyze_coverage(job.pages,job.voters),"active_page":"contract"})

@router.get("/jobs/{job_id}/anomalies")
def anomaly_page(request: Request, job_id: str, category: str = "", page: int = 1, per_page: int = 50, db: Session = Depends(get_db)):
    job=db.get(Job,job_id)
    if not job: raise HTTPException(404)
    stmt=select(Anomaly).where(Anomaly.job_id==job_id)
    if category: stmt=stmt.where(Anomaly.category==category)
    total=db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    page=max(1,page); per_page=max(10,min(per_page,200)); pages=max(1,(total+per_page-1)//per_page)
    rows=list(db.scalars(stmt.order_by(Anomaly.page_number,Anomaly.id).offset((page-1)*per_page).limit(per_page)))
    categories=sorted({a.category for a in job.anomalies})
    return templates.TemplateResponse(request,"anomalies.html",{"job":job,"anomalies":rows,"categories":categories,"category":category,"page":page,"pages":pages,"total":total,"query_string":f"category={category}&per_page={per_page}&","coverage":analyze_coverage(job.pages,job.voters),"active_page":"anomalies"})

@router.get("/jobs/{job_id}/export")
def export_page(request: Request, job_id: str, db: Session = Depends(get_db)):
    job=db.get(Job,job_id)
    if not job: raise HTTPException(404)
    verified=sum(v.is_reviewed for v in job.voters); blocking=sum(a.disposition=="REVIEW_REQUIRED" for a in job.anomalies)
    return templates.TemplateResponse(request,"export.html",{"job":job,"verified_count":verified,"blocking":blocking,"coverage":analyze_coverage(job.pages,job.voters),"active_page":"export"})
