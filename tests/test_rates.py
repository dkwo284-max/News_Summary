import json
from datetime import date

import httpx

from rates import fetch_rates, fill_missing, parse_bis, summarize_series

BIS = """FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE
D,NZ,2025-10-01,2.5
D,NZ,2026-08-20,2.5
D,NZ,2026-08-21,2.75
D,NZ,2026-10-20,2.75
D,NZ,2026-10-21,NaN
D,NZ,2026-10-22,
D,KR,2025-10-01,2.5
D,KR,2026-10-20,2.5
D,US,2026-10-20,3.875
"""


def test_summarize_series_change_and_year_ago():
    s = summarize_series(parse_bis(BIS)["NZ"], date(2026, 10, 28))
    assert s == {"value": 2.75, "as_of": "2026-10-20", "changed_on": "2026-08-21", "previous": 2.5, "year_ago": 2.5}
    kr = summarize_series(parse_bis(BIS)["KR"], date(2026, 10, 28))
    assert kr["value"] == 2.5 and "changed_on" not in kr


def test_fetch_rates_prefers_fresher_fred_range():
    def handler(req):
        u = str(req.url)
        if "bis.org" in u:
            return httpx.Response(200, text=BIS)
        if "DFEDTARU" in u:
            return httpx.Response(200, text="observation_date,DFEDTARU\n2026-09-16,3.75\n2026-09-17,4.00\n2026-10-27,4.00\n")
        return httpx.Response(200, text="observation_date,DFEDTARL\n2026-09-16,3.50\n2026-09-17,3.75\n2026-10-27,3.75\n")
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = fetch_rates(c, date(2026, 10, 28))
    us = out["rates"]["US"]
    assert us["source"] == "FRED" and us["range"] == [3.75, 4.0] and us["as_of"] == "2026-10-27"
    assert us["changed_on"] == "2026-09-17" and us["previous"] == 3.625
    assert out["rates"]["NZ"]["source"] == "BIS"


def test_finite_replaces_nan():
    from common import finite
    assert finite({"a": [1.0, float("nan")], "b": {"c": float("inf")}}) == {"a": [1.0, None], "b": {"c": None}}


def _day(d, rates):
    return json.dumps({"date": d, "extras": {"policy_rates": {"updated_at": d, "rates": rates}}})


def test_fill_missing_uses_latest_older_brief_per_country(tmp_path):
    """BIS 가 막혀 미국만 받은 날: 뉴질랜드·한국은 가장 최근에 받은 값과 그 기준일로 채운다."""
    nz, kr = {"value": 3.0, "as_of": "2026-12-11"}, {"value": 3.25, "as_of": "2026-12-07"}
    (tmp_path / "2026-12-24.json").write_text(_day("2026-12-24", {"US": {"value": 4.125, "as_of": "2026-12-23"}}))
    (tmp_path / "2026-12-23.json").write_text(_day("2026-12-23", {"NZ": nz}))
    (tmp_path / "2026-12-22.json").write_text(_day("2026-12-22", {"NZ": {"value": 9.9, "as_of": "2026-12-01"}, "KR": kr}))
    (tmp_path / "2026-09-01.json").write_text("not json")
    got = {"updated_at": "2026-12-24", "rates": {"US": {"value": 4.125, "as_of": "2026-12-23"}}}
    out = fill_missing(got, tmp_path, date(2026, 12, 24))
    assert out["rates"]["NZ"] == {**nz, "stale": True} and out["rates"]["KR"] == {**kr, "stale": True}
    assert "stale" not in out["rates"]["US"] and list(out["rates"]) == ["NZ", "KR", "US"]
    assert list(got["rates"]) == ["US"]                                     # 받은 값은 그대로


def test_fill_missing_ignores_too_old_and_handles_nothing(tmp_path):
    (tmp_path / "2026-10-01.json").write_text(_day("2026-10-01", {"NZ": {"value": 2.75, "as_of": "2026-09-20"}}))
    assert fill_missing(None, tmp_path, date(2026, 12, 24)) is None          # 45일보다 오래된 값은 쓰지 않음
    full = {"updated_at": "x", "rates": {c: {"value": 1.0, "as_of": "2026-12-20"} for c in ("NZ", "KR", "US")}}
    assert fill_missing(full, tmp_path, date(2026, 12, 24)) == full


def test_fetch_rates_retries_bis_once():
    calls = []

    def handler(req):
        if "bis.org" in str(req.url):
            calls.append(1)
            return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, text=BIS)
        return httpx.Response(500)
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = fetch_rates(c, date(2026, 10, 28))
    assert len(calls) == 2 and out["rates"]["NZ"]["value"] == 2.75
