from datetime import datetime

import pytest

import seoul_housing as sh

TRADE_XML = """<?xml version="1.0" encoding="UTF-8"?><response><header><resultCode>000</resultCode><resultMsg>OK</resultMsg></header>
<body><items>
<item><aptNm>가</aptNm><dealAmount>84,000</dealAmount><excluUseAr>84</excluUseAr><dealYear>2026</dealYear><dealMonth>11</dealMonth><cdealType></cdealType></item>
<item><aptNm>나</aptNm><dealAmount>   42,000</dealAmount><excluUseAr>59.9</excluUseAr><cdealType> </cdealType></item>
<item><aptNm>다</aptNm><dealAmount>99,000</dealAmount><excluUseAr>84</excluUseAr><cdealType>O</cdealType></item>
<item><aptNm>라</aptNm><dealAmount>30,000</dealAmount><excluUseAr>84</excluUseAr><dealingGbn>직거래</dealingGbn></item>
<item><aptNm>마</aptNm><dealAmount>300,000</dealAmount><excluUseAr>135</excluUseAr><dealingGbn>중개거래</dealingGbn></item>
</items><numOfRows>1000</numOfRows><pageNo>1</pageNo><totalCount>5</totalCount></body></response>"""

RENT_XML = """<response><header><resultCode>000</resultCode></header><body><items>
<item><deposit>50,000</deposit><monthlyRent>0</monthlyRent><excluUseAr>84</excluUseAr></item>
<item><deposit>10,000</deposit><monthlyRent>150</monthlyRent><excluUseAr>84</excluUseAr></item>
<item><deposit>3,000</deposit><monthlyRent>60</monthlyRent><excluUseAr>42</excluUseAr></item>
<item><deposit>5,000</deposit><monthlyRent>118</monthlyRent><excluUseAr>59</excluUseAr><contractType>신규</contractType></item>
<item><deposit>45,000</deposit><monthlyRent>0</monthlyRent><excluUseAr>84</excluUseAr><contractType>갱신</contractType></item>
<item><deposit>52,000</deposit><monthlyRent>0</monthlyRent><excluUseAr>84</excluUseAr><contractType>신규</contractType></item>
</items><totalCount>6</totalCount></body></response>"""


def test_parse_and_aggregate():
    t, n = sh.parse_xml(TRADE_XML)
    r, _ = sh.parse_xml(RENT_XML)
    assert n == 5 and len(t) == 5
    st = sh.Counter()
    agg = sh.aggregate(t, r, st)
    # 해제(O)·직거래·135㎡ 제외, ㎡당 1000·701.2 → 중간값 850.6 × 84
    assert agg["trade"]["n"] == 2 and agg["trade"]["v"] == round((1000 + 42000 / 59.9) / 2 * 84)
    # 갱신 계약·42㎡ 제외: 전세는 신규 50,000·52,000 → 51,000
    assert agg["jeonse"] == {"n": 2, "v": 51000}
    assert agg["wolse"]["n"] == 2
    assert st == {"cancel": 1, "direct": 1, "size": 2, "renew": 1}


def test_wolse_median():
    r, _ = sh.parse_xml(RENT_XML)
    # 환산 월세 = 월세 + 보증금×5%/12: (150 + 10,000×0.05/12)/84㎡, (118 + 5,000×0.05/12)/59㎡ → 84㎡ 환산 중간값 (42㎡는 면적 밖)
    a = 150 + 10000 * 0.05 / 12
    b = (118 + 5000 * 0.05 / 12) / 59 * 84
    assert sh.CONV == 0.05 and sh.aggregate([], r)["wolse"]["v"] == round((a + b) / 2, 1)


def test_parse_errors():
    with pytest.raises(sh.ApiError, match="resultCode 30"):
        sh.parse_xml("<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"
                     "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")
    with pytest.raises(sh.ApiError, match="XML"):
        sh.parse_xml("Unauthorized")


def test_months_back_skips_current_month():
    ms = sh.months_back(datetime(2026, 1, 15), 15)
    assert ms[-1] == "202512" and ms[0] == "202410" and len(ms) == 15


def test_trend_and_build():
    months = sh.months_back(datetime(2026, 12, 15), 15)
    series = {m: {"n": 20, "v": 100000} for m in months}
    for m in months[-3:]:
        series[m] = {"n": 20, "v": 103000}
    t = sh.trend(series, months)
    assert t["chg3"] == 3.0 and t["yoy"] == 3.0 and t["dir"] == "up" and t["n3"] == 60
    thin = {m: {"n": 2, "v": 1} for m in months}
    assert sh.trend(thin, months)["dir"] is None            # 거래가 너무 적으면 판정 안 함
    monthly = {c: {m: {"trade": series[m], "jeonse": series[m]} for m in months} for c, _ in sh.GU}
    d = sh.build(monthly, months, "2026-12-15T09:00+09:00")
    assert d["rules"] == sh.RULES and d["area"] == list(sh.AREA) and d["conv"] == sh.CONV
    assert d["summary"]["trade"]["up"] == 25 and d["summary"]["wolse"] == {"up": 0, "down": 0, "flat": 0}
    assert d["gu"][0]["ko"] == "종로구" and len(d["gu"][0]["trade"]["series"]) == 15 and not sh.validate(d)
    assert sh.validate({"gu": []})


