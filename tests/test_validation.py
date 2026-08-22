from types import SimpleNamespace
from app.services.validation import duplicate_serials, validate_voter

def valid(age=45):
    return {"serial_number":"1","name":"रमेश","house_number_normalized":"12","age":age,"gender":"M","epic_number":"ABC1234567","confidences":{"name":.95,"house_number":.96,"age":.99,"epic_number":.97}}

def test_age_validation():
    assert validate_voter(valid())["needs_review"] is False
    assert "Suspicious age" in validate_voter(valid(241))["review_reason"]

def test_missing_house_number():
    data=valid(); data["house_number_normalized"]=None
    assert "Missing house number" in validate_voter(data)["review_reason"]

def test_duplicate_serial_detection():
    rows=[SimpleNamespace(serial_number="1"),SimpleNamespace(serial_number="1"),SimpleNamespace(serial_number="2")]
    assert duplicate_serials(rows) == {"1"}
