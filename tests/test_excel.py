from types import SimpleNamespace
from openpyxl import load_workbook
from app.services.excel_service import generate_excel

def test_excel_generation(tmp_path):
    voter=SimpleNamespace(id="v1", house_number_normalized="12", house_number_raw="१२", serial_number="31", serial_raw="३१", name="रमेश कुमार", name_raw="रमेश कुमार", relationship_type="father", relationship_raw="पिता", relative_name="राम प्रसाद", relative_raw="राम प्रसाद", age=42, age_raw="४२", gender="M", gender_raw="पुरुष", epic_number="ABC1234567", epic_raw="ABC1234567", page_number=2, card_index=1, row_number=1, column_number=1, overall_confidence=.96, structural_status="ACCOUNTED", review_status="AUTO_APPROVED", section_type="base", is_reviewed=False, needs_review=False, was_corrected=False, review_reason=None, normalization_flags_json='["devanagari-digits"]')
    path=generate_excel("job",[voter],tmp_path/"test.xlsx"); wb=load_workbook(path)
    assert wb.sheetnames == ["House Summary", "Validation", "Anomalies & Notes", "Raw Voters"]
    assert wb["House Summary"]["C2"].value == "रमेश कुमार"
    assert wb["House Summary"]["F2"].value == "31"
    assert wb["Raw Voters"]["M2"].value == "१२"
    assert wb["Raw Voters"]["N2"].value == "12"
