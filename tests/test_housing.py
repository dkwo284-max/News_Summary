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
    # 지역 지도: 2026-08~10 (630×3) vs 2025-08~10 (600×3) → +5%, 직전 3개월(5~7월)과는 같음
    t = akl["trend"]
    assert akl["code"] == "AKL" and d["recent"] == ["2026-08", "2026-09", "2026-10"] and d["prev"] == ["2026-05", "2026-06", "2026-07"]
    assert t["rent"]["yoy"] == 5.0 and t["rent"]["chg3"] == 0.0 and t["rent"]["now"] == 630 and t["rent"]["n3"] == 3000
    assert t["lodged"]["yoy"] == 0.0 and t["lodged"]["now"] == 1000
    assert len(t["rent"]["series"]) == 24 and t["rent"]["series"][-1] == ["2026-10", 630, 1000] and t["rent"]["series"][0][1] is None


def test_bond_trend_weighting_and_gaps():
    by = {m: (m, med, n) for m, med, n in [("2026-01", 500, 100), ("2026-02", 520, 300), ("2026-03", 540, 100),
                                           ("2025-10", 480, 100), ("2025-11", 480, 100), ("2025-12", 480, 100)]}
    t = hz.bond_trend(by, "2026-03", "rent")
    assert t["n3"] == 500 and t["chg3"] == round((520 / 480 - 1) * 100, 1)   # (500·100+520·300+540·100)/500 = 520
    assert t["yoy"] is None   # 1년 전 달이 없음
    lo = hz.bond_trend(by, "2026-03", "lodged")
    assert lo["chg3"] == round((500 / 300 - 1) * 100, 1)
    few = {m: (m, 500, 5) for m in ("2026-01", "2026-02", "2026-03", "2025-10", "2025-11", "2025-12")}
    assert hz.bond_trend(few, "2026-03", "rent")["chg3"] is None   # 3개월 15건 < 30
    assert hz.ym_back("2026-01", 1) == "2025-12" and hz.ym_back("2026-10", 12) == "2025-10"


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


def _qv_city(name, verb, pct, val, tail=" . This represents"):
    return (f'"{name.upper()}": {{"name": "{name}", "description": "<p data-block-key=\\"a\\"> {name} has '
            f'{verb} by {pct}% over the past three month period with the average value now sitting at ${val}{tail}</p>", "overwrite": false, "code": "1"}}')


def test_parse_qv_cities():
    src = "{" + ", ".join([
        _qv_city("Wellington City", "decreased", "-2.40", "868,123"),
        _qv_city("Christchurch City", "increased", "1.10", "781,500", " . This represents a 3.2% increase in value from the same time last year."),
        _qv_city("Dunedin City", "decreased", "0.5", "612,000"),
        _qv_city("North Shore City", "decreased", "-1.0", "1,427,311"),
        _qv_city("Hamilton City", "increased", "0.3", "760,000")]) + "}"
    rows = hz.parse_qv_cities(src)
    assert [r["ko"] for r in rows] == ["웰링턴", "크라이스트처치", "해밀턴", "더니든"]   # 정해 둔 순서, 오클랜드 옛 구역은 뺌
    w, c, h_, d = rows
    assert w["avg"] == 868123 and w["chg3m"] == -2.4 and w["yoy"] is None
    assert c["chg3m"] == 1.1 and c["yoy"] == 3.2 and d["chg3m"] == -0.5 and h_["chg3m"] == 0.3
    assert hz.parse_qv_cities("<html>nothing</html>") == []


def test_build_keeps_previous_qv_when_blocked():
    prev = {"nz": {"qv": {"month": "November 2026", "avg": 889796.0, "chg3m": -0.6, "url": "u"}}}
    d = hz.build({}, prev)
    assert d["nz"]["qv"]["avg"] == 889796.0 and d["nz"]["qv"]["stale"] is True
    assert "QV 접속 실패 — 지난 값 유지" in d["warnings"]
    assert "qv" not in hz.build({}).get("nz", {})


