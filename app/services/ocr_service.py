from dataclasses import asdict, dataclass
from functools import lru_cache
import os
import re
from threading import Lock
from typing import Any, Protocol
import logging
import cv2
import numpy as np
from app.utils.hindi import normalize_digits
from app.config import get_settings
from app.services.runtime_monitor import enforce_memory_limit, log_memory

logger = logging.getLogger(__name__)
OCR_MODEL_INITIALIZATION_COUNT = 0
_ocr_engine: Any | None = None
_ocr_engine_language: str | None = None
_engine_lock = Lock()
_ocr_rss_before_mb: float | None = None
_ocr_rss_after_mb: float | None = None


def _configure_paddle_environment() -> None:
    """Configure and create the Paddle cache only when OCR is requested."""
    paddle_home = get_settings().data_dir / "paddle"
    configured = os.getenv("PADDLE_HOME")
    if configured:
        from pathlib import Path
        paddle_home = Path(configured)
    paddle_home.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PADDLE_HOME", str(paddle_home.resolve()))
    os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str((paddle_home / "paddlex").resolve()))
    os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "False")
    os.environ.setdefault("FLAGS_use_mkldnn", "0")


@lru_cache(maxsize=1)
def ocr_device() -> str:
    # CPU is deterministic and avoids importing the heavy Paddle runtime before
    # the memory guard. GPU discovery remains available with OCR_DEVICE=auto.
    requested = os.getenv("OCR_DEVICE", "cpu").strip().lower()
    if requested != "auto":
        return requested
    try:
        import paddle
        if paddle.device.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
            return "gpu:0"
    except Exception:
        pass
    return "cpu"

@dataclass
class OCRSegment:
    text: str
    confidence: float
    box: list[list[float]]
    source: str = "initial"
    retry_attempted: bool = False

def _engine(language: str) -> Any:
    global OCR_MODEL_INITIALIZATION_COUNT, _ocr_engine, _ocr_engine_language, _ocr_rss_before_mb, _ocr_rss_after_mb
    if _ocr_engine is not None:
        if language != _ocr_engine_language:
            raise RuntimeError(f"OCR is already initialized for {_ocr_engine_language}, not {language}")
        return _ocr_engine
    with _engine_lock:
        if _ocr_engine is not None:
            return _ocr_engine
        settings = get_settings()
        if settings.ocr_provider != "paddleocr":
            raise RuntimeError(f"Unsupported OCR_PROVIDER={settings.ocr_provider!r}")
        before = enforce_memory_limit("before_ocr_init", reserve_mb=settings.ocr_init_reserve_mb)
        _configure_paddle_environment()
        try:
            from paddleocr import PaddleOCR
        except ImportError as exc:
            raise RuntimeError("PaddleOCR is not installed. Run: pip install paddleocr paddlepaddle") from exc
        options: dict[str, Any] = {
            "lang": language,
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
            "cpu_threads": max(1, settings.ocr_cpu_threads),
            "device": ocr_device(),
        }
        logger.info("Initializing OCR provider paddleocr options=%s", options)
        try:
            engine = PaddleOCR(
                text_detection_model_name="PP-OCRv5_mobile_det",
                text_recognition_model_name="devanagari_PP-OCRv5_mobile_rec",
                **options,
            )
        except TypeError:
            engine = PaddleOCR(**options)
        _ocr_engine = engine
        _ocr_engine_language = language
        OCR_MODEL_INITIALIZATION_COUNT += 1
        after = log_memory("after_ocr_init")
        _ocr_rss_before_mb = float(before["rss_mb"])
        _ocr_rss_after_mb = float(after["rss_mb"])
        logger.info("OCR provider initialized count=%d rss_increase=%.1fMB", OCR_MODEL_INITIALIZATION_COUNT, _ocr_rss_after_mb - _ocr_rss_before_mb)
        return engine


