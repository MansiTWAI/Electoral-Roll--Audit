import enum
from datetime import datetime

from sqlalchemy import DateTime, Enum, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class JobStatus(str, enum.Enum):
    uploaded = "uploaded"
    queued = "queued"
    processing = "processing"
    rendering = "rendering"
    detecting = "detecting"
    ocr = "ocr"
    validating = "validating"
    review_required = "review_required"
    completed = "completed"
    verified = "verified"
    failed = "failed"
    failed_resource_limit = "failed_resource_limit"


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    stored_pdf_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[JobStatus] = mapped_column(Enum(JobStatus), default=JobStatus.uploaded)
    phase: Mapped[str] = mapped_column(String(40), default="uploaded")
    processing_mode: Mapped[str] = mapped_column(String(20), default="verified")
    timing_json: Mapped[str] = mapped_column(Text, default="{}")
    current_page: Mapped[int] = mapped_column(Integer, default=0)
    progress_percent: Mapped[float] = mapped_column(default=0.0)
    last_heartbeat: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rss_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_rss_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_pages: Mapped[int] = mapped_column(Integer, default=0)
    pages_processed: Mapped[int] = mapped_column(Integer, default=0)
    cards_detected: Mapped[int] = mapped_column(Integer, default=0)
    voters_extracted: Mapped[int] = mapped_column(Integer, default=0)
    needs_review_count: Mapped[int] = mapped_column(Integer, default=0)
    expected_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_male: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_female: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_other: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    voters = relationship("Voter", back_populates="job", cascade="all, delete-orphan")
    pages = relationship("Page", back_populates="job", cascade="all, delete-orphan")
    cards = relationship("Card", back_populates="job", cascade="all, delete-orphan")
    contract = relationship("Contract", back_populates="job", cascade="all, delete-orphan", uselist=False)
    audit_revisions = relationship("AuditRevision", back_populates="job", cascade="all, delete-orphan")
    anomalies = relationship("Anomaly", back_populates="job", cascade="all, delete-orphan")