def test_build_keeps_previous_rent_when_blocked():
    prev = {"rent": {"month": "2026-10", "regions": [{"name": "Auckland Region", "median": 650}], "url": "u"}}
    d = hz.build({}, prev)
    assert d["rent"]["month"] == "2026-10" and d["rent"]["stale"] is True
    assert "렌트 보증금 접속 실패 — 지난 값 유지" in d["warnings"]
    assert "rent" not in hz.build({})


def test_mortgage_hist_appends_replaces_same_day_and_caps():
    mo = {"median": {"fl": 6.5, "m6": 4.8, "y1": 5.0, "y2": 5.3, "y3": 5.6, "y5": 5.8}}
    h1 = hz.mortgage_hist([["2026-12-09", 6.5, 4.8, 4.99, 5.35, 5.59, 5.75], ["bad"]], mo, "2026-12-20")
    assert h1 == [["2026-12-09", 6.5, 4.8, 4.99, 5.35, 5.59, 5.75], ["2026-12-20", 6.5, 4.8, 5.0, 5.3, 5.6, 5.8]]
    h2 = hz.mortgage_hist(h1, {"median": {**mo["median"], "y1": 4.9}}, "2026-12-20")
    assert len(h2) == 2 and h2[-1][3] == 4.9
    assert hz.mortgage_hist(h1, None, "2026-12-21") == h1          # 접속 실패 → 기록만 유지
    many = [[f"2020-01-{i:02d}", 1, 1, 1, 1, 1, 1] for i in range(1, 29)] * 5
    assert len(hz.mortgage_hist(many, mo, "2027-01-06")) <= hz.MORT_HIST_MAX


def test_build_keeps_previous_mortgage_and_history_when_blocked():
    prev = {"mortgage": {"banks": [{"bank": "ANZ", "standard": {"y1": 5.0}}], "median": {"y1": 5.0}, "url": "u",
                         "hist": [["2026-12-09", 6.5, 4.8, 5.0, 5.3, 5.6, 5.8]]}}
    d = hz.build({}, prev)
    assert d["mortgage"]["stale"] is True and d["mortgage"]["banks"][0]["bank"] == "ANZ"
    assert d["mortgage"]["hist"] == prev["mortgage"]["hist"]       # 오늘 줄을 새로 넣지 않음
    assert "mortgage" not in hz.build({})


def test_validate_requires_core():
    assert hz.validate({}) and not hz.validate({
        "sync": {"series": [1], "corr_5y": 0.5, "corr_10y": 0.4},
        "nz": {"index": {"hist": [1]}}, "au": {"index": {"hist": [1]}}})


# ── 3단계: 전망·모기지 금리·신호등·해설 ──────────────────

import io  # noqa: E402

import pytest  # noqa: E402

import housing_outlook as ho  # noqa: E402


def _efu_xlsx() -> bytes:
    openpyxl = pytest.importorskip("openpyxl")  # CI 공통 실행에는 없음 (housing.yml 은 설치)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Fig 1.1"
    ws.append(["nothing"])
    t = wb.create_sheet("Table 1.2")
    t.append([None, "Table 1.2: Economic forecasts"])
    t.append([None, "Year ending 30 June ", 2025, 2026, 2027, 2028])
    t.append([None, "Annual average % change", "Actual", "Forecast", "Forecast", "Forecast"])
    t.append([None, "Unemployment rate4", 5.2, 5.5, 5.0, 4.5])
    t.append([None, "House prices (annual % change)8", -0.7, -0.5, 4, 4.6])
    t.append([None, "90-day bank bill rate10", 3.4, 2.5, 2.8, 3.1])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def test_parse_efu_xlsx_and_mark_past():
    ef = ho.parse_efu_xlsx(_efu_xlsx())
    assert ef["years"] == [2025, 2026, 2027, 2028]
    assert ef["house"] == [-0.7, -0.5, 4.0, 4.6] and ef["unemp"][0] == 5.2 and ef["bill90"][-1] == 3.1
    assert ef["kinds"] == ["actual", "forecast", "forecast", "forecast"]
    assert ho.mark_past(ef, "2026-12-09")["kinds"] == ["actual", "past", "forecast", "forecast"]