def ocr_runtime_metrics() -> dict[str, int | bool | str | None]:
    return {
        "ocr_loaded": _ocr_engine is not None,
        "ocr_model_initialization_count": OCR_MODEL_INITIALIZATION_COUNT,
        "ocr_language": _ocr_engine_language,
        "ocr_provider": get_settings().ocr_provider,
        "ocr_model_rss_increase_mb": round(_ocr_rss_after_mb - _ocr_rss_before_mb, 1) if _ocr_rss_before_mb is not None and _ocr_rss_after_mb is not None else None,
    }


def _reset_ocr_runtime_for_tests() -> None:
    global OCR_MODEL_INITIALIZATION_COUNT, _ocr_engine, _ocr_engine_language, _ocr_rss_before_mb, _ocr_rss_after_mb
    with _engine_lock:
        _ocr_engine = None
        _ocr_engine_language = None
        _ocr_rss_before_mb = None
        _ocr_rss_after_mb = None
        OCR_MODEL_INITIALIZATION_COUNT = 0

def _three_channel(image: Any) -> Any:
    """PaddleOCR 3.x detection expects a three-channel image."""
    if getattr(image, "ndim", None) == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return image


def _segments_from_result(result: Any) -> list[OCRSegment]:
    segments: list[OCRSegment] = []
    # PaddleOCR 2.x representation.
    for page in result or []:
        if isinstance(page, list):
            for line in page:
                if isinstance(line, list) and len(line) == 2 and isinstance(line[1], (list, tuple)):
                    segments.append(OCRSegment(str(line[1][0]), float(line[1][1]), line[0]))
        elif hasattr(page, "json"):
            data = page.json.get("res", page.json)
            for box, text, score in zip(data.get("rec_polys", []), data.get("rec_texts", []), data.get("rec_scores", [])):
                segments.append(OCRSegment(str(text), float(score), box.tolist() if hasattr(box, "tolist") else box))
    return segments


def _run_paddle_ocr(image: Any, language: str = "hi") -> list[OCRSegment]:
    engine = _engine(language)
    image = _three_channel(image)
    result = engine.predict(image) if hasattr(engine, "predict") else engine.ocr(image, cls=True)
    return _segments_from_result(result)


def _run_paddle_ocr_batch(images: list[Any], language: str = "hi") -> list[list[OCRSegment]]:
    """Run one Paddle pipeline call for a page of cards when API 3.x supports it."""
    if not images:
        return []
    engine = _engine(language)
    prepared = [_three_channel(image) for image in images]
    if not hasattr(engine, "predict"):
        return [_run_paddle_ocr(image, language) for image in prepared]
    pages = list(engine.predict(prepared))
    if len(pages) != len(prepared):
        raise RuntimeError(f"OCR batch returned {len(pages)} results for {len(prepared)} cards")
    return [_segments_from_result([page]) for page in pages]

class OCRAdapter(Protocol):
    def extract(self, image: Any) -> list[OCRSegment]: ...
    def extract_many(self, images: list[Any]) -> list[list[OCRSegment]]: ...
    def health(self) -> dict[str, str | bool]: ...

class PaddleOCRAdapter:
    def __init__(self, language: str = "hi") -> None: self.language = language
    def extract(self, image: Any) -> list[OCRSegment]: return _run_paddle_ocr(image, self.language)
    def extract_many(self, images: list[Any]) -> list[list[OCRSegment]]: return _run_paddle_ocr_batch(images, self.language)
    def health(self) -> dict[str, str | bool]:
        try: _engine(self.language); return {"available":True,"adapter":"paddleocr","device":ocr_device(),"message":f"Hindi OCR ready ({ocr_device()})"}
        except Exception as exc: return {"available":False,"adapter":"paddleocr","message":str(exc)}

@lru_cache(maxsize=4)
def get_ocr_adapter(language: str = "hi") -> OCRAdapter:
    return PaddleOCRAdapter(language)

