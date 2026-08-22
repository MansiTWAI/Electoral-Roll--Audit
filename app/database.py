from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args)

if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def init_db() -> None:
    from app.models import Anomaly, AuditRevision, Card, Contract, Job, Page, Voter  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _upgrade_legacy_columns()


def _upgrade_legacy_columns() -> None:
    """Small additive upgrade for databases created before Alembic existed."""
    additions = {
        "jobs": {
            "sha256": "VARCHAR(64)", "phase": "VARCHAR(40) DEFAULT 'uploaded'",
            "current_page": "INTEGER DEFAULT 0", "progress_percent": "FLOAT DEFAULT 0",
            "processing_mode": "VARCHAR(20) DEFAULT 'verified'", "timing_json": "TEXT DEFAULT '{}'",
            "last_heartbeat": "DATETIME", "rss_mb": "FLOAT", "peak_rss_mb": "FLOAT",
        },
        "voters": {
            "card_id": "INTEGER", "section_type": "VARCHAR(20) DEFAULT 'base'",
            "status_marker": "VARCHAR(40)", "is_active": "BOOLEAN DEFAULT 1",
            "serial_confidence": "FLOAT DEFAULT 0", "relative_confidence": "FLOAT DEFAULT 0",
            "gender_confidence": "FLOAT DEFAULT 0",
            "structural_confidence": "FLOAT DEFAULT 0",
            "row_number": "INTEGER", "column_number": "INTEGER",
            "serial_raw": "TEXT", "name_raw": "TEXT", "relative_raw": "TEXT",
            "relationship_raw": "TEXT", "age_raw": "TEXT", "gender_raw": "TEXT", "epic_raw": "TEXT",
            "field_confidences_json": "TEXT DEFAULT '{}'", "normalization_flags_json": "TEXT DEFAULT '[]'",
            "structural_status": "VARCHAR(40) DEFAULT 'PARSED'", "review_status": "VARCHAR(40) DEFAULT 'PENDING'",
        },
        "pages": {
            "rows_detected": "INTEGER DEFAULT 0", "columns_detected": "INTEGER DEFAULT 0",
            "expected_slots": "INTEGER DEFAULT 0", "accounted_slots": "INTEGER DEFAULT 0",
            "ocr_failed_slots": "INTEGER DEFAULT 0", "coverage_percent": "FLOAT DEFAULT 0",
            "first_serial": "VARCHAR(50)", "last_serial": "VARCHAR(50)",
            "structural_status": "VARCHAR(40) DEFAULT 'UNKNOWN'",
        },
        "cards": {
            "structural_status": "VARCHAR(40) DEFAULT 'EXPECTED_SLOT'",
        },
    }
    with engine.begin() as connection:
        existing_tables = set(inspect(connection).get_table_names())
        for table, columns in additions.items():
            if table not in existing_tables:
                continue
            existing = {column["name"] for column in inspect(connection).get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}'))
