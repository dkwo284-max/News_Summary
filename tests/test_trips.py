import copy
import json
import re
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import trips  # noqa: E402

DOC = json.loads((ROOT / "web/public/data/trips.json").read_text(encoding="utf-8"))


def test_real_file_has_no_problems():
    assert trips.check(DOC) == []
    assert len(DOC["places"]) == 34 and set(DOC["months"]) == set(DOC["picks"]) == {str(m) for m in range(1, 13)}
    assert all(len(DOC["picks"][str(m)]) == 4 for m in range(1, 13))


def test_check_catches_mistakes():
    def broken(fix):
        d = copy.deepcopy(DOC)
        fix(d)
        return " / ".join(trips.check(d))
    assert "점수 12자리" in broken(lambda d: d["places"][0].update(m="33"))
    assert "뉴질랜드 밖" in broken(lambda d: d["places"][0].update(ll=[37.5, 127.0]))
    assert "scene" in broken(lambda d: d["places"][0].update(scene="nothing"))
    assert "없는 곳" in broken(lambda d: d["picks"].update({"7": ["nowhere", *d["picks"]["7"][:3]]}))
    assert "영어가 없어요" in broken(lambda d: d["places"][0].update(tip_en=""))
    assert "행사 날짜" in broken(lambda d: d["events"][0].update(to="2020-01-01"))
    assert "관측소 번호" in broken(lambda d: d["places"][0].update(rain="00000"))
    assert "go 값" in broken(lambda d: d["places"][0].update(go={"by": "horse", "min": 10}))
    assert "한글 출처" in broken(lambda d: d["places"][0]["src"][0].update(n="환경보호부"))


def test_months_with_top_or_zero_score_are_explained():
    for p in DOC["places"]:
        why = {m for x in p["why"] for m in x["m"]}
        warn = {m for x in p["warn"] for m in x["m"]}
        assert {m for m in range(1, 13) if p["m"][m - 1] == "3"} <= why, p["id"]
        assert {m for m in range(1, 13) if p["m"][m - 1] == "0"} <= warn, p["id"]


def _obs(years, **fix):
    """관측소 기록처럼 생긴 하루 줄: 날마다 최고 68°F(20°C)·최저 50°F(10°C), 매달 1~5일에 비 0.20인치(5mm), 6일은 0.03인치(0.8mm 라 '비 온 날'이 아님)"""
    from datetime import date, timedelta
    out, d = [], date(years[0], 1, 1)
    while d.year <= years[-1]:
        p = "0.20" if d.day <= 5 else "0.03" if d.day == 6 else "0.00"
        out.append({"DATE": d.isoformat(), "LATITUDE": "-45.0", "LONGITUDE": "168.7", "MAX": " 68.0", "MIN": " 50.0", "PRCP": p, "PRCP_ATTRIBUTES": "G", **fix})
        d += timedelta(days=1)
    return out


def test_station_counts_days_with_1mm_or_more():
    out = trips.station(_obs([2021, 2024]))
    assert out["hi"] == [20.0] * 12 and out["lo"] == [10.0] * 12 and out["wet"] == [5] * 12
    assert out["years"] == [2021, 2024] and out["ll"] == [-45.0, 168.7]


def test_station_skips_missing_and_part_day_values():
    rows = _obs([2020, 2025])
    for r in rows:
        if r["DATE"][:7] == "2025-03":
            r.update(PRCP="99.99", PRCP_ATTRIBUTES=" ")          # 값 없음
        if r["DATE"][:7] == "2025-07":
            r.update(PRCP="0.50", PRCP_ATTRIBUTES="A")           # 6시간 치만 있는 날은 세지 않는다
        if r["DATE"] == "2024-01-01":
            r.update(MAX="9999.9")
    out = trips.station(rows)
    assert out["wet"] == [5] * 12 and out["hi"][0] == 20.0
    with pytest.raises(ValueError, match="관측이 모자라요"):
        trips.station(_obs([2024, 2025]))                          # 2년 치로는 평균을 내지 않는다


def test_station_drops_years_with_a_broken_gauge():
    rows = _obs([2018, 2023])
    for r in rows:
        if r["DATE"][:4] == "2022" and r["DATE"][8:] not in ("01",):
            r["PRCP"] = "0.00"                                     # 우량계가 멈춘 해: 비 온 날이 다른 해의 5분의 1
    out = trips.station(rows)
    assert out["wet"] == [5] * 12 and out["years"] == [2018, 2023]


def test_monthly_averages():
    from datetime import date, timedelta
    t = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(731)]
    hi = [None if d == "2024-07-01" else 24.0 if d[5:7] == "01" else 20.0 for d in t]
    assert trips.monthly({"time": t, "temperature_2m_max": hi, "temperature_2m_min": [10.0] * 731}) == {"hi": [24.0] + [20.0] * 11, "lo": [10.0] * 12}