def test_efu_candidates_newest_first():
    c = ho.efu_candidates(2026)
    assert c[0]["url"].endswith("half-year-economic-and-fiscal-update-2026") and c[2]["url"].endswith("budget-economic-and-fiscal-update-2026")
    assert c[3]["url"].endswith("half-year-economic-and-fiscal-update-2025")
    assert ho.efu_xlsx_link('<a href="/sites/default/files/2026-05/befu26-charts-data.xlsx">x</a>').endswith("befu26-charts-data.xlsx")


def _row(logo, product, *vals):
    cells = [f'<td class="inst-name">{f"<img alt=\"{logo}\"/>" if logo else ""}</td>', f"<td>{product}</td>"]
    cells += [f"<td><a>{v}</a></td>" for v in vals]
    return "<tr>" + "".join(cells) + "</tr>"


MORT = ("<table><tr><th>Institution</th><th>Product</th><th>Variable floating</th><th>6 months</th><th>1 year</th><th>2 years</th></tr>"
        + _row("ANZ", "Standard", "6.29", "5.39", "5.59", "5.95")
        + "<tr><td></td><td colspan=7>18 months = 5.89</td></tr>"
        + _row("", "Special LVR under 80%", "", "4.79", "4.99", "5.35")
        + _row("ASB - creating futures.", "Standard", "6.29", "4.79", "4.89", "5.35")
        + _row("click to contact BNZ", "Standard", "6.34", "4.79", "5.09", "5.45")
        + _row("Heartland Bank", "Standard", "6.00", "", "4.00", "")
        + _row("Kiwibank", "Reno loan", "", "", "", "2.50")
        + "</table>")


def test_parse_mortgage_big_banks():
    m = ho.parse_mortgage(MORT)
    assert [b["bank"] for b in m["banks"]] == ["ANZ", "ASB", "BNZ"]
    anz = m["banks"][0]
    assert anz["standard"]["y1"] == 5.59 and anz["special"]["y1"] == 4.99 and "fl" not in anz["special"]
    assert m["median"]["y1"] == 4.99  # ANZ 특별 4.99, ASB 4.89, BNZ 5.09 의 중간값 (기타 은행·리노 대출 제외)
    assert ho.parse_mortgage("<table><tr><th>x</th></tr></table>") is None


def _item(title, outlet, domain, date="Thu, 26 Nov 2026 08:00:00 GMT"):
    return (f"<item><title>{title} - {outlet}</title><link>https://news.google.com/x/{abs(hash(title))}</link>"
            f"<pubDate>{date}</pubDate><source url=\"{domain}\">{outlet}</source></item>")


FEED = "<rss><channel>" + "".join([
    _item("House prices won't return to 2021 peak until at least 2029 - ASB", "RNZ", "https://www.rnz.co.nz"),
    _item("ANZ tips NZ house prices to keep drifting lower until mid-2027", "NZ Advisor", "https://www.nzadviser.co.nz", "Wed, 21 Oct 2026 08:00:00 GMT"),
    _item("ANZ now expects bigger house price falls with smaller recovery in 2028", "Yahoo Finance Australia", "https://au.finance.yahoo.com", "Tue, 20 Oct 2026 08:00:00 GMT"),
    _item("NAB deepens price forecast, now tips 14% peak-to-trough fall", "Australian Broker", "https://www.brokernews.com.au"),
    _item("NZ HOUSING WARNING: PRICES STILL UNDER PRESSURE", "Property Noise", "https://propertynoise.com"),
    _item("House prices to keep falling, economists say", "Stuff", "https://www.stuff.co.nz"),
    _item("Kiwibank boosts term deposit rates", "Interest.co.nz", "https://www.interest.co.nz"),
]) + "</channel></rss>"


