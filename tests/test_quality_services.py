from types import SimpleNamespace
import pytest

from app.services.contract_service import compare_contract, validate_contract_values
from app.services.household_service import group_households
from app.services.normalization import normalize_house_number_detailed
from app.services.ocr_service import PaddleOCRAdapter
from app.services.processing_service import _serial_sequence_is_reliable
from app.services.validation import duplicate_epics, recover_missing_serials
from app.utils.files import ensure_within


def test_conservative_house_suffix_and_ambiguity():
    assert normalize_house_number_detailed("००२-ख") == ("2KH", True, False)
    assert normalize_house_number_detailed("293/01") == ("293/1", True, False)
    assert normalize_house_number_detailed("बस्ती ०२") == ("बस्ती ०२", False, False)
    assert normalize_house_number_detailed("12-ञ") == ("12-ञ", False, True)


def test_deleted_voter_excluded_and_sections_do_not_merge():
    rows = [
        SimpleNamespace(house_number_normalized="2",serial_number="1",name="A",age=30,section_type="base",is_active=True,status_marker=None),
        SimpleNamespace(house_number_normalized="2",serial_number="2",name="B",age=31,section_type="base",is_active=False,status_marker="DELETED-E"),
        SimpleNamespace(house_number_normalized="2",serial_number="1",name="C",age=22,section_type="addition",is_active=True,status_marker="ADD"),
    ]
    households = group_households(rows)
    assert [(item.section_type,item.total_voters) for item in households] == [("addition",1),("base",1)]


def test_duplicate_epics_retained_and_detected():
    rows=[SimpleNamespace(epic_number="ABC1234567"),SimpleNamespace(epic_number="ABC1234567")]
    assert duplicate_epics(rows) == {"ABC1234567"}


def test_contract_arithmetic_and_variance():
    values={"base_m":2,"base_f":1,"base_t":0,"base_total":3,"add_m":1,"add_f":0,"add_t":0,"add_total":1,"del_m":0,"del_f":1,"del_t":0,"del_total":1,"net_m":3,"net_f":0,"net_t":0,"net_total":3}
    assert validate_contract_values(values) == []
    values["net_total"] = 4
    assert validate_contract_values(values)
    contract=SimpleNamespace(base_m=2,base_f=1,base_t=0,base_total=3,add_m=None,add_f=None,add_t=None,add_total=None,del_m=None,del_f=None,del_t=None,del_total=None,net_m=None,net_f=None,net_t=None,net_total=None)
    rows=[SimpleNamespace(section_type="base",gender="M"),SimpleNamespace(section_type="base",gender="F")]
    checks={check.metric:check.status for check in compare_contract(contract,rows)}
    assert checks["base_m"] == "VARIANCE" and checks["base_f"] == "PASS"


def test_path_containment(tmp_path):
    root=tmp_path/"root"; root.mkdir(); inside=root/"file"; inside.write_text("x")
    assert ensure_within(inside,root) == inside.resolve()
    with pytest.raises(ValueError): ensure_within(tmp_path/"outside",root)


def test_unavailable_ocr_health_is_actionable(monkeypatch):
    def unavailable(_language): raise RuntimeError("install paddleocr paddlepaddle")
    monkeypatch.setattr("app.services.ocr_service._engine",unavailable)
    health=PaddleOCRAdapter().health()
    assert health["available"] is False and "install" in str(health["message"])


def test_serial_fast_path_requires_contiguous_high_confidence_sequence():
    good = [{"serial_number": str(value), "confidences": {"serial_number": .91}} for value in range(4, 31)]
    assert _serial_sequence_is_reliable(good)
    gap = [dict(item) for item in good]
    gap[1] = {"serial_number": "7", "confidences": {"serial_number": .91}}
    assert not _serial_sequence_is_reliable(gap)
    low = [dict(item) for item in good]
    low[3] = {"serial_number": "7", "confidences": {"serial_number": .70}}
    assert not _serial_sequence_is_reliable(low)


def test_missing_first_serial_is_recovered_but_kept_for_review():
    rows = [
        SimpleNamespace(page_number=3, card_index=1, section_type="base", serial_number=None,
                        original_fields_json='{}', is_reviewed=False, needs_review=True,
                        review_reason="Missing serial number"),
        SimpleNamespace(page_number=3, card_index=2, section_type="base", serial_number="2",
                        original_fields_json='{"serial_number":"2"}', is_reviewed=False,
                        needs_review=False, review_reason=None),
    ]
    assert recover_missing_serials(rows) == 1
    assert rows[0].serial_number == "1"
    assert rows[0].needs_review and "inferred" in rows[0].review_reason.lower()
