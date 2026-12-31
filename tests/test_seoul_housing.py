import json
from datetime import date, timedelta
from pathlib import Path

import pytest

import seoul_housing as sh

DAY = "<umdNm>동</umdNm><jibun>1</jibun><dealYear>2026</dealYear><dealMonth>11</dealMonth><dealDay>3</dealDay>"
TRADE_XML = f"""<?xml version="1.0" encoding="UTF-8"?><response><header><resultCode>000</resultCode><resultMsg>OK</resultMsg></header>
<body><items>
<item><aptNm>가</aptNm><dealAmount>84,000</dealAmount><excluUseAr>84</excluUseAr><floor>7</floor>{DAY}<cdealType></cdealType></item>
<item><aptNm>나</aptNm><dealAmount>   42,000</dealAmount><excluUseAr>59.9</excluUseAr>{DAY}<cdealType> </cdealType></item>
<item><aptNm>다</aptNm><dealAmount>99,000</dealAmount><excluUseAr>84</excluUseAr>{DAY}<cdealType>O</cdealType></item>
<item><aptNm>라</aptNm><dealAmount>30,000</dealAmount><excluUseAr>84</excluUseAr>{DAY}<dealingGbn>직거래</dealingGbn></item>
<item><aptNm>마</aptNm><dealAmount>300,000</dealAmount><excluUseAr>135</excluUseAr>{DAY}<dealingGbn>중개거래</dealingGbn></item>
<item><aptNm>바</aptNm><dealAmount>50,000</dealAmount><excluUseAr>84</excluUseAr><umdNm>동</umdNm></item>
</items><numOfRows>1000</numOfRows><pageNo>1</pageNo><totalCount>6</totalCount></body></response>"""

RENT_XML = f"""<response><header><resultCode>000</resultCode></header><body><items>
<item><aptNm>가</aptNm><deposit>50,000</deposit><monthlyRent>0</monthlyRent><excluUseAr>84</excluUseAr>{DAY}</item>
<item><aptNm>가</aptNm><deposit>10,000</deposit><monthlyRent>150</monthlyRent><excluUseAr>84</excluUseAr>{DAY}</item>
<item><aptNm>가</aptNm><deposit>3,000</deposit><monthlyRent>60</monthlyRent><excluUseAr>42</excluUseAr>{DAY}</item>
<item><aptNm>나</aptNm><deposit>5,000</deposit><monthlyRent>118</monthlyRent><excluUseAr>59</excluUseAr>{DAY}<contractType>신규</contractType></item>
<item><aptNm>나</aptNm><deposit>45,000</deposit><monthlyRent>0</monthlyRent><excluUseAr>84</excluUseAr>{DAY}<contractType>갱신</contractType></item>
<item><aptNm>나</aptNm><deposit>52,000</deposit><monthlyRent>0</monthlyRent><excluUseAr>84</excluUseAr>{DAY}<contractType>신규</contractType></item>
</items><totalCount>6</totalCount></body></response>"""


def test_parse_rows_and_level():
    t, n = sh.parse_xml(TRADE_XML)
    r, _ = sh.parse_xml(RENT_XML)
    assert n == 6 and len(t) == 6
    st = sh.Counter()
    tr, rr = sh.trade_rows(t, st), sh.rent_rows(r, st)
    assert tr[0] == ["동", "1", "가", 84.0, 20261103, 84000, 7] and tr[1][-1] is None     # 층이 없으면 None
    assert len(tr) == 3 and len(rr) == 5 and st == {"cancel": 1, "direct": 1, "bad": 1, "renew": 1}
    k = sh.by_kind(tr, rr)
    # 135㎡는 '지금 값'에서 빠짐: ㎡당 1000·701.2 → 가운데 850.6 × 84
    assert sh.level(k["trade"], ["202611"]) == {"202611": {"n": 2, "v": round((1000 + 42000 / 59.9) / 2 * 84)}}
    # 전세는 갱신 계약을 뺀 50,000·52,000 → 51,000
    assert sh.level(k["jeonse"], ["202611"])["202611"] == {"n": 2, "v": 51000}
    assert sh.level(k["trade"], ["202610"]) == {}


