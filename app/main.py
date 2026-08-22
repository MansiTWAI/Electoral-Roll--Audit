from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.config import get_settings
from app.database import init_db
from app.database import SessionLocal
from app.models import Job, JobStatus
from app.routers import api, pages
from app.services.worker import shutdown_worker
from sqlalchemy import select

@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings().ensure_directories(); init_db()
    with SessionLocal() as db:
        interrupted = list(db.scalars(select(Job).where(Job.status.in_([JobStatus.processing, JobStatus.rendering, JobStatus.detecting, JobStatus.ocr, JobStatus.validating]))))
        for job in interrupted:
            job.status = JobStatus.failed; job.phase = "interrupted"; job.error_message = "Processing was interrupted by an application restart. Retry is safe."
        db.commit()
    yield
    shutdown_worker()

app = FastAPI(title=get_settings().app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(pages.router); app.include_router(api.router)
