from collections.abc import Generator
from pathlib import Path
import hashlib

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import AuditRevision, Job, Voter
from app.config import get_settings


def test_complete_review_export_delete_workflow(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'api.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db() -> Generator[Session, None, None]:
        with local_session() as session:
            yield session

    upload = get_settings().upload_dir / "test-api-workflow" / "roll.pdf"
    upload.parent.mkdir(parents=True, exist_ok=True)
    upload.write_bytes(b"test")
    card = tmp_path / "card.png"
    card.write_bytes(b"not-a-real-image")
    with local_session() as db:
        job = Job(id="api-workflow", original_filename="roll.pdf", stored_pdf_path=str(upload), total_pages=1, pages_processed=1, cards_detected=1, voters_extracted=1, needs_review_count=1)
        db.add(job)
        db.add(Voter(job_id=job.id, page_number=1, card_index=1, card_image_path=str(card), serial_number="31", name="रमेश", relative_name="राम", relationship_type="father", house_number_raw="१२", house_number_normalized="12", age=42, gender="M", epic_number="ABC1234567", overall_confidence=.70, needs_review=True, review_reason="Low OCR confidence"))
        db.commit()

    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            assert client.get("/api/jobs/api-workflow").status_code == 200
            assert len(client.get("/api/jobs/api-workflow/voters").json()) == 1
            houses = client.get("/api/jobs/api-workflow/houses").json()
            assert houses[0]["primary_voter_serial"] == "31"
            review = client.get("/api/jobs/api-workflow/review").json()
            voter_id = review[0]["id"]
            for url in ("/jobs/api-workflow", "/jobs/api-workflow/voters", "/jobs/api-workflow/houses", "/jobs/api-workflow/review"):
                assert client.get(url).status_code == 200
            response = client.put(f"/api/voters/{voter_id}", json={"house_number_raw": "१२/१", "name": "रमेश कुमार"})
            assert response.status_code == 200
            assert response.json()["house_number_normalized"] == "12/1"
            with local_session() as audit_db:
                assert audit_db.query(AuditRevision).count() == 2
            assert client.post(f"/api/voters/{voter_id}/verify").status_code == 200
            assert client.get("/api/jobs/api-workflow").json()["needs_review_count"] == 0
            exported = client.get("/api/jobs/api-workflow/export")
            assert exported.status_code == 200
            assert exported.content[:2] == b"PK"
            assert client.delete("/api/jobs/api-workflow").status_code == 204
            assert client.get("/api/jobs/api-workflow").status_code == 404
            assert not upload.exists()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_invalid_upload_is_rejected():
    with TestClient(app) as client:
        response = client.post("/api/upload", files={"file": ("not.pdf", b"plain text", "text/plain")})
        assert response.status_code == 400


def test_final_export_is_blocked_until_human_verification(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'gate.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)
    def override_db():
        with local_session() as session: yield session
    upload = tmp_path / "gate.pdf"; upload.write_bytes(b"test")
    with local_session() as db:
        db.add(Job(id="gate", original_filename="gate.pdf", stored_pdf_path=str(upload), total_pages=1, voters_extracted=1))
        db.add(Voter(job_id="gate", page_number=1, card_index=1, serial_number="1", name="नाम", house_number_normalized="1", age=20, gender="M", epic_number="ABC1234567", needs_review=False, is_reviewed=False))
        db.commit()
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            assert client.get("/api/jobs/gate/export").status_code == 409
            assert client.get("/api/jobs/gate/export?provisional=true").status_code == 200
    finally:
        app.dependency_overrides.clear(); engine.dispose()


def test_duplicate_pdf_returns_existing_job_alert(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'duplicate.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)
    payload = b"%PDF-duplicate-test"

    def override_db():
        with local_session() as session:
            yield session

    with local_session() as db:
        db.add(Job(id="existing-scan", original_filename="roll.pdf", stored_pdf_path=str(tmp_path / "roll.pdf"),
                   sha256=hashlib.sha256(payload).hexdigest(), total_pages=20))
        db.commit()
    monkeypatch.setattr("app.routers.api.inspect_pdf", lambda _path: 20)
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.post("/api/upload", files={"file": ("roll.pdf", payload, "application/pdf")})
            assert response.status_code == 409
            assert response.json()["detail"]["job_id"] == "existing-scan"
    finally:
        app.dependency_overrides.clear(); engine.dispose()


def test_duplicate_pdf_force_bypass_creates_a_new_job(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'force-duplicate.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    local_session = sessionmaker(bind=engine, expire_on_commit=False)
    payload = b"%PDF-force-duplicate-test"

    def override_db():
        with local_session() as session:
            yield session

    with local_session() as db:
        db.add(Job(id="existing-force", original_filename="roll.pdf", stored_pdf_path=str(tmp_path / "roll.pdf"),
                   sha256=hashlib.sha256(payload).hexdigest(), total_pages=20))
        db.commit()
    monkeypatch.setattr("app.routers.api.inspect_pdf", lambda _path: 20)
    monkeypatch.setattr("app.routers.api.submit_job", lambda _job_id: True)
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.post("/api/upload", data={"force": "true"}, files={"file": ("roll.pdf", payload, "application/pdf")})
            assert response.status_code == 202
            assert response.json()["job_id"] != "existing-force"
            assert response.json()["status"] == "queued"
    finally:
        app.dependency_overrides.clear(); engine.dispose()