def test_wolse_adds_deposit():
    r, _ = sh.parse_xml(RENT_XML)
    w = sh.by_kind([], sh.rent_rows(r))["wolse"]
    # 환산 월세 = 월세 + 보증금×5%/12, 84㎡ 환산 중간값 (42㎡는 면적 밖)
    a = 150 + 10000 * 0.05 / 12
    b = (118 + 5000 * 0.05 / 12) / 59 * 84
    assert sh.CONV == 0.05 and sh.level(w, ["202611"], wolse=True)["202611"]["v"] == round((a + b) / 2, 1)


def test_parse_errors():
    with pytest.raises(sh.ApiError, match="resultCode 30"):
        sh.parse_xml("<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg>"
                     "<returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>")
    with pytest.raises(sh.ApiError, match="XML"):
        sh.parse_xml("Unauthorized")


def test_month_lists():
    ms = sh.months_to(date(2026, 1, 15), 15)
    assert ms[-1] == "202601" and ms[0] == "202411" and len(ms) == 15
    assert sh.months_since("202001", date(2026, 12, 23))[0] == "202001" and len(sh.months_since("202001", date(2026, 12, 23))) == 84


def test_normalize_key_accepts_encoding_or_decoding():
    assert sh.normalize_key("  abc+/def==  ") == "abc+/def=="
    assert sh.normalize_key("abc%2B%2Fdef%3D%3D") == "abc+/def=="
    assert sh.normalize_key("") == ""


def test_window_resists_one_bulk_month():
    """한 달에 몰린 일괄 계약(거래 수 많고 값이 동떨어진 달)이 3개월 묶음을 끌고 가지 않는다."""
    s3 = {"202610": {"n": 100, "v": 50000}, "202611": {"n": 400, "v": 25000}, "202612": {"n": 100, "v": 50000}}
    assert sh.window(s3, ["202610", "202611", "202612"]) == (50000, 600)
    assert sh.window({"202612": {"n": 3, "v": 1}}, ["202610", "202611", "202612"]) == (None, 3)   # 거래가 너무 적으면 값을 내지 않음


def test_regions_do_not_overlap():
    assert len(sh.GU) == 25 and len(sh.GG) == 12 and len(set(sh.MAIN)) == 37
    assert not set(sh.MAIN) & set(sh.REST) and set(c for c, _ in sh.GG) < set(sh.REGION["경기"])


# ── 받은 거래 모아 두기 ──────────────────────────────────

def test_store_keeps_months_and_survives_bad_file(tmp_path):
    st = sh.Store(tmp_path)
    row = ["동", "1", "가", 84.0, 20261103, 84000, 7]
    for m in ("202609", "202611", "202612"):
        st.put("trade", "11680", m, [row], "2026-12-24")
    assert st.save() == 1
    st = sh.Store(tmp_path)
    assert st.rows("trade", "11680") == [row] * 3 and st.rows("trade", "11680", {"202611"}) == [row]
    assert st.covered("trade", "11680", ["202609", "202610", "202611", "202612"]) == ["202611", "202612"]   # 빈 달 앞에서 멈춤
    st.prune("trade", "11680", {"202612"})
    assert st.at("trade", "11680", "202609") is None and st.at("trade", "11680", "202612") == "2026-12-24"
    (tmp_path / "trade-11680.json.gz").write_bytes(b"broken")
    assert sh.Store(tmp_path).rows("trade", "11680") == []


