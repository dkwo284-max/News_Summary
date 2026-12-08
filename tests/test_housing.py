import housing as hz


def _qs(n, start=2010):
    return [f"{start + i // 4}-Q{i % 4 + 1}" for i in range(n)]


def test_pearson_basic():
    assert hz.pearson([1, 2, 3, 4, 5, 6], [2, 4, 6, 8, 10, 12]) == 1.0
    assert round(hz.pearson([1, 2, 3, 4, 5, 6], [6, 5, 4, 3, 2, 1]), 6) == -1.0
    assert hz.pearson([1, 2, 3], [1, 2, 3]) is None          # 표본이 너무 적으면 계산 안 함
    assert hz.pearson([1] * 8, list(range(8))) is None        # 한쪽이 변하지 않으면 None


def test_lead_lag_finds_australia_leading():
    import math
    qs = _qs(48)
    au = [math.sin(i / 3) for i in range(48)]
    nz = [0.0, 0.0] + au[:-2]          # 뉴질랜드가 호주를 2분기 늦게 따라감
    pairs = list(zip(qs, nz, au))
    lag, c = hz.lead_lag(pairs)
    assert lag == 2 and c > 0.95


def test_cycle_from_peak():
    s = [("2020-Q1", 100.0), ("2021-Q4", 150.0), ("2026-Q2", 120.0)]
    c = hz.cycle(s)
    assert c["peak_quarter"] == "2021-Q4" and c["from_peak"] == -20.0


def test_sync_label():
    assert hz.sync_label(0.8) == "강하게 함께 움직임"
    assert hz.sync_label(0.5) == "대체로 함께 움직임"
    assert hz.sync_label(-0.2) == "반대로 움직임"
    assert hz.sync_label(None) == "계산 불가"


BIS = "FREQ,REF_AREA,VALUE,UNIT_MEASURE,UNIT_MULT,TIME_PERIOD,OBS_VALUE\n" + "".join(
    f"Q,{c},N,{u},0,{q},{v}\n"
    for c in ("NZ", "AU") for u in ("628", "771") for i, q in enumerate(_qs(40))
    for v in [(100 + i if u == "628" else (i % 8) - 3 + (0.5 if c == "AU" else 0))]
)


def test_build_sync_from_bis_csv():
    spp = hz.parse_bis_spp(BIS)
    s = hz.build_sync(spp)
    assert s["corr_5y"] == 1.0 and s["lag_q"] == 0
    assert s["latest"]["gap"] == -0.5
    assert s["series"] and s["rolling_5y"]


def test_parse_bond_regions_yoy():
    head = '"Time Frame","Location Id","Location","Lodged Bonds","Active Bonds","Closed Bonds","Median Rent"\n'
    rows = "".join(f'"{y}-{m:02d}-01","2","Auckland Region","1,000","1","1","{600 if y == 2025 else 630}"\n'
                   for y in (2025, 2026) for m in range(1, 11))
    rows += '"2026-10-01","-99","ALL","9,000","1","1","580"\n'
    d = hz.parse_bond_regions(head + rows)
    akl = d["regions"][0]
    assert d["month"] == "2026-10" and akl["ko"] == "오클랜드" and akl["median"] == 630 and akl["yoy"] == 5.0
    assert akl["lodged_yoy"] == 0.0 and len(akl["hist60"]) == 20
    assert all(r["name"] != "ALL" for r in d["regions"])


QV_PAGE = """<h2 class="t">November 2026</h2>
<div class="u"><p data-block-key="x">Residential property values have reduced by an average of 0.6% nationally.</p>
<a href="https://www.qv.co.nz/news/qv-house-price-index-november-2026-x/">Read more</a></div>
<h3 class="t">Average price</h3> <span class="t-stat">&dollar;889,796</span>
<h3 class="t">&percnt; Change in 3 months</h3>
  <span class="t-stat">-0.6&percnt;<svg></svg></span>"""

QV_REPORT = """<h2>Northland</h2><p>Values drifted.</p><h2>Auckland</h2>
<p>Our latest QV House Price Index shows the Super City’s average home value reduced by 1.2% to $1,151,954 in the November quarter.
That is 4.3% lower than at the start of the year.</p>
<p>“Residential property values are down across Auckland by around 4% over the past 12 months and remain around 25% below the post-Covid peak in 2021,” he said.</p>
<h2>Bay of Plenty</h2><p>Tauranga average home value increased by 0.5% to $1,039,512.</p>"""


def test_parse_qv_page_and_auckland():
    p = hz.parse_qv_page(QV_PAGE)
    assert p["month"] == "November 2026" and p["avg"] == 889796 and p["chg3m"] == -0.6
    assert p["report_url"].startswith("https://www.qv.co.nz/news/") and "0.6%" in p["summary"]
    a = hz.parse_qv_auckland(QV_REPORT)
    assert a == {"chg_q": -1.2, "avg": 1151954, "period": "November quarter", "ytd": -4.3, "y12": -4.0, "from_peak": -25.0}


def test_parse_qv_auckland_rise_and_missing():
    up = QV_REPORT.replace("reduced by 1.2%", "increased by 0.8%")
    assert hz.parse_qv_auckland(up)["chg_q"] == 0.8
    assert hz.parse_qv_auckland("<h2>Wellington</h2><p>nothing</p>") is None


def test_validate_requires_core():
    assert hz.validate({}) and not hz.validate({
        "sync": {"series": [1], "corr_5y": 0.5, "corr_10y": 0.4},
        "nz": {"index": {"hist": [1]}}, "au": {"index": {"hist": [1]}}})
