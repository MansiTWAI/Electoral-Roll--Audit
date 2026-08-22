# Electoral Roll Audit

**Live application:** [https://electoral-roll-audit.onrender.com/](https://electoral-roll-audit.onrender.com/)

A local FastAPI application that renders scanned Hindi electoral-roll PDFs, detects and OCRs individual voter cards, requires human review where needed, groups active voters by house and section, validates published roll totals, and exports an auditable Excel workbook.

The application never infers gender from names, spell-corrects names, merges unresolved houses, or silently changes source OCR. Human corrections are revision-logged.

## Requirements and installation

- Python 3.11 or 3.12 is recommended.
- CPU-only processing works; a long roll can take substantial time and memory.
- First PaddleOCR use may download model files. Tests never download models.

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. SQLite runs in WAL mode. Startup also applies safe additive upgrades to older local databases; Alembic is the migration path for new installations.

## Render Free deployment

In Render's **Environment** page, use **Add from .env** and paste the values from `.env.render.example`. The free
service uses `DATA_DIR=/tmp`; this location is writable but ephemeral, so jobs and uploads disappear after a restart
or redeploy. A paid persistent disk should instead be mounted and selected through `DATA_DIR`.

Render Free has 512 MB RAM and is suitable only for interface/deployment testing. A measured Windows CPU run with
PaddleOCR 3.7 / PaddlePaddle 3.3 used 495.5 MB after model initialization and peaked at 705.7 MB for one real
150-DPI voter page. The Render profile therefore applies a 450 MB hard safety limit and a measured 420 MB model
reserve: an undersized instance fails the job as `failed_resource_limit` while the web server remains healthy.

- Build command: `pip install -r requirements.txt`
- Start command: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`

Directory creation occurs during application startup rather than module import, so Alembic can load the database
configuration without attempting to initialize upload and export folders.

## Workflow

1. Upload a valid, unencrypted PDF. Its signature, size, page count, filename, UUID path, and SHA-256 are persisted.
2. A bounded in-process worker renders all pages at the configured DPI. Job phase, current page, progress, counts, timestamps, and errors come from SQLite.
3. Pages are classified and the three-column grid is detected. Cards are cropped left-to-right, then top-to-bottom; rendered pages and numbered previews are retained.
4. PaddleOCR is initialized lazily and invoked per card. Original crop, preprocessed crop, raw text, segment boxes, and confidence are retained.
5. Parsing and conservative normalization preserve Hindi names, separators, suffix ambiguity, duplicate voters/EPICs, unknown fields, and deletion status.
6. Review uncertain cards beside their source image. Save and Verify are separate; every changed field creates an audit revision.
7. In Detection & Classification, manually override page/section type where automatic classification is uncertain. Household membership is recalculated from persisted data.
8. Enter the PDF's published `निर्वाचकों का सार` values. The app reports PASS, VARIANCE, or NOT AVAILABLE without altering the contract.
9. Final Excel export remains blocked until every row is human-verified. A deliberately marked provisional export can be requested through the API.

Excel contains `Voter Details`, `House Summary`, `Validation`, and `Review Audit`. The generated file is reopened and structurally verified before download.

## Configuration

Copy `.env.example` to `.env`. Important settings include:

- `PDF_RENDER_DPI` (150, 200, or 300; 300 default for small serial-number accuracy)
- `OCR_MAX_CARD_WIDTH` (1600 default; caps oversized card images before OCR)
- `MAX_UPLOAD_MB` and `MAX_PDF_PAGES`
- `WORKER_THREADS` (keep low for CPU OCR)
- `OCR_LANGUAGE` and `OCR_REVIEW_THRESHOLD`
- `OCR_DEVICE` (`cpu` by default; set `auto` only when GPU discovery is required)
- upload, job-artifact, export, and database locations

Only one Python app is required; there is no Redis, Celery, Node build, cloud service, or LLM.

## Tests and diagnostic tools

```powershell
pytest -q
python tools\test_card_detection.py path\to\rendered-page.png
python tools\test_ocr.py path\to\single-card.png
```

On Linux/macOS use `/` in tool paths. The suite covers normalization, parsing, contract arithmetic, synthetic image-only PDF detection, row-major ordering, household rules, audit/edit/delete behavior, Excel reopening, OCR-unavailable behavior, and path containment. A representative real roll is still required to evaluate accuracy for its particular printing/scanning layout; no universal accuracy percentage is claimed.

Useful routes:

- `/health` is a constant-time liveness check and never initializes OCR.
- `/api/system/diagnostics` reports non-sensitive RSS, queue, runtime, and OCR-load metrics. In production it requires
  `X-Diagnostics-Token` matching the `DIAGNOSTICS_TOKEN` environment variable.
- `/api/ocr/health` initializes/checks the configured OCR adapter and returns an actionable error.
- `/jobs/{job-id}/debug` shows page classifications and numbered detection previews.
- `/jobs/{job-id}/contract` records the published summary contract.
- `/api/jobs/{job-id}/pages/{page-number}` accepts manual classification/section/calibration metadata overrides.

## Recovery, privacy, and deletion

All PDF pages, crops, voter details, audits, and exports stay on this machine. Do not expose port 8000 to an untrusted network. An in-progress job interrupted by restart is marked failed with an explicit retry message; Retry clears generated records and safely runs the original PDF again.

Delete removes the selected job's database children and only paths proven to be within that UUID's configured upload/artifact/export roots. Source files elsewhere on the computer cannot be removed through the application.

## Troubleshooting and limitations

- If OCR health reports unavailable, reinstall the bounded Paddle packages from `requirements.txt`; allow the first model download, then retry.
- If no cards are found, inspect the numbered debug page and try 300 DPI. Roll layouts vary, so detection/calibration may need layout-specific tuning.
- Automatic summary-table OCR and supplement classification are conservative. Use contract entry and page overrides when they are not certain.
- Low-quality, skewed, handwritten, torn, or obscured scans require manual transcription. The software intentionally leaves uncertain or missing fields for review rather than inventing data.
- The worker is local and bounded, not a durable distributed queue. Restarted work is retryable from persisted input, not resumed mid-card.
- Run `python tools/memory_benchmark.py --pdf path/to/representative-voter-page.pdf` on the deployed compute class
  before enabling OCR. The command reports baseline, model delta, inference peak, cleanup RSS, and a 512 MB verdict.