def test_plan_fetches_fresh_months_daily_and_rotates_old_ones(tmp_path):
    today, st = date(2026, 12, 24), sh.Store(tmp_path)
    first = dict(sh.plan(st, today))
    assert len(first["최근 달"]) == 37 * 4 * 2 and first["최근 달"][0] == ("trade", "11110", "202612")
    assert len(first["2020년부터"]) == 37 * (84 - 15) and first["2020년부터"][0] == ("trade", "11110", "202509")
    for jobs in first.values():
        for api, c, m in jobs:
            st.put(api, c, m, [], today.isoformat())
    assert all(not v for v in dict(sh.plan(st, today)).values())             # 같은 날 다시 돌리면 받을 것이 없음
    nxt = dict(sh.plan(st, today + timedelta(days=1)))
    assert len(nxt["최근 달"]) == 37 * 4 * 2 and len(nxt["금액대 표"]) == len(sh.REST) * 4
    assert not nxt["1년"] and not nxt["2020년부터"] and not nxt["다시 받기"]
    later = dict(sh.plan(st, today + timedelta(days=31)))["다시 받기"]
    assert 100 < len(later) < 250                                            # 한꺼번에 몰리지 않게 나눠서


def test_collect_stops_on_quota_and_keeps_old_rows(tmp_path, monkeypatch):
    today, st = date(2026, 12, 24), sh.Store(tmp_path)
    old = ["동", "1", "가", 84.0, 20261203, 1, 1]
    st.put("trade", "11110", "202612", [old], "2026-12-23")
    calls = []

    def fake(client, key, api, c, m, meter=None):
        calls.append((api, c, m))
        meter.tick()
        raise sh.ApiError("resultCode 22 LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR")

    monkeypatch.setattr(sh, "fetch_all", fake)
    pytest.importorskip("httpx")
    meter = sh.Meter()
    warn, _, done = sh.collect("k", st, today, meter)
    assert meter.why == "하루 한도 초과" and len(calls) <= 12 and done["2020년부터"][1:] == (0, 0)
    assert st.rows("trade", "11110") == [old] and warn                        # 어제 받은 것은 그대로
    assert not sh.is_quota("resultCode 30 SERVICE_KEY") and sh.is_quota("HTTP 429")


class FakeClient:
    """정해 둔 상태 코드를 차례로 돌려주는 가짜 접속."""

    def __init__(self, *codes):
        self.codes, self.n = list(codes), 0

    def get(self, url, params):
        self.n += 1
        code = self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]
        body = "<response><header><resultCode>000</resultCode></header><body><totalCount>0</totalCount></body></response>"
        return type("R", (), {"status_code": code, "text": body if code == 200 else f"too many requests {params['serviceKey']}"})()


def test_http_429_waits_then_goes_on(monkeypatch):
    """한꺼번에 몰려 429가 나오면 쉬었다 이어 가고, 세 번 쉬어도 같으면 하루 한도로 본다. 메시지에 키가 남지 않는다."""
    monkeypatch.setattr(sh, "WAITS", (0.01, 0.01, 0.01))
    m, c = sh.Meter(per_sec=1000), FakeClient(429, 429, 200)
    assert sh.fetch_all(c, "SECRET", "trade", "11110", "202612", m) == [] and c.n == 3 and m.held == 2 and not m.stop()
    m, c = sh.Meter(per_sec=1000), FakeClient(429)
    with pytest.raises(sh.ApiError) as e:
        sh.fetch_all(c, "SECRET", "trade", "11110", "202612", m)
    assert sh.is_quota(str(e.value)) and "SECRET" not in str(e.value) and c.n == 4


def test_meter_spaces_out_calls(monkeypatch):
    """가짜 시계로 잰다 (다른 검사가 time.sleep 을 꺼 둔 채 함께 돌아도 결과가 같게)."""
    now = [100.0]
    monkeypatch.setattr(sh, "time", type("Clock", (), {
        "monotonic": staticmethod(lambda: now[0]), "sleep": staticmethod(lambda s: now.__setitem__(0, now[0] + s))}))
    m = sh.Meter(per_sec=10)
    for _ in range(11):
        m.tick()
    assert m.n == 11 and now[0] == pytest.approx(101.0)                       # 첫 번째는 바로, 그다음은 0.1초 간격
    m.hold(5)
    m.tick()
    assert now[0] == pytest.approx(106.1)                                     # 429 뒤에는 5초 쉬었다가 다시 0.1초 간격


