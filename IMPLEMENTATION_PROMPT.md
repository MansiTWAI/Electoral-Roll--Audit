# Hindi Voter List Analyzer — Implementation/Repair Prompt

You are a senior Python, computer-vision, OCR, and data-quality engineer. Work directly in my existing repository. Build or repair a complete, locally runnable application that converts scanned Hindi Indian electoral-roll PDFs into reviewed, auditable Excel workbooks grouped by house number.

## Core instruction

Do not build a UI-only demo. Every button, form, API route, progress counter, review action, delete action, and Excel download must work end to end. Do not use hard-coded demo results, fake progress, placeholder handlers, `pass`, or TODO implementations.

First inspect the existing repository, run its tests, start the app, and identify why its features do not work. Produce a short gap table containing: feature, current state, root cause, fix, and verification. Preserve working code and user changes. Repair instead of rewriting unless necessary.

## Required real workflow

The finished application must:

1. Upload and validate a scanned/image-based Hindi electoral-roll PDF.
2. Create a persistent job and process it outside the upload request.
3. Render pages and classify voter, summary, cover/map, base-roll, addition, deletion, and correction pages where possible.
4. Calibrate/detect the 3-column voter-card grid and save a numbered detection preview.
5. Crop cards in row-major order: left-to-right, then top-to-bottom.
6. OCR every card independently and preserve raw text, word boxes, and confidence.
7. Parse, normalize, validate, and save voter records without guessing missing text.
8. Compare extracted counts against the PDF's published `निर्वाचकों का सार` contract.
9. Show uncertain records beside their original crops and allow correction/verification.
10. Recalculate households and totals immediately after edits without rerunning OCR.
11. Export a verified Excel workbook.
12. Delete a job and exactly its associated database records and files.

## Optimized local-first stack

- Python 3.11/3.12
- FastAPI + Uvicorn
- Jinja2 + HTMX + minimal vanilla JavaScript; no React, Next.js, Vite, or Node build step
- SQLAlchemy 2.x + Alembic + SQLite in WAL mode
- Pydantic Settings
- PyMuPDF for PDF inspection/rendering
- OpenCV + Pillow + NumPy for image processing and card detection
- PaddleOCR as the primary Hindi/Devanagari OCR adapter
- Optional Tesseract Hindi adapter as a configurable second opinion; absence must not stop the app
- openpyxl for Excel
- pytest

Use one Python application. Do not add Redis, Celery, Docker orchestration, microservices, PostgreSQL, MongoDB, cloud services, or an LLM. Never use an LLM to guess or spell-correct a person's name.

Initialize OCR lazily once per worker, never at module import. CPU-only local execution must work. If OCR models/dependencies are unavailable, the app must start and display an actionable error. Keep OCR behind an interface so tests can inject deterministic fake OCR.

## Architecture

Separate PDF rendering, page classification, calibration, card detection, preprocessing, OCR, parsing, normalization, validation, contract checking, household grouping, and Excel generation. Do not create giant functions.

Use a bounded in-process worker/`ThreadPoolExecutor`, not unlimited `BackgroundTasks`. Persist job phase, status, current page, counts, error, and timestamps in SQLite. Progress must come from persisted state, not a frontend timer. Interrupted jobs must be shown clearly and safely retryable.

Use job states such as `uploaded`, `rendering`, `detecting`, `ocr`, `validating`, `review_required`, `completed`, and `failed`.

## Data that must be preserved

Store:

- Job UUID, safe original filename, stored path, SHA-256, status, phase, progress, error, page/count totals, timestamps.
- Page number, classification, section type, rendered image, detection preview, calibration metadata.
- Card page/index/row/column, crop and preprocessed image paths, bounding box, detection confidence.
- Voter serial, EPIC, name, relative name, relationship, house raw, house normalized, age, gender, section/status marker, raw OCR JSON/text, per-field and overall confidence, review reasons/status.
- Audit revisions containing field, old value, new value, reason, and timestamp.

Never overwrite source OCR or silently improve published data. Keep base, addition, deletion, modification/correction, and unknown status explicit. Deleted rows remain in audit/base counts but are excluded from active households and net totals. Retain published duplicate voters and EPICs; flag them instead of deleting them.

## Contract-first validation

Read or allow manual entry of the final summary table before final validation:

- base male/female/third/total
- additions male/female/third/total
- deletions male/female/third/total
- corrections/gender corrections
- net male/female/third/total

Validate `base + additions - deletions (+ applicable corrections) = net` by gender and total. Never modify contract values to match extraction. Show PASS, VARIANCE, or NOT AVAILABLE.

Also detect card/row-count differences, serial gaps/restarts/duplicates by section, duplicate EPICs, invalid age, missing fields, unresolved houses, and unknown gender. A correct total with opposite male/female variance is a review signal; never infer gender from a name.

## Card detection and calibration

Do not OCR the entire page and parse sequentially.

- Render once at configurable DPI (default 200; allow 150/300) and cache images.
- Calibrate from a full middle base-roll page using long horizontal/vertical rules and normalized geometry.
- Detect rectangular cards with morphology/contours, filtering page borders, summary tables, and internal photo boxes.
- Use calibrated grid cropping when sanity checks pass; use contour detection as fallback/cross-check.
- Reject implausibly small or non-uniform grids.
- Handle partial final pages and supplements separately.
- Save a debug image with numbered rectangles and provide manual page-type/calibration overrides.
- Sort by Y bands with tolerance, then X, producing `1 2 3 / 4 5 6`, never column-major order.

## OCR and parsing