def test_normalize_key_accepts_encoding_or_decoding():
    assert sh.normalize_key("  abc+/def==  ") == "abc+/def=="
    assert sh.normalize_key("abc%2B%2Fdef%3D%3D") == "abc+/def=="
    assert sh.normalize_key("") == ""


def test_window_resists_one_bulk_month():
    """한 달에 몰린 일괄 계약(거래 수 많고 값이 동떨어진 달)이 3개월 묶음을 끌고 가지 않는다."""
    months = sh.months_back(datetime(2026, 12, 15), 15)
    series = {m: {"n": 100, "v": 50000} for m in months}
    series[months[-4]] = {"n": 400, "v": 25000}     # 직전 3개월 중 한 달: 공공임대 일괄 계약 같은 달
    t = sh.trend(series, months)
    assert t["chg3"] == 0.0 and t["dir"] == "flat"   # 거래 수 가중이면 +60%로 '상승'이 됐을 것


# ── 단기 보기 (같은 단지·같은 면적형 비교) ──────────────────
from datetime import date, timedelta  # noqa: E402


def test_deal_date_and_key():
    it = {"dealYear": "2026", "dealMonth": "12", "dealDay": "3", "aptNm": " 래미안  1차 ", "umdNm": "역삼동", "jibun": "123", "excluUseAr": "84.97"}
    assert sh.deal_date(it) == date(2026, 12, 3)
    assert sh.apt_key(it, "11680") == "11680|역삼동|123|래미안 1차|84"          # 면적형 = 전용면적 정수 부분
    assert sh.apt_key({**it, "aptSeq": "11680-55"}, "11680") == "11680|11680-55|84"   # 단지 일련번호가 있으면 그것으로
    assert sh.deal_date({"dealYear": "2026", "dealMonth": "2", "dealDay": "30"}) is None
    assert sh.apt_key({"excluUseAr": "84"}, "11680") is None


def test_deal_records_use_same_exclusions():
    day = {"dealYear": "2026", "dealMonth": "12", "dealDay": "1", "umdNm": "동", "jibun": "1", "aptNm": "가"}
    trades = [{**day, "dealAmount": "100,000", "excluUseAr": "84"},
              {**day, "dealAmount": "90,000", "excluUseAr": "84", "cdealType": "O"},        # 해제
              {**day, "dealAmount": "80,000", "excluUseAr": "84", "dealingGbn": "직거래"},  # 직거래
              {**day, "dealAmount": "300,000", "excluUseAr": "135"}]                         # 면적 밖
    rents = [{**day, "deposit": "50,000", "monthlyRent": "0", "excluUseAr": "84"},
             {**day, "deposit": "10,000", "monthlyRent": "100", "excluUseAr": "84"},
             {**day, "deposit": "45,000", "monthlyRent": "0", "excluUseAr": "84", "contractType": "갱신"}]
    recs = sh.deal_records(trades, rents, "11110")
    assert [r[0] for r in recs] == ["trade", "jeonse", "wolse"]
    assert recs[0][1] == "11110|동|1|가|84" and recs[0][2] == date(2026, 12, 1) and recs[0][3] == 100000 / 84


def test_quick_span_and_ci():
    asof, ms = sh.quick_span(date(2026, 12, 19))
    assert asof == date(2026, 12, 18)
    assert ms == ["202607", "202608", "202609", "202610", "202611", "202612"]   # 주간 흐름 기준 12주의 첫날 7/4가 든 달부터
    tm, lo, hi = sh.trim_ci(list(range(1, 21)))          # 20개 중 위아래 4개씩 잘라낸 평균
    assert tm == 10.5 and abs((tm - lo) - (hi - tm)) < 1e-9
    # 윈저화 표준편차 sd([5]*5 + 6..15 + [16]*5) = 4.5015, 자유도 11 → t 1.796, 반폭 = 1.796 × 4.1294 / (0.6 × √20)
    assert abs((hi - tm) - 1.796 * 4.50146 / (0.6 * 20 ** 0.5)) < 1e-3
    assert sh.t90(5) == 2.015 and abs(sh.t90(60) - 1.671) < 0.002 and abs(sh.t90(10 ** 6) - 1.645) < 0.001


def _deals(gu, key, when, vals, kind="trade"):
    return [(kind, f"{gu}|{key}|84", when, v) for v in vals]