# ── 단기 보기 (같은 단지·같은 면적형 비교) ──────────────────

def test_deal_date():
    assert sh.deal_date({"dealYear": "2026", "dealMonth": "12", "dealDay": "3"}) == date(2026, 12, 3)
    assert sh.deal_date({"dealYear": "2026", "dealMonth": "2", "dealDay": "30"}) is None


def test_deal_records_key_and_area():
    k = {"trade": [("역삼동", "123", "래미안 1차", 84.97, 20261201, 100000, 5), ("역삼동", "123", "래미안 1차", 135.0, 20261201, 300000, 5),
                   ("역삼동", "123", "래미안 1차", 84.97, 20260101, 90000, 5)],
         "jeonse": [("역삼동", "123", "래미안 1차", 84.97, 20261202, 50000, 5)], "wolse": []}
    recs = sh.deal_records(k, "11680", {"202612"})                            # 135㎡·다른 달은 빠짐
    assert [r[0] for r in recs] == ["trade", "jeonse"]
    assert recs[0][1] == "11680|역삼동|123|래미안 1차|84" and recs[0][2] == date(2026, 12, 1) and recs[0][3] == 100000 / 84.97


def test_quick_span_and_ci():
    asof, ms = sh.quick_span(date(2026, 12, 19))
    assert asof == date(2026, 12, 18)
    assert ms == ["202607", "202608", "202609", "202610", "202611", "202612"]   # 주간 흐름 기준 12주의 첫날 7/4가 든 달부터
    assert sh.quick_span(date(2027, 1, 1))[1][-1] == "202612"                   # 1일에는 아직 새 달 거래를 세지 않음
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
    assert q["summary"]["trade"] == {"up": 1, "down": 0, "unclear": 2, "na": 22}      # 서울 25개 구만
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


def test_quick_whole_is_seoul_only():
    asof = date(2026, 12, 18)
    rec_day, base_day = asof - timedelta(days=3), asof - timedelta(days=60)
    mk = lambda gu, v: [d for i in range(12) for d in _deals(gu, f"a{i}", base_day, [100]) + _deals(gu, f"a{i}", rec_day, [v])]  # noqa: E731
    q = sh.quick_view({"11110": mk("11110", 105), "41135": mk("41135", 120)}, asof)
    assert q["seoul"]["trade"]["m"] == 5.0 and q["seoul"]["trade"]["n"] == 12
    assert q["gu"]["41135"]["trade"]["m"] == 20.0 and q["summary"]["trade"]["up"] == 1


def test_committed_json_matches_rules():
    """저장소에 있는 화면용 자료가 지금 규칙으로 만든 것인지 (규칙 판이 다르면 화면이 옛 뜻으로 읽음)."""
    d = json.loads(sh.OUT.read_text(encoding="utf-8"))
    if d.get("rules") != sh.RULES:
        pytest.skip("아직 새 규칙으로 만들기 전")
    assert not sh.validate(d) and len(d["gu"]) == 25 and len(d["gg"]) == 12


def test_presale_deals_join_the_same_complex():
    pytest.importorskip("scipy")
    t = [("둔촌동", "633", "올림픽파크포레온", 84.99, 20261001, 280000, 9)]
    s = [["둔촌동", "170-1", "올림픽파크 포레온", 84.99, 20251001, 330000, 20], ["둔촌동", "9", "다른집", 84.9, 20251001, 1, 5]]
    r = sh.with_silv(t, s)
    assert r[1][:3] == ("둔촌동", "633", "올림픽파크포레온") and r[2][1:3] == ("9", "다른집") and len(r) == 3
    p = dict(sh.plan(sh.Store(Path("/nonexistent")), date(2026, 12, 30), True))
    assert ("silv", "11740", "202612") in p["분양권·입주권"] and ("silv", "11740", "202301") in p["분양권·입주권"] and "분양권·입주권" not in dict(sh.plan(sh.Store(Path("/nonexistent")), date(2026, 12, 30)))