def test_parse_forecast_feed_region_and_filters():
    nz = ho.parse_forecast_feed(FEED, "nz")
    assert [(x["who"], x["dir"]) for x in nz] == [("ASB", "down"), ("ANZ", "down")]  # 같은 기관은 최근 1건, 이름 없는 'economists'·예금 금리·제외 매체 빠짐
    assert nz[0]["title"].endswith("- ASB") and nz[0]["outlet"] == "RNZ" and nz[0]["date"] == "2026-11-26"
    au = ho.parse_forecast_feed(FEED, "au")
    assert [x["who"] for x in au] == ["NAB", "ANZ"] and au[1]["dir"] == "mixed"


def _d():
    return {
        "nz": {"qv": {"month": "November 2026", "avg": 889796, "chg3m": -0.6, "auckland": {"chg_q": -1.2, "avg": 1151954, "from_peak": -25.0}},
               "valuation": {"income": {"q": "2026-Q2", "v": 123.5}}},
        "rates": {"nz": {"value": 2.75, "previous": 2.5, "changed": "2026-09"}, "au": {"value": 4.6}},
        "mortgage": {"median": {"y1": 4.99, "y2": 5.35}},
        "rent": {"regions": [{"name": "Auckland Region", "median": 650, "yoy": 0.0}]},
        "sync": {"latest": {"q": "2026-Q2", "nz": -0.7, "au": 8.3, "gap": -9.0}, "corr_5y": 0.94},
        "au": {"abs": {"quarter": "2026-Q3", "mean_change_pct": -3.6}},
        "outlook": {"official": {"years": [2026, 2027, 2028], "kinds": ["past", "forecast", "forecast"], "house": [-0.5, 4.0, 4.6], "name_ko": "2026년 5월 예산 경제·재정 전망"},
                    "nz": [{"who": "ASB", "title": "House prices won't return to 2021 peak until at least 2029 - ASB", "date": "2026-11-26", "dir": "down"}]},
    }


def test_signals_rules():
    s = {x["key"]: x for x in ho.signals(_d())}
    assert s["nz_price"]["state"] == "good" and s["akl_price"]["state"] == "good"
    assert s["ocr"]["state"] == "bad"  # 최근 인상
    assert s["rent_vs_buy"]["value"] == round(4.99 - round(650 * 52 / 1151954 * 100, 2), 2) and s["rent_vs_buy"]["state"] == "bad"
    assert s["value"]["state"] == "bad" and s["rent"]["state"] == "good"
    assert all(x["rule"] for x in s.values())


def test_rule_commentary_bilingual_and_skips_past_forecast():
    c = ho.rule_commentary(_d())
    assert len(c["ko"]) == len(c["en"]) == 4
    assert "방향이 바뀌었어요" in c["ko"][2] and "change of direction" in c["en"][2]
    assert "2027년 6월까지 1년 +4.0%" in c["ko"][3] and "−0.5%" not in c["ko"][3]


def test_check_ai_rejects_invented_numbers():
    d = _d()
    _, items = ho.ai_prompt(d)
    good = {"commentary_ko": ["뉴질랜드 집값은 최근 3개월 −0.6%, 오클랜드는 −1.2%예요."], "commentary_en": ["NZ values fell 0.6% in 3 months."],
            "items": [{"id": "nz0", "ko": "ASB: 2029년 전에는 2021년 고점 회복 어려움", "dir": "down"}]}
    r = ho.check_ai(good, d, items)
    assert r["commentary"]["ko"] and r["items"]["nz0"]["dir"] == "down"
    bad = {"commentary_ko": ["집값이 7% 더 내릴 거예요."], "commentary_en": ["Prices will fall 7%."],
           "items": [{"id": "nz0", "ko": "ASB: 2030년까지 15% 하락", "dir": "down"}]}
    r = ho.check_ai(bad, d, items)
    assert "commentary" not in r and r["items"] == {}