def run_ocr(image: Any, language: str = "hi") -> list[OCRSegment]:
    return get_ocr_adapter(language).extract(image)


def run_ocr_batch(images: list[Any], language: str = "hi") -> list[list[OCRSegment]]:
    adapter = get_ocr_adapter(language)
    extract_many = getattr(adapter, "extract_many", None)
    if extract_many is not None:
        return extract_many(images)
    # Deterministic fake/legacy adapters only need to implement extract.
    return [adapter.extract(image) for image in images]

def recognize_text_crop(image: Any, language: str = "hi") -> OCRSegment | None:
    """Recognize one already-isolated text line (used for serial boxes)."""
    engine = _engine(language)
    pipeline = getattr(getattr(engine, "paddlex_pipeline", None), "_pipeline", None)
    recognizer = getattr(pipeline, "text_rec_model", None)
    if recognizer is not None:
        results = list(recognizer([image]))
        if results:
            result = results[0]
            text_value = result["rec_text"]
            if isinstance(text_value, (list, tuple)) and not isinstance(text_value, str):
                text_value = text_value[0] if text_value else ""
            score_values = np.asarray(result["rec_score"], dtype=float).ravel()
            score = float(score_values[0]) if score_values.size else 0.0
            return OCRSegment(str(text_value), score, [])
    segments = run_ocr(image, language)
    return max(segments, key=lambda segment: segment.confidence, default=None)


def recognize_text_crops(images: list[Any], language: str = "hi") -> list[OCRSegment | None]:
    """Batch-recognize isolated serial-number boxes without text detection."""
    if not images:
        return []
    engine = _engine(language)
    pipeline = getattr(getattr(engine, "paddlex_pipeline", None), "_pipeline", None)
    recognizer = getattr(pipeline, "text_rec_model", None)
    if recognizer is None:
        return [recognize_text_crop(image, language) for image in images]
    # Paddle defaults to single-item recognition here. A moderate batch keeps
    # memory bounded while substantially improving CPU throughput.
    batch_size = max(1, int(os.getenv("OCR_BATCH_SIZE", "16")))
    raw_results = list(recognizer(images, batch_size=min(batch_size, len(images))))
    if len(raw_results) != len(images):
        raise RuntimeError(f"Serial OCR returned {len(raw_results)} results for {len(images)} cards")
    output: list[OCRSegment | None] = []
    for result in raw_results:
        text_value = result["rec_text"]
        if isinstance(text_value, (list, tuple)) and not isinstance(text_value, str):
            text_value = text_value[0] if text_value else ""
        scores = np.asarray(result["rec_score"], dtype=float).ravel()
        score = float(scores[0]) if scores.size else 0.0
        output.append(OCRSegment(str(text_value), score, []))
    return output


# Relative serial and EPIC regions in the standard ECI voter card. These two
# Latin/numeric fields are reliable with direct recognition. Hindi detail rows
# use detection on a compact body crop so the detector can rectify each line.
CARD_FIELD_REGIONS = (
    (0.18, 0.43, 0.00, 0.20),  # serial
    (0.62, 1.00, 0.00, 0.20),  # EPIC
)


