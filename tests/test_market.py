import datetime as dt
import math

from scripts import market as m


def _q(year_vals):
    out = []
    for y, v in year_vals:
        for mo in (3, 6, 9, 12):
            out.append((dt.date(y, mo, 1), v))
    return out


def test_heat_is_recent_four_quarters_over_2017_2019():
    s = _q([(2017, 100), (2018, 100), (2019, 100), (2025, 50)])
    assert m.heat(s) == 0.5


def test_heat_needs_base_years():
    assert m.heat(_q([(2024, 80), (2025, 90)])) is None


def test_score_centres_on_market_median():
    z_mid = m.raw_z(0.6, 0.0)
    assert m.to_score(z_mid, z_mid) == 50
    assert m.to_score(m.raw_z(0.9, 0.05), z_mid) > 70
    assert m.to_score(m.raw_z(0.3, -0.2), z_mid) < 20
    assert m.to_score(None, 0) is None


def test_green_list_match_is_conservative():
    items = [{"title": "Civil Engineering Professionals"}, {"title": "Civil Engineering Draftspersons and Technicians"},
             {"title": "Physiotherapists"}, {"title": "Specialist Physicians"}, {"title": "Social Professionals"}]
    roles = ["Civil Engineer", "Civil Engineering Technician", "Physiotherapist", "Specialist Physician nec", "Social Worker"]
    m.gl_match(items, roles)
    got = {i["title"]: i.get("gl") for i in items}
    assert got["Civil Engineering Professionals"] == ["Civil Engineer"]
    assert got["Civil Engineering Draftspersons and Technicians"] == ["Civil Engineering Technician"]
    assert got["Physiotherapists"] == ["Physiotherapist"]
    assert got["Specialist Physicians"] == ["Specialist Physician nec"]
    assert got["Social Professionals"] is None
