import re
from dataclasses import dataclass
from typing import Any
from app.utils.hindi import normalize_digits

RELATIONSHIPS = {"पिता": "father", "पिताः": "father", "पति": "husband", "माता": "mother", "अन्य": "other"}
GENDERS = {"पुरुष": "M", "पु०": "M", "male": "M", "महिला": "F", "स्त्री": "F", "female": "F", "अन्य": "O", "other": "O"}
HOUSE_SUFFIXES = [
    ("एफ", "F"), ("आई", "I"), ("कै", "K"), ("के", "K"), ("खा", "KH"),
    ("बी", "B"), ("सी", "C"), ("डी", "D"), ("दृ", "DR"), ("ए", "A"),
    ("अ", "A"), ("ब", "B"), ("द", "D"), ("इ", "E"), ("ई", "E"),
    ("फ", "F"), ("ग", "G"), ("घ", "GH"), ("ज", "J"), ("झ", "JH"),
    ("क", "K"), ("ख", "KH"), ("ल", "L"), ("स", "S"), ("च", "CH"), ("छ", "CHH"),
]


@dataclass(frozen=True)
class HouseResult:
    raw: str | None
    normalized: str | None
    flags: tuple[str, ...]
    is_numeric: bool
    ambiguous: bool

def clean_value(value: str | None) -> str | None:
    if value is None:
        return None
    value = re.sub(r"\s+", " ", value).strip(" :।|\t")
    return value or None

def normalize_house_number(value: str | None) -> str | None:
    return normalize_house_result(value).normalized


def normalize_house_number_detailed(value: str | None) -> tuple[str | None, bool, bool]:
    result = normalize_house_result(value)
    return result.normalized, result.is_numeric, result.ambiguous


def normalize_house_result(value: str | None) -> HouseResult:
    raw = clean_value(value)
    if not raw or raw.casefold() in {"-", "n/a", "na", "लागू नहीं"}:
        return HouseResult(raw, None, ("missing-house",), False, False)
    working = re.sub(r"^(?:मकान|गृह|घर)\s*(?:संख्या|नंबर)?\s*[:：-]?\s*", "", raw).strip()
    if not working:
        return HouseResult(raw, None, ("missing-house",), False, False)
    translated = normalize_digits(working)
    flags: list[str] = []
    if translated != working:
        flags.append("devanagari-digits-normalized")
    match = re.match(r"^(\d+)(.*)$", translated)
    if not match:
        return HouseResult(raw, raw, ("free-text-house", "unchanged-house"), False, False)
    number, remainder = match.groups(); output: list[str] = []; index = 0
    stripped_number = number.lstrip("0") or "0"
    if stripped_number != number:
        flags.append("leading-zero-removed")
    while index < len(remainder):
        char = remainder[index]
        if char.isspace() or char == ")": index += 1; continue
        if char in "-/":
            cursor = index + 1
            while cursor < len(remainder) and remainder[cursor].isspace(): cursor += 1
            if cursor < len(remainder) and remainder[cursor].isdigit():
                output.append("/")
                if char == "-": flags.append("digit-subunit-separator-normalized")
            elif cursor < len(remainder):
                flags.append("letter-separator-removed")
            index = cursor; continue
        if char.isdigit(): output.append(char); index += 1; continue
        if char.isascii() and char.isalpha(): output.append(char.upper()); index += 1; continue
        token = next(((source, target) for source, target in HOUSE_SUFFIXES if remainder.startswith(source, index)), None)
        if token is None:
            return HouseResult(raw, raw, tuple(dict.fromkeys([*flags, "unmapped-suffix", "unchanged-house"])), False, True)
        output.append(token[1]); index += len(token[0]); flags.append(f"suffix-mapped:{token[0]}->{token[1]}")
    normalized = stripped_number + "".join(output)
    normalized = re.sub(r"/(0+)(\d+)", lambda item: "/" + str(int(item.group(1) + item.group(2))), normalized)
    if normalized == raw:
        flags.append("unchanged-house")
    return HouseResult(raw, normalized, tuple(dict.fromkeys(flags or ["unchanged-house"])), True, False)

def normalize_gender(value: str | None) -> str | None:
    if not value:
        return None
    low = clean_value(value)
    for label, code in GENDERS.items():
        if low and label.casefold() in low.casefold():
            return code
    return low if low in {"M", "F", "O", "U"} else "U"

def normalize_epic(value: str | None) -> str | None:
    value = clean_value(value)
    return re.sub(r"\s+", "", normalize_digits(value)).upper() if value else None

def normalize_voter(parsed: dict[str, Any]) -> dict[str, Any]:
    result = dict(parsed)
    for key in ("serial_number", "age"):
        if result.get(key) is not None:
            result[key] = normalize_digits(str(result[key]))
    result["house_number_raw"] = clean_value(result.get("house_number"))
    house_result = normalize_house_result(result.get("house_number"))
    result["house_number_normalized"] = house_result.normalized
    result["house_is_numeric"] = house_result.is_numeric
    result["house_ambiguous"] = house_result.ambiguous
    result["house_normalization_flags"] = list(house_result.flags)
    result["gender"] = normalize_gender(result.get("gender"))
    result["epic_number"] = normalize_epic(result.get("epic_number"))
    relationship = result.get("relationship_type")
    result["relationship_type"] = RELATIONSHIPS.get(relationship, relationship)
    try:
        result["age"] = int(result["age"]) if result.get("age") else None
    except ValueError:
        result["age"] = None
    return result