def test_quick_view_compares_same_complex():
    asof = date(2026, 12, 18)
    rec_day, base_day = asof - timedelta(days=3), asof - timedelta(days=60)
    recs: dict = {}
    # 종로: 단지 12곳 모두 직전 12주 100 → 최근 4주 106 → +6%, 뚜렷하게 오름
    recs["11110"] = [d for i in range(12) for d in _deals("11110", f"a{i}", base_day, [100, 100]) + _deals("11110", f"a{i}", rec_day, [106])]
    # 중구: 오른 단지·내린 단지가 섞임 → 뚜렷하지 않음
    recs["11140"] = [d for i in range(12) for d in _deals("11140", f"b{i}", base_day, [100]) + _deals("11140", f"b{i}", rec_day, [103 if i % 2 else 97])]
    # 용산: 단지 3곳뿐 → 판정 없음
    recs["11170"] = [d for i in range(3) for d in _deals("11170", f"c{i}", base_day, [100]) + _deals("11170", f"c{i}", rec_day, [110])]
    # 성동: 비싼 단지(200)·싼 단지(50) 값은 그대로인데 최근 4주에 싼 단지 거래가 몰림 → 단순 중간값은 크게 '하락'이지만 같은 단지 비교는 0
    recs["11200"] = ([d for i in range(10) for d in _deals("11200", f"x{i}", base_day, [200, 200, 200]) + _deals("11200", f"x{i}", rec_day, [200])]
                     + [d for i in range(10) for d in _deals("11200", f"y{i}", base_day, [50]) + _deals("11200", f"y{i}", rec_day, [50, 50, 50, 50])])
    q = sh.quick_view(recs, asof)
    jongno, junggu, yongsan, seongdong = (q["gu"][c]["trade"] for c in ("11110", "11140", "11170", "11200"))
    assert jongno["m"] == 6.0 and jongno["sig"] == 1 and jongno["n"] == 12 and jongno["c"] == 12
    assert junggu["sig"] == 0 and junggu["lo"] < 0 < junggu["hi"]
    assert yongsan["sig"] is None and yongsan["m"] is None and yongsan["n"] == 3
    assert seongdong["m"] == 0.0 and seongdong["sig"] == 0
    assert q["summary"]["trade"] == {"up": 1, "down": 0, "unclear": 2, "na": 22}
    assert q["recent"] == ["2026-11-21", "2026-12-18"] and q["base"] == ["2026-08-29", "2026-11-20"]
    assert q["seoul"]["trade"]["n"] == 12 + 12 + 3 + 20
    assert (jongno["up"], jongno["same"], jongno["dn"]) == (12, 0, 0) and (junggu["up"], junggu["dn"]) == (6, 6)
    assert (seongdong["up"], seongdong["same"], seongdong["dn"]) == (0, 20, 0)


def test_quick_ties_do_not_hide_a_shift():
    # 전세처럼 같은 금액 계약이 많아 단지 40%는 그대로(0), 35%는 +3%, 25%는 −3% → 가운데 값은 0이지만 오름 쏠림이 있음
    asof = date(2026, 12, 18)
    rec_day, base_day = asof - timedelta(days=3), asof - timedelta(days=60)
    rows = []
    for i in range(300):
        new = 100 if i < 120 else 103 if i < 225 else 97
        rows += _deals("11680", f"j{i}", base_day, [100, 100], "jeonse") + _deals("11680", f"j{i}", rec_day, [new], "jeonse")
    j = sh.quick_view({"11680": rows}, asof)["gu"]["11680"]["jeonse"]
    assert (j["up"], j["same"], j["dn"]) == (105, 120, 75)
    assert 0.3 < j["m"] < 0.7 and j["lo"] > 0 and j["sig"] == 1


def test_quick_weekly_line_against_fixed_base():
    asof = date(2026, 12, 18)
    q0 = sh.quick_view({}, asof)
    weeks = q0["weeks"]
    assert len(weeks) == 12 and weeks[-1] == {"s": "2026-12-12", "e": "2026-12-18", "prov": True}
    assert [w["prov"] for w in weeks].count(True) == 5                 # 끝난 지 30일이 안 된 주(신고가 더 들어올 수 있음)
    assert q0["wbase"] == ["2026-07-04", "2026-09-25"]
    b0 = date(2026, 7, 10)
    recs = {"11215": [d for i in range(10) for d in _deals("11215", f"k{i}", b0, [100])
                      + [d2 for w, wk in enumerate(weeks) for d2 in _deals("11215", f"k{i}", date.fromisoformat(wk["e"]), [100 + w])]]}
    line = sh.quick_view(recs, asof)["line"]["trade"]
    assert [p["m"] for p in line] == [float(w) for w in range(12)]     # 고정 기준 대비 주마다 1%씩 높아짐
    assert line[0]["sig"] == 0 and line[-1]["sig"] == 1 and all(p["n"] == 10 for p in line)
    assert sh.validate_quick(sh.quick_view(recs, asof))                 # 구 하나뿐이면 단기 보기를 싣지 않음