CB_M = """REF_AREA,TIME_PERIOD,OBS_VALUE
NZ,2025-12,2.25
NZ,2026-08,2.5
NZ,2026-09,2.75
NZ,2026-10,2.75
NZ,2026-11,2.75
AU,2025-12,3.6
AU,2026-10,4.6
AU,2026-11,4.85
"""
CB_D = """REF_AREA,TIME_PERIOD,OBS_VALUE
NZ,2026-11-27,2.75
NZ,2026-12-09,2.75
NZ,2026-12-10,3.0
NZ,2026-12-11,3.0
NZ,2026-12-12,NaN
AU,2026-11-30,4.85
AU,2026-12-11,4.85
"""


def test_rates_use_daily_value_for_the_current_month():
    """달 중간에 오른 금리(12월 10일 3.0%)가 월말 자료가 나올 때까지 옛값(2.75%)으로 남지 않는다."""
    d = hz.build({"bis_cbpol": CB_M, "bis_cbpol_d": CB_D})
    nz, au = d["rates"]["nz"], d["rates"]["au"]
    assert nz["value"] == 3.0 and nz["previous"] == 2.75 and nz["changed"] == "2026-12" and nz["changed_on"] == "2026-12-10"
    assert nz["as_of"] == "2026-12-11" and nz["month"] == "2026-12" and nz["year_ago"] == 2.25
    assert au["value"] == 4.85 and au["month"] == "2026-12" and "changed_on" not in au and au["changed"] == "2026-11"
    assert d["rates"]["series"][-1] == {"m": "2026-12", "nz": 3.0, "au": 4.85}
    assert any("OCR 3.00%" in f for f in hz.ho.facts(d))                    # AI 에게 주는 숫자도 최신


def test_rates_fall_back_to_the_daily_brief_then_month_end():
    brief = {"NZ": {"value": 3.0, "as_of": "2026-12-11", "changed_on": "2026-12-10", "previous": 2.75}, "KR": {"value": 3.25, "as_of": "2026-12-07"}}
    d = hz.build({"bis_cbpol": CB_M, "brief_rates": brief})
    assert d["rates"]["nz"]["value"] == 3.0 and d["rates"]["nz"]["as_of"] == "2026-12-11" and d["rates"]["au"]["value"] == 4.85
    old = hz.build({"bis_cbpol": CB_M})
    assert old["rates"]["nz"]["value"] == 2.75 and "as_of" not in old["rates"]["nz"]
    assert "일별 정책금리 없음 — 월말 값만" in old["warnings"]
    # 브리핑 값이 일별 자료보다 오래되면 쓰지 않는다
    stale = hz.build({"bis_cbpol": CB_M, "bis_cbpol_d": CB_D, "brief_rates": {"NZ": {"value": 2.75, "as_of": "2026-12-04"}}})
    assert stale["rates"]["nz"]["value"] == 3.0


# ── 바깥 서버가 멈춘 날 (2026-12-23~24 BIS 503) ────────────

PREV = {
    "sync": {"series": [{"q": "2026-Q2", "nz": -0.7, "au": 8.3}], "corr_5y": 0.4, "corr_10y": 0.6},
    "nz": {"index": {"hist": [["2026-Q2", 120.0]], "yoy": -0.7}, "valuation": {"income": {"v": 123.5}}},
    "au": {"index": {"hist": [["2026-Q2", 180.0]], "yoy": 8.3}, "valuation": {"income": {"v": 110.0}}, "abs": {"mean_price": 1050200.0, "quarter": "2026-Q3"}},
    "rates": {"nz": {"value": 2.75, "month": "2026-11", "changed": "2026-09", "previous": 2.5}, "au": {"value": 4.85, "month": "2026-11", "changed": "2026-11", "previous": 4.6},
              "series": [{"m": "2025-12", "nz": 2.25, "au": 3.6}, {"m": "2026-08", "nz": 2.5, "au": 4.6}, {"m": "2026-09", "nz": 2.75, "au": 4.6},
                         {"m": "2026-10", "nz": 2.75, "au": 4.6}, {"m": "2026-11", "nz": 2.75, "au": 4.85}]},
    "outlook": {"official": {"years": [2026, 2027], "kinds": ["forecast", "forecast"], "name": "HYEFU"}, "nz": [{"title": "t", "date": "2026-12-01"}]},
}
BRIEF = {"NZ": {"value": 3.0, "as_of": "2026-12-11", "changed_on": "2026-12-10", "previous": 2.75}}


