from app.services.normalization import normalize_voter
from app.services.ocr_service import OCRSegment
from app.services.voter_parser import parse_voter_card


def segment(text: str, confidence: float = 0.95) -> OCRSegment:
    return OCRSegment(text=text, confidence=confidence, box=[])


def test_realistic_hindi_card_parsing():
    parsed = parse_voter_card([
        segment("ULT1160126", 0.99),
        segment("६"),
        segment("नाम : राज कुमार"),
        segment("माता का नाम: पूनम देवी"),
        segment("मकान संख्या : ०२"),
        segment("आयु: २४ लिंग : पुरुष"),
    ])
    voter = normalize_voter(parsed)
    assert voter["serial_number"] == "6"
    assert voter["name"] == "राज कुमार"
    assert voter["relative_name"] == "पूनम देवी"
    assert voter["relationship_type"] == "mother"
    assert voter["house_number_normalized"] == "2"
    assert voter["age"] == 24
    assert voter["gender"] == "M"
    assert voter["epic_number"] == "ULT1160126"
