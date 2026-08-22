from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
import types
from uuid import uuid4

import pymupdf
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.config import Settings
from app.main import app
from app.models import Job, JobStatus
from app.services import ocr_service, processing_service, worker
from app.services.pdf_service import render_page_images
from app.services.runtime_monitor import ResourceLimitError


def test_tmp_demo_enables_resource_guard_without_manual_env_refresh():
    settings = Settings(data_dir=Path("/tmp"))
    assert settings.app_env == "production"
    assert settings.memory_safety_limit_mb == 450
    assert settings.memory_min_available_mb == 64
    assert settings.ocr_init_reserve_mb == 420


def test_health_and_diagnostics_do_not_initialize_ocr():
    ocr_service._reset_ocr_runtime_for_tests()
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        diagnostics = client.get("/api/system/diagnostics")
        assert diagnostics.status_code == 200
        assert diagnostics.json()["ocr_loaded"] is False
        assert diagnostics.json()["ocr_model_initialization_count"] == 0


def test_ocr_provider_initializes_once_across_multiple_page_calls(monkeypatch):
    created = []

    class FakePaddleOCR:
        def __init__(self, **options):
            created.append(options)

    monkeypatch.setitem(sys.modules, "paddleocr", types.SimpleNamespace(PaddleOCR=FakePaddleOCR))
    monkeypatch.setenv("OCR_DEVICE", "cpu")
    ocr_service.ocr_device.cache_clear()
    ocr_service._reset_ocr_runtime_for_tests()
    try:
        for _page in range(3):
            assert ocr_service._engine("hi") is ocr_service._engine("hi")
        assert len(created) == 1
        assert ocr_service.ocr_runtime_metrics()["ocr_model_initialization_count"] == 1
    finally:
        ocr_service._reset_ocr_runtime_for_tests()
        ocr_service.ocr_device.cache_clear()


def test_two_submitted_jobs_never_process_concurrently(monkeypatch):
    entered_first = threading.Event()
    release_first = threading.Event()
    entered_second = threading.Event()
    state_lock = threading.Lock()
    active = 0
    maximum = 0

    def fake_process(_job_id: str) -> None:
        nonlocal active, maximum
        with state_lock:
            active += 1
            maximum = max(maximum, active)
            invocation = 1 if not entered_first.is_set() else 2
        if invocation == 1:
            entered_first.set()
            release_first.wait(2)
        else:
            entered_second.set()
        with state_lock:
            active -= 1

    monkeypatch.setattr(worker, "process_job", fake_process)
    first, second = f"test-{uuid4()}", f"test-{uuid4()}"
    assert worker.submit_job(first)
    assert entered_first.wait(1)
    assert worker.submit_job(second)
    time.sleep(0.05)
    assert not entered_second.is_set()
    release_first.set()
    assert entered_second.wait(1)
    deadline = time.time() + 2
    while (worker.is_running(first) or worker.is_running(second)) and time.time() < deadline:
        time.sleep(0.01)
    assert maximum == 1


def test_processing_exception_fails_job_without_harming_health(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'failure.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)
    source = tmp_path / "roll.pdf"
    source.write_bytes(b"%PDF-broken")
    with local_session() as db:
        db.add(Job(id="failure-isolation", original_filename="roll.pdf", stored_pdf_path=str(source)))
        db.commit()
    monkeypatch.setattr(processing_service, "SessionLocal", local_session)
    monkeypatch.setattr(processing_service, "inspect_pdf", lambda _path: (_ for _ in ()).throw(RuntimeError("mock OCR failure")))
    processing_service.process_job("failure-isolation")
    with local_session() as db:
        job = db.get(Job, "failure-isolation")
        assert job.status == JobStatus.failed
        assert "mock OCR failure" in job.error_message
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    engine.dispose()


def test_memory_guard_fails_only_the_job(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'resource.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)
    source = tmp_path / "roll.pdf"
    source.write_bytes(b"%PDF-resource")
    with local_session() as db:
        db.add(Job(id="resource-limit", original_filename="roll.pdf", stored_pdf_path=str(source)))
        db.commit()

    def guarded(stage: str, **_kwargs):
        if stage == "before_pdf_open":
            raise ResourceLimitError(stage, 470.0, 450)
        return {"rss_mb": 100.0, "peak_rss_mb": 100.0}

    monkeypatch.setattr(processing_service, "SessionLocal", local_session)
    monkeypatch.setattr(processing_service, "enforce_memory_limit", guarded)
    processing_service.process_job("resource-limit")
    with local_session() as db:
        job = db.get(Job, "resource-limit")
        assert job.status == JobStatus.failed_resource_limit
        assert job.phase == "failed_resource_limit"
        assert "does not have enough memory" in job.error_message
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    engine.dispose()


def test_pdf_renderer_is_a_one_page_at_a_time_generator(tmp_path: Path):
    source = tmp_path / "two-pages.pdf"
    with pymupdf.open() as document:
        document.new_page(); document.new_page(); document.save(source)
    renderer = render_page_images(source, 72)
    assert iter(renderer) is renderer
    first_number, first_image = next(renderer)
    assert first_number == 1 and first_image.size > 0
    del first_image
    second_number, second_image = next(renderer)
    assert second_number == 2 and second_image.size > 0
    renderer.close()
