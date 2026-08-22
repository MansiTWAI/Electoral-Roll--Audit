# OCR Pipeline Benchmark Report

Measured on the local 12-logical-CPU Windows machine using the real 20-page
Hindi electoral-roll PDF in `data/uploads`. No compatible NVIDIA GPU was
detected.

## Bottlenecks found before redesign

The cold one-page baseline profiler measured:

| Stage | Seconds |
|---|---:|
| OCR model + inference | 48.897 |
| Card detection | 1.843 |
| PDF rendering | 1.653 |
| Card PNG saving | 0.534 |
| Page PNG decoding | 0.416 |
| Parsing + validation | 0.007 |
| Total | 53.361 |

The exact pre-change six-worker production OCR call took 45.102 seconds for
27 cards. OCR was the dominant bottleneck; OpenCV detection and redundant
render/decode were second and third.

## Alternatives rejected by measurement

- Whole-page PaddleOCR: 56.429 seconds/page. Assignment quality was promising,
  but inference was slower because the 6563x8220 voter region was downscaled
  inside the detector.
- Detection-free Paddle field OCR: 51.908 seconds/page and corrupted Hindi
  output containing mixed Latin/Devanagari text. It was not safe to use.
- EasyOCR CPU: exceeded three minutes for one 27-card page and was terminated.
- Paddle oneDNN: fast in an earlier experiment but corrupted Devanagari; it
  remains disabled.
- Tesseract: not installed on this machine, so no valid local benchmark was
  possible.

## Implemented changes

- Caps each of six persistent Paddle workers at two CPU threads, preventing
  severe thread oversubscription.
- Initializes the OCR model once per persistent worker and logs the event.
- Automatically selects a compatible GPU when Paddle CUDA is available; CPU
  remains the safe fallback.
- Transfers lossless card images to workers in memory; no PNG files are read
  between processing stages.
- Saves only uncertain card images in normal production mode.
- Masks photo content by OCRing only the fixed text body plus serial/EPIC
  header fields.
- Skips non-voter pages using cheap grid geometry.
- Detects the first voter layout once and validates/reuses it on matching
  pages; the real 20-page test reused it on 15 later voter pages.
- Uses one bulk database transaction per completed page; SQLite WAL remains
  enabled.
- Persists total and per-page stage timings in each job.
- Uses weighted field-level confidence and a strict 3-letter/7-digit EPIC
  structure. Uncertain values go to review instead of being silently fixed.
- Exposes `verified` (default) and `fast` processing modes.
- Adds `python tools/benchmark.py sample.pdf` with optional manually verified
  ground truth.

## After: full 20-page CPU benchmark

| Stage | Seconds |
|---|---:|
| PDF rendering | 5.6774 |
| Page preprocessing/in-memory encoding | 15.6879 |
| Card detection/layout verification | 6.3952 |
| OCR inference | 244.8449 |
| Parsing | 2.5052 |
| Database | 0.2224 |
| Review-image saving | 2.3959 |
| Validation | 0.0184 |
| Excel generation | 0.4998 |
| **Total processing** | **275.4702** |

- Pages: 20
- Voters detected: 432
- Average: 13.7735 seconds/PDF page
- Average: 0.6377 seconds/voter
- Throughput: 1.5682 voters/second
- Auto-accepted: 329 (76.16%)
- Needs review: 103 (23.84%)
- OCR model initializations: six, exactly once in each persistent CPU worker

This is about 92% faster than the user's reported one-hour run. It meets the
10–20 seconds/page requirement, but the measured 4m35s total does not meet the
newer preferred 1–3 minute CPU goal. OCR remains 88.9% of total runtime.

## Accuracy check

The checked ground-truth fixture currently contains three manually read cards
(21 field values). The final 300-DPI verified configuration scored 100% on
serial, name, relative name, normalized house, age, gender, and EPIC for that
fixture. This is a small regression fixture, not a claim of population-level
OCR accuracy. Expanding it to 100 representative manually verified cards is
still required for a statistically useful field-accuracy report.

## Latest integrity-first benchmark (slot manifest enabled)

Measured on the same real 20-page PDF after expected-slot manifests, partial
short-page detection, explicit OCR-failure records, anomaly generation, and
the auditable workbook were enabled:

- Pages: 20 (17 voter, 3 non-voter)
- Expected card slots: 477
- Accounted card slots: 477
- Structural coverage: 100.00%
- Total processing time: 311.1581 seconds
- Average: 15.5579 seconds/PDF page
- Throughput: 1.533 voters/second
- OCR model initializations: 6 persistent CPU workers
- Targeted retry records on this clean-header sample: 0

The detector now retains the previously omitted three-card top row and exact
27/28-card partial endings. A separate one-page ground-truth run retained
30/30 slots, had zero
OCR-failed slots, and scored 100% on all 21 manually checked field values
across three cards. This fixture is too small for a population-level accuracy
claim; `tools/benchmark_accuracy.py` reports actual values when a larger
manually verified manifest is supplied.

## Recommended production settings

- Mode: `verified`
- DPI: 300
- OCR workers: 6
- CPU threads per OCR worker: 2
- OCR batch size: 16
- Layout reuse: enabled
- Photo masking/text-region OCR: enabled
- Debug image saving: disabled
- Review threshold: 0.80

For a reliable sub-three-minute total on this document, use a compatible
Paddle CUDA GPU or deploy a supported Linux/WSL high-performance inference
backend and re-run the same ground-truth benchmark before switching defaults.

## Render Free stabilization benchmark (2026-08-23)

The exact low-memory profile was measured on the same real 20-page PDF:
150 DPI, CPU, one OCR worker, one concurrent job, batch size 1, no debug or
intermediate images.

- Pages processed: 20/20 (17 voter, 3 non-voter)
- Expected/accounted slots: 477/477 (100% structural coverage)
- OCR-failed slots: 0
- Total time: 968.5142 seconds (48.4257 seconds/PDF page)
- OCR inference: 937.7128 seconds
- OCR model initializations: 1
- Peak process RSS observed through the page heartbeat: at least 991.5 MB
- Final status: `review_required` (129 records; 27.04%)
- Process restarts / HTTP 502 during the local run: 0 / 0

The benchmark did not include a complete manually verified ground-truth
manifest, so it proves structural coverage, not field-level accuracy. No
claim of 100% OCR accuracy is made.

A separate final one-page memory benchmark measured 80.5 MB baseline, 495.5 MB
after model load (+415.0 MB), 705.7 MB peak, and 576.6 MB after cleanup.
The full run's higher peak demonstrates retained native OCR allocator/cache
memory across pages. Render Free's 512 MB limit is therefore not viable for
this provider. The minimum observed process requirement is 991.5 MB; normal
runtime headroom is additional to that measured process peak.
