from types import SimpleNamespace
from app.services.household_service import group_households

def voter(house, serial, name): return SimpleNamespace(house_number_normalized=house, serial_number=serial, name=name)

def test_primary_voter_is_lowest_serial_not_input_order():
    result=group_households([voter("12","33","अमित कुमार"),voter("12","31","रमेश कुमार"),voter("12","32","सीमा देवी")])[0]
    assert (result.primary_voter,result.primary_voter_serial,result.total_voters) == ("रमेश कुमार","31",3)

def test_household_counts_and_unresolved():
    result=group_households([voter("12","1","रमेश"),voter("12","2","सीमा"),voter("12","3","अमित"),voter("13","4","मोहन"),voter("13","5","रेखा"),voter(None,"6","अज्ञात")])
    assert {h.house_number:h.total_voters for h in result} == {"12":3,"13":2,"Unresolved House Number #1":1}