def _recognize_card_images(images: list[Any], language: str = "hi") -> list[list[OCRSegment]]:
    """OCR already-decoded standard voter-card images."""
    crops: list[Any] = []
    boxes: list[list[list[float]]] = []
    body_crops: list[Any] = []
    for image in images:
        height, width = image.shape[:2]
        for x1, x2, y1, y2 in CARD_FIELD_REGIONS:
            left, right = round(width * x1), round(width * x2)
            top, bottom = round(height * y1), round(height * y2)
            field_crop = image[top:bottom, left:right]
            # At the faster 216-DPI page render, enlarge only the compact
            # serial/EPIC header fields to the recognizer's reliable scale.
            # The Hindi body already has its own bounded resize below.
            if field_crop.shape[0] < 160:
                scale = 160 / max(1, field_crop.shape[0])
                field_crop = cv2.resize(field_crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            crops.append(field_crop)
            boxes.append([[left, top], [right, top], [right, bottom], [left, bottom]])
        body = image[round(height * 0.16):round(height * 0.76), 0:round(width * 0.48)]
        if body.shape[1] > 700:
            body = cv2.resize(body, (700, round(body.shape[0] * 700 / body.shape[1])), interpolation=cv2.INTER_AREA)
        body_crops.append(body)
    recognized = recognize_text_crops(crops, language)
    retry_indexes: list[int] = []
    retry_crops: list[Any] = []
    for index, result in enumerate(recognized):
        value = re.sub(r"\s+", "", normalize_digits(result.text if result else "")).upper()
        field_index = index % len(CARD_FIELD_REGIONS)
        valid = bool(re.fullmatch(r"\d{1,5}", value)) if field_index == 0 else bool(re.fullmatch(r"[A-Z]{3}\d{7}", value))
        # Retry only genuinely weak header reads. Structurally suspicious but
        # confident text is disclosed for review instead of doubling OCR cost.
        if not result or not result.text.strip() or (not valid and result.confidence < 0.45):
            gray = cv2.cvtColor(crops[index], cv2.COLOR_BGR2GRAY) if crops[index].ndim == 3 else crops[index]
            retry_indexes.append(index)
            thresholded = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
            retry_crops.append(cv2.cvtColor(thresholded, cv2.COLOR_GRAY2BGR))
    if retry_crops:
        alternatives = recognize_text_crops(retry_crops, language)
        for index, alternative in zip(retry_indexes, alternatives, strict=True):
            current = recognized[index]
            field_index = index % len(CARD_FIELD_REGIONS)
            value = re.sub(r"\s+", "", normalize_digits(alternative.text if alternative else "")).upper()
            valid = bool(re.fullmatch(r"\d{1,5}", value)) if field_index == 0 else bool(re.fullmatch(r"[A-Z]{3}\d{7}", value))
            chosen = alternative if valid and (current is None or alternative.confidence >= current.confidence) else current
            if chosen is not None:
                recognized[index] = OCRSegment(chosen.text, chosen.confidence, chosen.box, "targeted_retry" if chosen is alternative else chosen.source, True)
    body_segments = _run_paddle_ocr_batch(body_crops, language)
    per_card: list[list[OCRSegment]] = []
    fields = len(CARD_FIELD_REGIONS)
    for card_number, start in enumerate(range(0, len(recognized), fields)):
        segments: list[OCRSegment] = []
        for offset, result in enumerate(recognized[start:start + fields]):
            if result and result.text.strip():
                segments.append(OCRSegment(result.text.strip(), result.confidence, boxes[start + offset], result.source, result.retry_attempted))
        segments.extend(body_segments[card_number])
        per_card.append(segments)
    return per_card


def recognize_card_bytes(encoded_cards: list[bytes], language: str = "hi") -> list[list[OCRSegment]]:
    """Subprocess-safe in-memory card OCR; avoids write/read PNG stages."""
    images = []
    for encoded in encoded_cards:
        image = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("Could not decode in-memory voter card")
        images.append(image)
    enforce_memory_limit("before_ocr_inference")
    try:
        return _recognize_card_images(images, language)
    finally:
        images.clear()
        log_memory("after_ocr_inference")


def recognize_card_paths(card_paths: list[str], language: str = "hi") -> list[list[OCRSegment]]:
    """Compatibility entry point used by diagnostics and existing callers."""
    images = []
    for path in card_paths:
        image = cv2.imread(path)
        if image is None:
            raise RuntimeError(f"Could not read voter card {path}")
        images.append(image)
    return _recognize_card_images(images, language)

def serialize_segments(segments: list[OCRSegment]) -> list[dict[str, Any]]:
    return [asdict(segment) for segment in segments]
