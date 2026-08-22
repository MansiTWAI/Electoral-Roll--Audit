import re
import shutil
from pathlib import Path

def safe_filename(name: str) -> str:
    base = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:180] or "voter-list.pdf"

def ensure_within(path: Path, root: Path) -> Path:
    resolved = path.resolve(); resolved_root = root.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ValueError(f"Path is outside configured data root: {resolved}")
    return resolved

def remove_job_files(job_id: str, upload_path: str, upload_dir: Path, job_dir: Path, export_dir: Path) -> None:
    upload = ensure_within(Path(upload_path), upload_dir)
    if upload.is_file():
        upload.unlink()
    if upload.parent != upload_dir.resolve() and upload.parent.parent == upload_dir.resolve() and not any(upload.parent.iterdir()): upload.parent.rmdir()
    directory = ensure_within(job_dir / job_id, job_dir)
    if directory.is_dir():
        shutil.rmtree(directory)
    export = ensure_within(export_dir / f"voter_list_{job_id}.xlsx", export_dir)
    if export.is_file():
        export.unlink()
