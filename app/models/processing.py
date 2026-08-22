from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("job_id", "page_number"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    page_number: Mapped[int] = mapped_column(Integer)
    classification: Mapped[str] = mapped_column(String(30), default="unknown")
    section_type: Mapped[str] = mapped_column(String(20), default="unknown")
    rendered_image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    detection_preview_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    calibration_json: Mapped[str] = mapped_column(Text, default="{}")
    card_count: Mapped[int] = mapped_column(Integer, default=0)
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    rows_detected: Mapped[int] = mapped_column(Integer, default=0)
    columns_detected: Mapped[int] = mapped_column(Integer, default=0)
    expected_slots: Mapped[int] = mapped_column(Integer, default=0)
    accounted_slots: Mapped[int] = mapped_column(Integer, default=0)
    ocr_failed_slots: Mapped[int] = mapped_column(Integer, default=0)
    coverage_percent: Mapped[float] = mapped_column(Float, default=0.0)
    first_serial: Mapped[str | None] = mapped_column(String(50), nullable=True)
    last_serial: Mapped[str | None] = mapped_column(String(50), nullable=True)
    structural_status: Mapped[str] = mapped_column(String(40), default="UNKNOWN")
    manual_override: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    job = relationship("Job", back_populates="pages")
    cards = relationship("Card", back_populates="page", cascade="all, delete-orphan")


class Card(Base):
    __tablename__ = "cards"
    __table_args__ = (UniqueConstraint("job_id", "page_number", "card_index"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"), index=True)
    page_number: Mapped[int] = mapped_column(Integer)
    card_index: Mapped[int] = mapped_column(Integer)
    row_index: Mapped[int] = mapped_column(Integer)
    column_index: Mapped[int] = mapped_column(Integer)
    crop_path: Mapped[str] = mapped_column(Text)
    preprocessed_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    bbox_json: Mapped[str] = mapped_column(Text)
    detection_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    structural_status: Mapped[str] = mapped_column(String(40), default="EXPECTED_SLOT")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    job = relationship("Job", back_populates="cards")
    page = relationship("Page", back_populates="cards")
    voter = relationship("Voter", back_populates="card", uselist=False)


class Contract(Base):
    __tablename__ = "contracts"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    base_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    base_f: Mapped[int | None] = mapped_column(Integer, nullable=True)
    base_t: Mapped[int | None] = mapped_column(Integer, nullable=True)
    base_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    add_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    add_f: Mapped[int | None] = mapped_column(Integer, nullable=True)
    add_t: Mapped[int | None] = mapped_column(Integer, nullable=True)
    add_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    del_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    del_f: Mapped[int | None] = mapped_column(Integer, nullable=True)
    del_t: Mapped[int | None] = mapped_column(Integer, nullable=True)
    del_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    corrections: Mapped[int | None] = mapped_column(Integer, nullable=True)
    net_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    net_f: Mapped[int | None] = mapped_column(Integer, nullable=True)
    net_t: Mapped[int | None] = mapped_column(Integer, nullable=True)
    net_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    job = relationship("Job", back_populates="contract")


class AuditRevision(Base):
    __tablename__ = "audit_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    voter_id: Mapped[int] = mapped_column(ForeignKey("voters.id", ondelete="CASCADE"), index=True)
    field_name: Mapped[str] = mapped_column(String(80))
    source_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    job = relationship("Job", back_populates="audit_revisions")
    voter = relationship("Voter", back_populates="revisions")
