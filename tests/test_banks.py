from banks import classify, convert


def test_classify_brands():
    assert classify({"brand": "ANZ"}) == "ANZ"
    assert classify({"name": "Bank of New Zealand"}) == "BNZ"
    assert classify({"operator": "Kiwibank"}) == classify({"name": "Kiwi Bank"}) == "Kiwibank"
    assert classify({"name": "The Co-operative Bank"}) == "Co-operative Bank"
    assert classify({"name": "Cash machine"}) == "기타"


def test_convert_dedupes_and_keeps_kinds():
    osm = {"elements": [
        {"lat": -36.85, "lon": 174.76, "tags": {"amenity": "bank", "brand": "ASB", "atm": "yes", "addr:suburb": "CBD"}},
        {"type": "way", "center": {"lat": -36.85002, "lon": 174.76001}, "tags": {"amenity": "bank", "name": "ASB"}},
        {"lat": -36.85, "lon": 174.76, "tags": {"amenity": "atm", "operator": "ASB"}},
        {"lat": -36.9, "lon": 174.8, "tags": {"amenity": "atm", "brand": "Westpac"}},
        {"lat": -36.9, "lon": 174.8, "tags": {"shop": "bakery"}},
    ]}
    items = convert(osm)
    assert [(x["b"], x["k"]) for x in items] == [("ASB", "atm"), ("ASB", "branch"), ("Westpac", "atm")]
    assert next(x for x in items if x["k"] == "branch")["atm"] is True
