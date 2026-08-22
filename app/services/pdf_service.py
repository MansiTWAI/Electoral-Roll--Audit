from pathlib import Path
import cv2
import numpy as np
import pymupdf

class PDFValidationError(ValueError): pass

def inspect_pdf(path: Path) -> int:
    with path.open("rb") as source:
        if source.read(5) != b"%PDF-": raise PDFValidationError("The uploaded file does not have a valid PDF signature")
    try:
        with pymupdf.open(path) as document:
            if document.needs_pass: raise PDFValidationError("Encrypted PDFs are not supported")
            if document.page_count == 0: raise PDFValidationError("The PDF contains no pages")
            return document.page_count
    except PDFValidationError: raise
    except Exception as exc: raise PDFValidationError("The uploaded file is not a valid PDF") from exc

def render_pages(path: Path, output_dir: Path, dpi: int = 300):
    output_dir.mkdir(parents=True, exist_ok=True)
    scale = dpi / 72
    with pymupdf.open(path) as document:
        for number, page in enumerate(document, 1):
            target = output_dir / f"page_{number:04d}.png"
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(target)
            yield number, target


def render_page_images(path: Path, dpi: int = 216):
    """Yield one bounded in-memory BGR page at a time."""
    scale = dpi / 72
    with pymupdf.open(path) as document:
        for number, page in enumerate(document, 1):
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            array = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)
            if pixmap.n == 4:
                image = cv2.cvtColor(array, cv2.COLOR_RGBA2BGR)
            else:
                image = cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
            # The converted BGR array owns its memory. Do not keep MuPDF's
            # pixmap/sample buffer alive across the generator yield.
            del array, pixmap
            yield number, image
