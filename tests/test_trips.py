import copy
import json
import re
import sys
from pathlib import Path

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
    assert "go 값" in broken(lambda d: d["places"][0].update(go={"by": "horse", "min": 10}))
    assert "한글 출처" in broken(lambda d: d["places"][0]["src"][0].update(n="환경보호부"))


def test_months_with_top_or_zero_score_are_explained():
    for p in DOC["places"]:
        why = {m for x in p["why"] for m in x["m"]}
        warn = {m for x in p["warn"] for m in x["m"]}
        assert {m for m in range(1, 13) if p["m"][m - 1] == "3"} <= why, p["id"]
        assert {m for m in range(1, 13) if p["m"][m - 1] == "0"} <= warn, p["id"]


def _daily(years, month_days=None):
    """날마다 최고 20·최저 10, 매달 1~5일에 비 4mm (6일은 0.4mm 라 '비 온 날'이 아님)"""
    from datetime import date, timedelta
    t, hi, lo, mm = [], [], [], []
    d = date(years[0], 1, 1)
    while d.year <= years[-1]:
        t.append(d.isoformat())
        hi.append(20.0 + (d.month == 1) * 4)
        lo.append(10.0)
        mm.append(4.0 if d.day <= 5 else 0.4 if d.day == 6 else 0.0)
        d += timedelta(days=1)
    return {"time": t, "temperature_2m_max": hi, "temperature_2m_min": lo, "precipitation_sum": mm}


def test_monthly_averages():
    out = trips.monthly(_daily([2024, 2025]))
    assert out["hi"] == [24.0] + [20.0] * 11 and out["lo"] == [10.0] * 12
    assert out["wet"] == [5] * 12 and out["mm"] == [20] * 12


def test_monthly_skips_months_with_missing_rain_and_missing_values():
    d = _daily([2024, 2025])
    for i, t in enumerate(d["time"]):
        if t.startswith("2025-03") and int(t[8:]) > 10:
            d["precipitation_sum"][i] = None      # 2025년 3월은 열흘 치만 있음 → 합계에서 뺀다
        if t == "2024-07-01":
            d["temperature_2m_max"][i] = None
    out = trips.monthly(d)
    assert out["mm"][2] == 20 and out["wet"][2] == 5 and out["hi"][6] == 20.0


def test_climate_file_matches_places_when_present():
    f = ROOT / "web/public/data/trips-climate.json"
    if not f.exists():
        return
    c = json.loads(f.read_text(encoding="utf-8"))
    for p in DOC["places"]:
        w = c["places"][p["id"]]
        assert w["ll"] == p["ll"] and all(len(w[k]) == 12 for k in ("hi", "lo", "mm", "wet")), p["id"]
        assert all(a > b for a, b in zip(w["hi"], w["lo"])) and all(0 <= n <= 31 for n in w["wet"]), p["id"]
        assert max(w["hi"][0], w["hi"][1]) > max(w["hi"][5], w["hi"][6]), f"{p['id']}: 남반구라 1~2월이 6~7월보다 더워야 한다"


def test_screen_uses_own_dictionary_words():
    """뉴스 앱 영어 화면: 새로 넣은 고정 문구가 사전에 있어야 한다"""
    dic = (ROOT / "web/public/i18n-dict.js").read_text(encoding="utf-8")
    for w in ("🧭 이달의 여행지", "여행지 정보를 불러오는 중…", "다시 불러오기"):
        assert f'"{w}"' in dic, w
    versions = {re.search(r"i18n-dict\.js\?v=(\d+)", (ROOT / f"web/{f}").read_text(encoding="utf-8")).group(1) for f in ("index.html", "leisure.html")}
    assert len(versions) == 1
