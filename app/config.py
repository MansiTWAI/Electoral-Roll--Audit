from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Voter List Analyzer"
    database_url: str = "sqlite:///./data/voter.db"
    upload_dir: Path = Path("data/uploads")
    job_dir: Path = Path("data/jobs")
    export_dir: Path = Path("data/exports")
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
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def ensure_directories(self) -> None:
        for path in (Path("data"), self.upload_dir, self.job_dir, self.export_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