def test_get_waits_and_tries_again(monkeypatch):
    naps, answers = [], [httpx.ConnectTimeout("끊김"), httpx.Response(429), httpx.Response(200, text="ok")]

    class Client:
        def get(self, _url, **_kw):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
    monkeypatch.setattr(trips.time, "sleep", naps.append)
    assert trips.get(Client(), "https://a.b/c").text == "ok" and naps == [5, 65]
    answers += [httpx.ConnectTimeout("끊김")] * 5
    with pytest.raises(RuntimeError, match="a.b"):
        trips.get(Client(), "https://a.b/c")


def _run(monkeypatch, out, bad=(), *argv):
    """인터넷 없이 main() 을 돌린다. bad 에 있는 곳은 ERA5 가 안 된다. ERA5 를 부른 곳을 돌려준다"""
    calls, by = [], {tuple(p["ll"]): p["id"] for p in DOC["places"]}

    def era5(_c, ll, _y0, _y1):
        calls.append(by[tuple(ll)])
        if calls[-1] in bad:
            raise RuntimeError("바쁨")
        return {"hi": [15.0] * 12, "lo": [5.0] * 12}
    monkeypatch.setattr(trips, "OUT", out)
    monkeypatch.setattr(trips, "gsod", lambda _c, _s, y0, y1: _obs([y1 - 3, y1]))
    monkeypatch.setattr(trips, "era5", era5)
    monkeypatch.setattr(trips.time, "sleep", lambda _s: None)
    monkeypatch.setattr(sys, "argv", ["trips.py", *argv])
    assert trips.main() == 0
    return calls


def test_run_keeps_progress_and_next_run_fills_the_rest(monkeypatch, tmp_path):
    out, era = tmp_path / "c.json", [p["id"] for p in DOC["places"] if "temp" not in p]
    assert _run(monkeypatch, out, era[1:3]) == era                 # 관측소와 높이가 다른 곳만 ERA5 를 부른다
    c = json.loads(out.read_text(encoding="utf-8"))
    assert len(c["places"]) == len(DOC["places"]) - 2 and not set(era[1:3]) & set(c["places"])
    assert "wet" not in c["places"].get("hanmer", {}) and c["places"]["milford"]["wet"] == [5] * 12
    assert _run(monkeypatch, out) == era[1:3]                      # 다음 실행은 빠진 곳만
    assert _run(monkeypatch, out) == [] and _run(monkeypatch, out, (), "--force") == era
    c = json.loads(out.read_text(encoding="utf-8"))
    for w in c["places"].values():
        w["era"] = w.get("era", 0) - 1                             # 지난해 1월에 만든 파일이라고 치면
    out.write_text(json.dumps(c), encoding="utf-8")
    assert _run(monkeypatch, out, era[:1]) == era                  # 해가 바뀌면 다시 받고, 안 된 곳은 지난 값을 둔다
    c = json.loads(out.read_text(encoding="utf-8"))
    assert len(c["places"]) == len(DOC["places"]) and _run(monkeypatch, out) == era[:1]


def test_climate_file_matches_places_when_present():
    f = ROOT / "web/public/data/trips-climate.json"
    if not f.exists():
        return
    c = json.loads(f.read_text(encoding="utf-8"))
    by = {p["id"]: p for p in DOC["places"]}
    assert {p["id"] for p in DOC["places"] if "temp" in p} <= set(c["places"]) <= set(by)   # ERA5 가 안 돼 빠진 곳은 다음 실행이 채운다
    for i, w in c["places"].items():
        p = by[i]
        assert w["ll"] == p["ll"] and len(w["hi"]) == len(w["lo"]) == 12 and ("era" in w) == ("temp" not in p), i
        assert all(a > b for a, b in zip(w["hi"], w["lo"])), i
        assert max(w["hi"][0], w["hi"][1]) > max(w["hi"][5], w["hi"][6]), f"{i}: 남반구라 1~2월이 6~7월보다 더워야 한다"
        assert w.get("rain") == p.get("rain") and ("wet" in w) == ("rain" in p), i
        if "wet" in w:
            assert len(w["wet"]) == 12 and all(0 <= n <= 31 for n in w["wet"]) and w["rain"] in c["stations"], i


def test_screen_uses_own_dictionary_words():
    """뉴스 앱 영어 화면: 새로 넣은 고정 문구가 사전에 있어야 한다"""
    dic = (ROOT / "web/public/i18n-dict.js").read_text(encoding="utf-8")
    for w in ("🧭 이달의 여행지", "여행지 정보를 불러오는 중…", "다시 불러오기"):
        assert f'"{w}"' in dic, w
    versions = {re.search(r"i18n-dict\.js\?v=(\d+)", (ROOT / f"web/{f}").read_text(encoding="utf-8")).group(1) for f in ("index.html", "leisure.html")}
    assert len(versions) == 1