def test_build_keeps_last_values_when_sources_are_down():
    d = hz.build({}, PREV)
    assert hz.validate(d) == []                                             # 지난 값으로도 올릴 수 있다
    assert d["nz"]["index"]["stale"] and d["au"]["index"]["yoy"] == 8.3 and d["sync"]["stale"] and d["sync"]["corr_10y"] == 0.6
    assert d["nz"]["valuation"]["income"]["v"] == 123.5 and d["au"]["abs"]["mean_price"] == 1050200.0
    assert d["outlook"]["official"]["stale"] and d["outlook"]["nz"][0]["title"] == "t"
    for w in ("BIS 집값 지수 접속 실패 — 지난 값 유지", "호주 통계청 접속 실패 — 지난 값 유지", "OECD 소득·렌트 대비 집값 접속 실패 — 지난 값 유지"):
        assert w in d["warnings"]
    assert "stale" not in PREV["nz"]["index"] and "stale" not in PREV["outlook"]["official"]      # 지난 파일은 건드리지 않음
    fresh = hz.build({"bis_spp": BIS}, PREV)                                # 다시 받으면 새 값
    assert "stale" not in fresh["nz"]["index"] and "stale" not in fresh["sync"] and not any("BIS 집값" in w for w in fresh["warnings"])


def test_rates_continue_from_the_last_file_when_bis_is_down():
    """BIS 가 통째로 멈춰도 브리핑의 최신 OCR(3.0%)이 집값 화면에 이어진다."""
    d = hz.build({"brief_rates": BRIEF}, PREV)
    nz, au = d["rates"]["nz"], d["rates"]["au"]
    assert (nz["value"], nz["previous"], nz["changed_on"], nz["as_of"], nz["month"], nz["year_ago"]) == (3.0, 2.75, "2026-12-10", "2026-12-11", "2026-12", 2.25)
    assert au["value"] == 4.85 and au["month"] == "2026-11" and "as_of" not in au
    assert d["rates"]["series"][-1] == {"m": "2026-12", "nz": 3.0, "au": None} and len(d["rates"]["series"]) == 6
    # 다음 실행: 아직 월말이 아니던 값은 더 최근 값으로 바뀌고, 새 값이 없으면 날짜까지 그대로 이어진다
    again = hz.build({"brief_rates": {"NZ": {"value": 3.25, "as_of": "2026-12-18", "changed_on": "2026-12-17"}}}, d)
    assert again["rates"]["nz"]["value"] == 3.25 and again["rates"]["nz"]["changed_on"] == "2026-12-17" and len(again["rates"]["series"]) == 6
    same = hz.build({}, d)
    assert same["rates"]["nz"] == nz and same["rates"]["series"] == d["rates"]["series"]
    # BIS 가 돌아오면 월말·일별 자료가 다시 기준
    back = hz.build({"bis_cbpol": CB_M, "bis_cbpol_d": CB_D, "brief_rates": BRIEF}, d)
    assert back["rates"]["nz"]["value"] == 3.0 and back["rates"]["au"]["month"] == "2026-12" and not any("정책금리" in w for w in back["warnings"])


def test_main_keeps_the_file_when_nothing_was_fetched(tmp_path, monkeypatch):
    f = tmp_path / "housing.json"
    f.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(hz, "OUT", f)
    monkeypatch.setattr(hz, "fetch_all", lambda: {})
    assert hz.main([]) == 1 and f.read_text(encoding="utf-8") == "{}"
