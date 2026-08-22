from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Voter List Analyzer"
    data_dir: Path = Path("data")
    database_url: str | None = None
    upload_dir: Path | None = None
    job_dir: Path | None = None
    export_dir: Path | None = None
    # Verified mode keeps source detail for compact EPIC identifiers. Runtime
    # cost is controlled by bounded crops, layout reuse, and worker threading.
    pdf_render_dpi: int = 300
    ocr_max_card_width: int = 1600
    ocr_language: str = "hi"
    ocr_review_threshold: float = 0.80
    ocr_high_confidence: float = 0.95
    max_upload_mb: int = 250
    max_pdf_pages: int = 500
    worker_threads: int = 1
    debug_ocr: bool = False
    processing_mode: str = "verified"
    ocr_workers: int = 6
    ocr_cpu_threads: int = 2
    ocr_batch_size: int = 16
    reuse_layout: bool = True
    mask_photos: bool = True
    save_debug_images: bool = False
    save_intermediate_images: bool = False
    max_concurrent_ocr_jobs: int = 1
    memory_safety_limit_mb: int = 0
    memory_min_available_mb: int = 0
    ocr_init_reserve_mb: int = 0
    ocr_provider: str = "paddleocr"
    app_env: str = "development"
    diagnostics_token: str | None = None
    stale_job_seconds: int = 180
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def derive_storage_paths(self) -> "Settings":
        """Use DATA_DIR as the single deploy-specific storage root by default."""
        # Existing Render Free services may still have only DATA_DIR=/tmp from
        # the older profile. Protect that ephemeral demo automatically even
        # before its environment values are refreshed.
        ephemeral_demo = self.data_dir.as_posix() == "/tmp" or self.data_dir.as_posix().startswith("/tmp/")
        if ephemeral_demo:
            if "app_env" not in self.model_fields_set:
                self.app_env = "production"
            if "memory_safety_limit_mb" not in self.model_fields_set:
                self.memory_safety_limit_mb = 450
            if "memory_min_available_mb" not in self.model_fields_set:
                self.memory_min_available_mb = 64
            if "ocr_init_reserve_mb" not in self.model_fields_set:
                self.ocr_init_reserve_mb = 420
        self.upload_dir = self.upload_dir or self.data_dir / "uploads"
        self.job_dir = self.job_dir or self.data_dir / "jobs"
        self.export_dir = self.export_dir or self.data_dir / "exports"
        self.database_url = self.database_url or f"sqlite:///{self.data_dir / 'voter.db'}"
        return self

    def ensure_directories(self) -> None:
        for path in (self.data_dir, self.upload_dir, self.job_dir, self.export_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
