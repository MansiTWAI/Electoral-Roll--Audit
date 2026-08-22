import re
from typing import Any
from app.services.ocr_service import OCRSegment
from app.utils.hindi import normalize_digits

LABEL_SPLIT = re.compile(r"[:：|]")
EPIC_RE = re.compile(r"\b[A-Z]{2,4}\s*\d{5,10}\b", re.I)

def _value(line: str) -> str:
    parts = LABEL_SPLIT.split(line, maxsplit=1)
    return parts[-1].strip(" .।-")

def parse_voter_card(segments: list[OCRSegment]) -> dict[str, Any]:
    result: dict[str, Any] = {"confidences": {}}
    for segment in segments:
        text, normalized = segment.text.strip(), normalize_digits(segment.text.strip())
        lower = text.casefold()
        if ("मतदाता" in text and "नाम" in text) or re.match(r"^नाम\s*[:：]", text):
            result["name_raw"] = result["name"] = _value(text); result["confidences"]["name"] = segment.confidence
        elif "पिता" in text or "पति" in text or "माता" in text:
            relation = "पिता" if "पिता" in text else "पति" if "पति" in text else "माता"
            result["relationship_raw"] = relation; result["relationship_type"] = relation; result["relative_raw"] = result["relative_name"] = _value(text); result["confidences"]["relative_name"] = segment.confidence
        elif any(label in text for label in ("मकान", "गृह", "घर संख्या")):
            result["house_raw"] = result["house_number"] = _value(text); result["confidences"]["house_number"] = segment.confidence
        elif "आयु" in text or "उम्र" in text:
            match = re.search(r"\d{1,3}", normalized)
            if match: result["age_raw"] = match.group(); result["age"] = match.group(); result["confidences"]["age"] = segment.confidence
        if "लिंग" in text or any(g in text for g in ("पुरुष", "महिला")):
            result["gender"] = "महिला" if "महिला" in text else "पुरुष" if "पुरुष" in text else _value(text)
            result["gender_raw"] = result["gender"]
            result["confidences"]["gender"] = segment.confidence
        epic = EPIC_RE.search(normalized.upper())
        if epic:
            result["epic_raw"] = epic.group(); result["epic_number"] = epic.group(); result["confidences"]["epic_number"] = segment.confidence
        if "क्रम" in text or "संख्या" in text and "मकान" not in text:
            match = re.search(r"\b\d{1,5}\b", normalized)
            if match and "serial_number" not in result: result["serial_raw"] = match.group(); result["serial_number"] = match.group(); result["confidences"]["serial_number"] = segment.confidence
        elif re.fullmatch(r"\d{1,5}", normalized) and "serial_number" not in result:
            result["serial_raw"] = text; result["serial_number"] = normalized; result["confidences"]["serial_number"] = segment.confidence
    if "serial_number" not in result and segments:
        match = re.search(r"\b\d{1,5}\b", normalize_digits(segments[0].text))
        if match: result["serial_raw"] = segments[0].text; result["serial_number"] = match.group(); result["confidences"]["serial_number"] = segments[0].confidence
    return result
