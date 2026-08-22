import re
from collections import Counter
from typing import Any, Iterable

EPIC_PATTERN = re.compile(r"^[A-Z]{3}[0-9]{7}$")

def validate_voter(data: dict[str, Any], review_threshold: float = 0.80) -> dict[str, Any]:
    confidence = data.get("confidences", {})
    reasons: list[str] = []
    for field, label in (("serial_number", "Missing serial number"), ("name", "Missing voter name"), ("house_number_normalized", "Missing house number"), ("age", "Missing age"), ("gender", "Unrecognized gender"), ("epic_number", "Missing EPIC number")):
        if data.get(field) in (None, ""): reasons.append(label)
    if data.get("age") is not None and not 18 <= data["age"] <= 120: reasons.append("Suspicious age")
    if data.get("house_ambiguous"): reasons.append("Ambiguous house-number grouping")
    epic = data.get("epic_number")
    if epic and not EPIC_PATTERN.fullmatch(epic): reasons.append("Invalid or possible EPIC OCR ambiguity")
    if epic and re.search(r"[OISB]", epic[2:]): reasons.append("Possible EPIC OCR ambiguity")
    field_scores = {
        "serial_confidence": float(confidence.get("serial_number", 0)),
        "name_confidence": float(confidence.get("name", 0)),
        "relative_confidence": float(confidence.get("relative_name", 0)),
        "house_confidence": float(confidence.get("house_number", 0)),
        "age_confidence": float(confidence.get("age", 0)),
        "gender_confidence": float(confidence.get("gender", confidence.get("age", 0))),
        "epic_confidence": float(confidence.get("epic_number", 0)),
    }
    weights = {"serial_confidence": 1.4, "name_confidence": 1.5, "relative_confidence": 0.8,
               "house_confidence": 1.5, "age_confidence": 0.8, "gender_confidence": 0.5,
               "epic_confidence": 1.0}
    present_scores = [(score, weights[key]) for key, score in field_scores.items() if score > 0]
    overall = sum(score * weight for score, weight in present_scores) / sum(weight for _, weight in present_scores) if present_scores else 0.0
    critical_low = any(field_scores[key] and field_scores[key] < review_threshold for key in ("serial_confidence", "name_confidence", "house_confidence"))
    if overall < review_threshold or critical_low: reasons.append("Low OCR confidence")
    return {**data, **field_scores, "overall_confidence": overall, "needs_review": bool(reasons), "review_reason": "; ".join(dict.fromkeys(reasons)) or None}

def duplicate_serials(records: Iterable[Any]) -> set[str]:
    values = [str(record.serial_number) for record in records if record.serial_number]
    return {value for value, count in Counter(values).items() if count > 1}

def duplicate_epics(records: Iterable[Any]) -> set[str]:
    values = [str(record.epic_number) for record in records if record.epic_number]
    return {value for value, count in Counter(values).items() if count > 1}

def apply_serial_validation(records: list[Any]) -> None:
    duplicates = duplicate_serials(records)
    duplicate_epic_values = duplicate_epics(records)
    for record in records:
        if record.serial_number in duplicates:
            reason = "Duplicate serial number"
            record.review_reason = f"{record.review_reason}; {reason}" if record.review_reason else reason
            record.needs_review = True
        if record.epic_number in duplicate_epic_values:
            reason = "Duplicate EPIC retained for audit"
            record.review_reason = f"{record.review_reason}; {reason}" if record.review_reason else reason
            record.needs_review = True


def recover_missing_serials(records: list[Any]) -> int:
    """Recover only serials mathematically fixed by neighboring roll order.

    Inferred values remain marked for human review; no ambiguous value is
    invented. Sections are handled independently because additions can restart
    numbering.
    """
    recovered = 0
    sections: dict[str, list[Any]] = {}
    for record in sorted(records, key=lambda item: (item.page_number, item.card_index)):
        sections.setdefault(getattr(record, "section_type", "base"), []).append(record)
    for rows in sections.values():
        anchors = [(index, int(row.serial_number)) for index, row in enumerate(rows)
                   if row.serial_number and str(row.serial_number).isdigit()]
        if not anchors:
            continue
        first_index, first_value = anchors[0]
        if first_index and first_value == first_index + 1:
            for index in range(first_index):
                rows[index].serial_number = str(index + 1)
                recovered += 1
        for (left_index, left_value), (right_index, right_value) in zip(anchors, anchors[1:]):
            missing = right_index - left_index - 1
            if missing > 0 and right_value - left_value == missing + 1:
                for offset in range(1, missing + 1):
                    row = rows[left_index + offset]
                    if not row.serial_number:
                        row.serial_number = str(left_value + offset)
                        recovered += 1
        for row in rows:
            if row.serial_number and not getattr(row, "is_reviewed", False):
                # Only tag rows that were actually inferred (no source
                # confidence is stored for a missing serial).
                original = getattr(row, "original_fields_json", None) or "{}"
                if '"serial_number"' not in original:
                    reason = "Serial inferred from contiguous PDF order; verify against card"
                    row.review_reason = f"{row.review_reason}; {reason}" if row.review_reason else reason
                    row.needs_review = True
    return recovered
