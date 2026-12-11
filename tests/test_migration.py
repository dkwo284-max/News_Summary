import csv
import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import migration as mg  # noqa: E402


def _csv(months, extra_cols=True):
    """Stats NZ 형식을 흉내 낸 작은 CSV (테스트 안에서만 만듦)."""
    buf = io.StringIO()
    cols = ["year_month", "month_of_release", "passenger_type", "direction", "citizenship", "visa", "country_of_residence", "estimate", "standard_error", "status"]
    w = csv.writer(buf)
    w.writerow(cols)
    for i, m in enumerate(months):
        st = "Provisional" if i >= len(months) - 3 else "Final"
        arr, dep = 10000 + i * 100, 8000
        nz_arr, nz_dep = 2000, 5000 + i * 10
        rows = [
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "TOTAL ALL VISAS", arr),
            ("Departures", "TOTAL ALL CITIZENSHIPS", "TOTAL ALL VISAS", dep),
            ("Net", "TOTAL ALL CITIZENSHIPS", "TOTAL ALL VISAS", arr - dep),
            ("Arrivals", "NZ", "TOTAL ALL VISAS", nz_arr),
            ("Departures", "NZ", "TOTAL ALL VISAS", nz_dep),
            ("Arrivals", "non-NZ", "TOTAL ALL VISAS", arr - nz_arr),
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "Student", 1500 + i * 20),
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "Work", 4000),
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "Residence", 1000),
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "Visitor", 500),
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "New Zealand and Australian citizens", 2500),
            ("Arrivals", "TOTAL ALL CITIZENSHIPS", "Other", 500),
        ]
        for d, cit, visa, v in rows:
            w.writerow([m, "2026-09", "Long-term migrant", d, cit, visa, "TOTAL ALL COUNTRIES", v, 10, st])
        # 나라별 행: 한국만 따로, 나머지는 무시
        for d, cty, v in (("Arrivals", "India", 999999), ("Arrivals", "Korea, Republic of", 150), ("Departures", "Korea, Republic of", 90),
                          ("Arrivals", "Korea, Democratic People's Republic of", 1), ("Arrivals", "Asia", 888888)):
            w.writerow([m, "2026-09", "Long-term migrant", d, "TOTAL", "TOTAL", cty, v, 1, st])
        for visa, v in (("Student", 60), ("Work", 50), ("Resident", 40)):
            w.writerow([m, "2026-09", "Long-term migrant", "Arrivals", "TOTAL", visa, "Korea, Republic of", v, 1, st])
    return buf.getvalue()


def _months(y0, m0, n):
    out, y, m = [], y0, m0
    for _ in range(n):
        out.append(f"{y}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def test_parse_csv_picks_totals_and_breakdowns():
    p = mg.parse_csv(_csv(_months(2024, 1, 4)))
    m = p["months"]["2024-02"]
    assert m["arr"] == 10100 and m["dep"] == 8000 and m["net"] == 2100
    assert m["nz_arr"] == 2000 and m["kr_arr"] == 150 and m["kr_dep"] == 90
    assert m["kv_student"] == 60 and m["kv_residence"] == 40
    assert m["v_student"] == 1520 and m["v_citizen"] == 2500 and m["v_other"] == 500
    assert p["provisional_from"] == "2024-02"


def test_parse_csv_returns_none_for_unrelated_file():
    assert mg.parse_csv("a,b\n1,2\n") is None


def test_build_annual_roll_and_trend():
    months = _months(2015, 1, 12 * 11 + 9)  # 2015-01 … 2026-09
    data = mg.build(mg.parse_csv(_csv(months)), {"month": "2026-09", "url": "u", "title": "t"})
    assert data["latest"] == "2026-09"
    a2016 = next(a for a in data["annual"] if a["y"] == 2016)
    assert a2016["months"] == 12 and a2016["visa"]["student"] > 0
    a2026 = data["annual"][-1]
    assert a2026["y"] == 2026 and a2026["months"] == 9 and "prev_same" in a2026
    last = data["roll"][-1]
    assert last["m"] == "2026-09" and last["arr"] == sum(10000 + i * 100 for i in range(len(months) - 12, len(months)))
    t = data["trend"]["net"]
    assert t["state"] == "up" and t["yoy"] > 0
    assert data["trend"]["student"]["state"] == "up"
    assert last["nz_net"] < 0 and last["oth_net"] > 0 and last["kr_net"] == 12 * 60
    assert data["annual"][1]["kr_visa"] == {"work": 600, "student": 720, "residence": 480}
    assert not mg.validate(data)


def test_find_releases_and_links():
    src = ('<a href="/information-releases/international-migration-august-2026/">x</a>'
           '<a href="https://www.stats.govt.nz/information-releases/international-migration-september-2026">y</a>'
           '<a href="/information-releases/international-travel-september-2026/">z</a>')
    rels = mg.find_releases(src)
    assert rels[0] == ("2026-09", "https://www.stats.govt.nz/information-releases/international-migration-september-2026/")
    assert len(rels) == 2
    page = '<a href="/assets/Uploads/International-migration/x/Download-data/a.zip">a</a><a href="/assets/b.csv?x=1">b</a>'
    links = mg.find_data_links(page, "https://www.stats.govt.nz/information-releases/international-migration-september-2026/")
    assert links[0].endswith("b.csv?x=1") and links[1].endswith("a.zip")


def test_csv_texts_reads_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.csv", "a,b\n1,2\n")
        z.writestr("readme.txt", "hi")
    out = mg.csv_texts("x.zip", buf.getvalue())
    assert out == [("x.csv", "a,b\n1,2\n")]


def test_guess_releases_goes_back_month_by_month():
    from datetime import datetime
    g = mg.guess_releases(datetime(2026, 1, 15), 3)
    assert g[0][0] == "2025-12" and g[0][1].endswith("international-migration-december-2025/")


def test_students_table_is_sourced():
    for s in mg.STUDENTS:
        assert s["n"] is None or s["url"].startswith("https://")


def test_wealth_table_is_sourced():
    for r in mg.WEALTH["net"]:
        assert r["n"] is None or (r["url"].startswith("https://") and r["kind"])
    assert mg.WEALTH["aip"]["url"].startswith("https://www.immigration.govt.nz/")
