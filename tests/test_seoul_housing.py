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