OCR each crop independently. Try conservative preprocessing variants: original/upscaled grayscale, mild deskew/denoise, and adaptive threshold. Preserve the original crop and avoid preprocessing that destroys Devanagari matras.

The PaddleOCR adapter must tolerate installed API output variations. Preserve each OCR segment's text, confidence, and bounding box. Add a health-check and CLI tool for one card.

Parse with fuzzy Hindi-label recognition plus spatial evidence, not exact labels alone:

- serial number
- EPIC
- name
- relative name
- father/husband/mother/other relationship
- house number
- age
- gender
- section/status marker

If candidates conflict or confidence is low, store the best source candidate and flag it. Never fabricate missing text.

## Conservative normalization

- Convert `०१२३४५६७८९` to `0123456789` only for numeric/identifier fields.
- Preserve Hindi names exactly; no transliteration or spelling correction.
- House numbers are strings, never integers.
- Preserve separators: `१२/१ -> 12/1`, never `121`.
- Apply Devanagari suffix mapping only when a house starts numerically and the entire remainder can be consumed. Otherwise preserve it as non-numeric and flag ambiguous grouping.
- Missing house numbers remain unresolved; never combine all missing values into one household.
- EPIC may have spaces removed and Latin letters uppercased, but never silently replace `O/0`, `I/1`, `S/5`, or `B/8`.
- Normalize gender internally to `M/F/O/U` and display Hindi labels.
- Store suspicious ages but flag values outside 18–120.

Group households by normalized house plus section identity when house numbers can overlap. The primary/first voter is the active member with the lowest valid serial, independent of input order. Do not infer head of family from age, gender, surname, or relationship.

## Confidence and review UI

Compute confidence using OCR confidence, label/position evidence, parser ambiguity, and validation—not OCR confidence alone. Keep multiple review reasons.

The review page must show the crop beside editable fields, raw OCR, confidence, reasons, Save, Verify, Previous, and Next. Saving must create audit rows, rerun normalization/validation, and recompute affected households/totals. Verification is separate from saving.

Also provide manual transcription for unreadable cards. Product rule: never guess a field that the user can inspect in a crop.

Required pages: dashboard/upload, processing, results, searchable/filterable/paginated voters, households/members, review queue, calibration/debug view, and contract settings. All corresponding APIs must use consistent schemas/errors and correct HTTP status codes.

## Excel output

Create four sheets:

1. `Voter Details`: section/status, house, voters in house, serial, name, relationship, relative name, age, gender, EPIC, page/card, confidence, review status.
2. `House Summary`: section if needed, house, first voter serial/name/age, active voter count.
3. `Validation`: published contract, extracted value, difference, PASS/VARIANCE/NOT AVAILABLE for base/add/delete/net and genders.
4. `Review Audit`: record, field, source/extracted/corrected values, confidence, reason, status, timestamp.

Use bold headers, freeze panes, filters, sensible widths, a Hindi-capable font, text formatting for house/serial/EPIC, numeric ages, and stable sorting. Prefer verified static values over fragile formulas. Remember openpyxl does not calculate formulas.

After writing, reopen the workbook and assert sheet names, headers, row counts, Unicode values, data types, filters, and validation totals before enabling download.

## Security and errors

Validate PDF signature/extension, encrypted/empty/corrupt PDFs, upload/page limits, safe filenames, UUID paths, and resolved-path containment. Never expose arbitrary local paths or log full voter data. Serve images through job-scoped routes.

Deleting a job must remove database children and only the job-owned upload, pages, crops, debug images, and exports after verifying every resolved target is inside configured data roots.

Show actionable errors for invalid PDF, render failure, zero cards, bad calibration, OCR unavailable/failure, parser failure, interrupted processing, and export failure. Never swallow exceptions.

## Mandatory tests

Unit-test Hindi digits, house normalization/suffixes, age/gender/EPIC parsing, row-major ordering, primary voter selection, missing-house isolation, deleted-voter exclusion, duplicate detection, contract arithmetic, and path safety.

Integration-test:

- upload -> persisted job/status
- generated image-only PDF -> render -> known card boxes
- fake OCR -> parsing -> review flags -> households
- correction -> audit -> regrouping
- Excel generation and reopen verification
- deletion and filesystem cleanup
- unavailable OCR behavior

Tests must not download models. Add an opt-in real OCR smoke test that skips when models/sample data are absent.

## Delivery gates

Implement and verify in this exact order:

1. Repository audit, app boot, database/migrations, upload, persistent job/status.
2. Rendering, classification, calibration, card crops, numbered debug preview.
3. OCR health check and raw OCR persistence.
4. Parsing, normalization, contract validation, confidence/review reasons.
5. Working voter/household/review UI and APIs.
6. Verified Excel export.
7. Retry/recovery, deletion, error handling, documentation, full tests.

At each gate run relevant tests, start the server, exercise real routes, check logs, and verify database/files. Do not proceed while that gate fails. Report exactly what passed and what remains.

## Final deliverables

- Complete working source code in this repository.
- Bounded dependency versions for Windows and Linux.
- `.env.example`, migrations/database initialization, tools, and tests.
- README with PowerShell and Linux/macOS setup/run commands, PaddleOCR/model setup, CPU expectations, debug workflow, privacy, delete behavior, troubleshooting, and known limitations.
- Final verification report with commands and results.

If no real roll PDF exists in the repository, use a synthetic image-only fixture for automated tests, but explicitly say real-world detection/OCR accuracy is unverified and provide the exact command/workflow for testing a representative user PDF. Never invent accuracy percentages.
