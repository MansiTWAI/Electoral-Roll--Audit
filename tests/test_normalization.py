from app.services.normalization import normalize_epic, normalize_gender, normalize_house_number, normalize_house_result
from app.utils.hindi import normalize_digits

def test_hindi_digits():
    assert normalize_digits("१२३") == "123"
    assert normalize_digits("४५") == "45"
    assert normalize_digits("१२/१") == "12/1"

def test_house_number_preserves_separators():
    assert normalize_house_number(" १२ / १ ") == "12/1"
    assert normalize_house_number("०२") == "2"
    assert normalize_house_number("03") == "3"
    assert normalize_house_number("०२/०१-क") == "2/1K"
    assert normalize_house_number("मकान संख्या") is None
    assert normalize_house_number("-") is None

def test_gender_and_epic_normalization():
    assert normalize_gender("महिला") == "F"
    assert normalize_gender("पुरुष") == "M"
    assert normalize_epic("abc १२३४५६७") == "ABC1234567"

def test_house_normalization_is_auditable_and_preserves_meaning():
    assert normalize_house_number("१२/३A") == "12/3A"
    assert normalize_house_number("१२-क") == "12K"
    assert normalize_house_number("गली पीछे") == "गली पीछे"
    result = normalize_house_result("०२")
    assert result.normalized == "2"
    assert set(result.flags) == {"devanagari-digits-normalized", "leading-zero-removed"}
