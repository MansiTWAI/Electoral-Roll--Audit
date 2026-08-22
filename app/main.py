from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from app.config import get_settings
from app.database import init_db
from app.database import SessionLocal
from app.models import Job, JobStatus
from app.routers import api, pages
from app.services.worker import shutdown_worker
from app.services.runtime_monitor import (
    finish_shutdown_detection, install_signal_logging, log_memory, start_shutdown_detection,
)
from sqlalchemy import select
from datetime import UTC, datetime, timedelta

@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings().ensure_directories(); init_db()
    install_signal_logging()
    previous_unclean = start_shutdown_detection()
    app.state.previous_unclean_shutdown = previous_unclean
    log_memory("application_startup")
    with SessionLocal() as db:
        interrupted = list(db.scalars(select(Job).where(Job.status.in_([JobStatus.queued, JobStatus.processing, JobStatus.rendering, JobStatus.detecting, JobStatus.ocr, JobStatus.validating]))))
        stale_before = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=get_settings().stale_job_seconds)
        for job in interrupted:
            if job.status == JobStatus.queued or job.last_heartbeat is None or job.last_heartbeat < stale_before:
                job.status = JobStatus.failed; job.phase = "interrupted"; job.error_message = "Processing was interrupted by an application restart. Retry is safe."
        db.commit()
    try:
        yield
    finally:
        shutdown_worker()
        finish_shutdown_detection()

app = FastAPI(title=get_settings().app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(pages.router); app.include_router(api.router)


@app.get("/health", include_in_schema=False)
def health() -> dict[str, str]:
    return {"status": "ok"}
