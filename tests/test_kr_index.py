"""같은 집끼리만 견주는 계산(kr_index.py). numpy·scipy 가 없는 곳(ci.yml)에서는 건너뛰고, seoul-housing.yml 에서 돌린다."""
import math
import random
from datetime import date, timedelta

import pytest

pytest.importorskip("numpy")
pytest.importorskip("scipy")

import kr_index as K  # noqa: E402
import seoul_housing as sh  # noqa: E402

LAST = date(2026, 12, 23)
MONTHS = sh.months_since("202001", LAST)


def deals(price, homes=40, per_month=20, months=MONTHS, seed=3, pick=None, noise=0.01):
    """달마다 homes 채 가운데 per_month 건. price(집 번호, 달 차례) = 그 집의 그 달 값(만원). pick(달 차례, 난수) 로 팔리는 집을 정할 수 있음."""
    r, out = random.Random(seed), []
    for t, m in enumerate(months):
        for _ in range(per_month):
            h = pick(t, r) if pick else r.randrange(homes)
            d = min(date(int(m[:4]), int(m[4:]), 1 + r.randrange(28)), LAST)
            out.append(("동", str(h), f"단지{h}", 84.97, d.year * 10000 + d.month * 100 + d.day, price(h, t) * math.exp(r.gauss(0, noise)), 10))
    return out


def test_mix_of_sold_homes_is_not_a_price_change():
    """값은 그대로인데 최근 석 달에 비싼 집만 팔린 경우: 중간값은 두 배 가까이 뛰지만 지수는 그대로."""
    n = len(MONTHS)
    pick = lambda t, r: r.randrange(20, 40) if t >= n - 3 else r.randrange(20) if r.random() < .8 else r.randrange(20, 40)  # noqa: E731
    rows = deals(lambda h, t: 60000 if h < 20 else 120000, pick=pick)
    lv = sh.level(rows, MONTHS)
    assert lv[MONTHS[-1]]["v"] > 1.5 * lv[MONTHS[-6]]["v"]
    x = K.index(K.load(rows, LAST), MONTHS, LAST)
    assert abs(x["chg3"]) < 0.6 and K.sign(x["chg3r"]) == "flat" and abs(x["yoy"]) < 0.8


def test_index_follows_a_steady_rise():
    x = K.index(K.load(deals(lambda h, t: 50000 * (1 + h / 40) * 1.01 ** t), LAST), MONTHS, LAST)
    assert abs(x["chg3"] - 3.0) < 0.6 and abs(x["yoy"] - 12.7) < 0.8
    assert x["chg3r"][0] < x["chg3"] < x["chg3r"][1] and K.sign(x["chg3r"]) == "up"
    assert x["ix"][-1] == 100.0 and x["ix"][0] is None and len(x["ix"]) == 84     # 첫 두 달은 3개월 묶음이 안 됨
    assert x["peak"]["m"] == MONTHS[-1] and x["peak"]["v"] == 0.0
    assert K.index(K.load(deals(lambda h, t: 1, per_month=1), LAST), MONTHS, LAST) is None   # 거래가 너무 적음


def test_unreliable_area_is_left_blank(monkeypatch):
    """한 단지 안에서도 최근 석 달 계약이 제각각(반값부터 두 배까지)이면 90% 범위가 너무 넓어져, 값을 내지 않고 비운다."""
    r = random.Random(8)
    rows = deals(lambda h, t: 200 * (r.choice([.5, 1, 1.6, 2.2]) if t >= len(MONTHS) - 3 else 1), per_month=8)
    assert K.index(K.load(rows, LAST), MONTHS, LAST) is None
    monkeypatch.setattr(K, "WIDE", (999.0, 999.0))
    x = K.index(K.load(rows, LAST), MONTHS, LAST)          # 규칙이 없으면 이런 값이 화면에 나옴
    assert x["chg3"] > 10 and x["chg3r"][1] - x["chg3r"][0] > 30


def test_ground_floor_and_outliers_are_handled():
    """1층은 8% 싸고, 거래의 3%는 동떨어진 값. 최근에 1층이 많이 팔려도 값이 내린 것으로 보지 않는다."""
    r, rows = random.Random(5), []
    for t, m in enumerate(MONTHS):
        for _ in range(40):
            h, low = r.randrange(40), r.random() < (.6 if t >= 81 else .1)
            p = 80000 * (1 + h / 50) * (.92 if low else 1) * math.exp(r.gauss(0, .01)) * (.4 if r.random() < .03 else 1)
            rows.append(("동", str(h), "가", 59.9, int(m) * 100 + 1 + r.randrange(20), p, 1 if low else 9))
    x = K.index(K.load(rows, LAST), MONTHS, LAST)
    assert abs(x["chg3"]) < 0.8 and abs(x["yoy"]) < 0.8


def test_homes_that_rose_at_different_speeds_do_not_bend_the_last_year():
    """오래전에 많이 오른 집(A)과 거의 안 오른 집(B). 최근 2년은 둘 다 그대로인데 팔리는 집이 A에서 B로 옮겨 감 — 7년을 한꺼번에 넣으면 내린 것으로 나온다."""
    price = lambda h, t: 50000 * 1.015 ** min(t, 60) if h < 20 else 100000  # noqa: E731
    pick = lambda t, r: r.randrange(20) if r.random() < (.85 if 60 < t < 76 else .5 if t <= 60 else .15) else r.randrange(20, 40)  # noqa: E731
    D = K.load(deals(price, per_month=40, pick=pick), LAST)
    x = K.index(D, MONTHS, LAST)
    assert abs(x["yoy"]) < 0.8 and abs(x["chg3"]) < 0.6
    t = [MONTHS.index(str(K.ymd(d))[:7].replace("-", "")) for d in D.d]
    b, _, _ = K.fit(D.u, K.np.array(t), D.y, len(MONTHS))
    assert (b[-3:].mean() - b[-15:-12].mean()) < -0.08                             # 한꺼번에 넣었을 때의 가짜 내림


def path(points):
    """(달 차례, 값) 꺾은선 → 달마다 값"""
    out = []
    for (a, x), (b, y) in zip(points[:-1], points[1:]):
        out += [x + (y - x) * i / (b - a) for i in range(b - a)]
    return out + [points[-1][1]]


def test_when_finds_the_month_on_the_way_up():
    # 2021-11(22) 고점 130 → 2023-01(36) 80 → 지금 100: 올라오던 길에 100이던 달
    v = path([(0, 70), (22, 130), (36, 80), (83, 100)])
    w = K.when([round(x, 1) for x in v], MONTHS, {"r": [-25, -20]}, [1, 2])
    assert w["st"] == "below" and w["m"] == "202012" and w["dir"] == "up" and w["low"] == "202301" and w["up"] == 25.0
    # 고점 뒤 계속 내리는 중: '되돌아감'
    v = path([(0, 60), (80, 110), (83, 100)])
    w = K.when([round(x, 1) for x in v], MONTHS, {"r": [-11, -7]}, [-9, -5])
    assert w["st"] == "below" and w["dir"] == "down" and w["m"] == "202505"
    # 고점과 거의 같음 / 신고점 갱신 중 / 고점이지만 오름이 뚜렷하지 않음
    v = [round(x, 1) for x in path([(0, 60), (82, 100.4), (83, 100)])]
    assert K.when(v, MONTHS, {"r": [-1, 0]}, [-1, 1])["st"] == "near"
    v = [round(x, 1) for x in path([(0, 60), (83, 100)])]
    assert K.when(v, MONTHS, {"r": [0, 0]}, [1, 2])["st"] == "new" and K.when(v, MONTHS, {"r": [0, 0]}, [-1, 2])["st"] == "near"
    # 2020년 첫 달보다 낮으면 '언제'를 말하지 않는다
    v = [round(x, 1) for x in path([(0, 120), (20, 150), (83, 100)])]
    w = K.when(v, MONTHS, {"r": [-35, -30]}, [-1, -1])
    assert w["st"] == "below" and w["m"] is None and w["early"]
    assert K.when([None] * 83 + [100], MONTHS) is None


def test_same_lot_two_names():
    """이름이 바뀐 단지는 같은 집, 같은 지번에서 두 이름이 함께 거래되면 다른 집."""
    a = [("동", "1", "옛이름", 84.0, 20250101 + i, 50000, 5) for i in range(5)] + [("동", "1", "새이름", 84.0, 20260601 + i, 60000, 5) for i in range(5)]
    D = K.load(a, LAST)
    assert len(D.names) == 1 and D.names[0] == ("동", "새이름") and len(D.lot) == 1
    b = [("동", "2", n, 84.0, 20260101 + i * 100, 50000, 5) for i in range(5) for n in ("1단지", "2단지")]
    assert len(K.load(b, LAST).names) == 2


def test_leads_compare_with_record_price():
    rows = []
    for c in range(6):                                            # 단지 6곳, 거래액이 큰 5곳만
        for t, m in enumerate(MONTHS[-24:]):
            top = 1.25 if t == 12 else 1.0
            rows.append(("동", str(c), f"단지{c}아파트(1동)", 84.9, int(m) * 100 + 5, 100000 * (6 - c) * top, 10))
            rows.append(("동", str(c), f"단지{c}아파트(1동)", 120.0, int(m) * 100 + 5, 1, 10))   # 큰 평형은 대표로 안 씀
    x = K.leads(K.load(rows, LAST), LAST)
    assert [y["n"] for y in x["list"]] == [f"단지{c}" for c in range(5)] and x["v"] == -20.0
    y = x["list"][0]
    assert y["a"] == 84 and y["cur"] == 600000 and y["max"] == 750000 and y["maxd"] == "2026-01-05" and y["last"] == "2026-12-05"
    # 최근 90일에 여러 건이면 가장 싼 거래로 견주고, 거래를 하나씩 싼 것부터 남긴다 (3층 이하는 뺌)
    rows += [("동", "0", "단지0아파트(1동)", 84.9, 20261210, 570000, 7), ("동", "0", "단지0아파트(1동)", 84.9, 20261211, 630000, 12), ("동", "0", "단지0아파트(1동)", 84.9, 20261212, 400000, 2)]
    y = K.leads(K.load(rows, LAST), LAST)["list"][0]
    assert y["cur"] == 570000 and y["v"] == -24.0 and y["last"] == "2026-12-10" and y["k"] == len(y["deals"])
    assert y["deals"][0] == ["2026-12-10", 570000, 7] and y["deals"][-1] == ["2026-12-11", 630000, 12] and all(p != 400000 for _, p, _ in y["deals"])
    assert K.leads(K.load(rows[:20], LAST), LAST) is None


def test_drops_rank_real_falls_only():
    def home(jb, name, hi, now, area=84.9, n=8):
        old = [("동", jb, name, area, 20250101 + i, 100000, 10) for i in range(n)]
        return old + [("동", jb, name, area, 20251201 + i, hi * .95, 10) for i in range(3)] + [("동", jb, name, area, 20260105, hi, 10)] + [("동", jb, name, area, d, p, 10) for d, p in now]
    rows = home("1", "가아파트(1동)", 150000, [(20261120, 120000), (20261125, 125000), (20261205, 126000)])       # −20%
    rows += home("2", "나", 110000, [(20261110, 104000), (20261112, 105000), (20261201, 60000)])                  # 6억 한 건은 동떨어져서 뺌 → −5.5%
    rows += home("3", "다", 100000, [(20261110, 95000), (20261201, 118000)])                                     # 최저가 뒤에 최고가: 내린 곳이 아님
    rows += home("4", "라", 150000, [(20260915, 108000)])                                                       # 90일 안 거래가 없으면 180일
    rows += home("5", "원룸", 20000, [(20261201, 9000)], area=20.0) + home("6", "드묾", 150000, [(20261201, 130000)], n=1)
    x = K.drops(K.load(rows, LAST), LAST)
    assert [(y["n"], y["v"]) for y in x] == [("라", -28.0), ("가", -20.0), ("나", -5.5)]
    assert x[1]["deals"][0] == ["2026-11-20", 120000, 10] and x[1]["k"] == 3 and x[1]["maxd"] == "2026-01-05"
    assert x[2]["odd"] == 1 and all(p != 60000 for _, p, _ in x[2]["deals"]) and x[0]["last"] == "2026-09-15"


def test_records_count_new_highs():
    base = [("동", "1", "가", 84.0, 20250101 + i, 100000 + i, 9) for i in range(6)]
    now = [("동", "1", "가", 84.0, 20261101, 120000, 9), ("동", "1", "가", 84.0, 20261110, 119000, 9), ("동", "1", "가", 84.0, 20261120, 100000, 9)]
    few = [("동", "2", "나", 84.0, 20261101, 1, 9)]              # 예전 거래가 없는 집은 세지 않음
    assert K.records(K.load(base + now + few, LAST), LAST) == {"n": 3, "hi": 1, "lo": 1}


def test_bands_split_by_price():
    ms = MONTHS[-9:]
    # 5억대는 달마다 +2%, 25억대는 그대로
    a = deals(lambda h, t: 50000 * 1.02 ** (t - 8), months=ms, per_month=60, noise=.005)
    b = [("강", *r[1:]) for r in deals(lambda h, t: 250000, months=ms, per_month=60, seed=9, noise=.005)]
    x = K.bands(K.merge([K.load(a, LAST), K.load(b, LAST)]), K.BANDS["서울"], ms, LAST, boot=60)
    rows = {(r["lo"], r["hi"]): r for r in x["rows"]}
    lo, hi = rows[0, 6], rows[20, 30]
    assert all(abs(v - 2.0) < .7 for v in lo["d"]) and not any(lo["un"])
    assert all(abs(v) < .6 for v in hi["d"]) and sum(hi["un"]) >= 6
    assert rows[12, 15]["d"] == [None] * 8 and len(rows[None, None]["d"]) == 8 and rows[0, 6]["n"][0] == 60


def test_build_from_store(tmp_path, monkeypatch):
    """모아 둔 거래에서 화면용 자료까지: 서울 2곳만 채우고, 한 곳은 2020년부터 다 받지 못한 상태."""
    monkeypatch.setattr(sh, "AREAS", [("11680", "강남구"), ("11350", "노원구"), ("41210", "광명시")])
    monkeypatch.setattr(sh, "REGION", {"서울": ["11680", "11350"], "부산": ["26110"]})
    st = sh.Store(tmp_path)
    for code in ("11680", "11350", "41210"):
        by = {}
        for r in deals(lambda h, t: 100000 * 1.01 ** t, seed=int(code), per_month=40):
            by.setdefault(str(r[4] // 100), []).append(list(r))
        for m in MONTHS:
            if code == "11350" and m == "202105":
                continue                                          # 빈 달: 고점·언제 가격은 아직 못 냄
            st.put("trade", code, m, by[m], "2026-12-24")
            st.put("rent", code, m, [["동", str(i), "가", 84.0, int(m) * 100 + 1 + i, 50000, 0, 5] for i in range(12)], "2026-12-24")
    d = sh.build(st, LAST, "2026-12-24T09:00+09:00")
    gn, nw = d["gu"]
    assert gn["trade"]["dir"] == "up" and abs(gn["trade"]["chg3"] - 3) < .7 and abs(nw["trade"]["chg3"] - 3) < .7
    assert gn["jeonse"]["chg3"] == 0.0 and gn["jeonse"]["dir"] == "flat" and gn["wolse"]["chg3"] is None and gn["wolse"]["dir"] is None
    assert len(gn["trade"]["series"]) == 15 and gn["trade"]["series"][-1][1] == round(gn["trade"]["now"]) and gn["trade"]["series"][0][1]
    assert gn["jeonse"]["series"][1][1] is None and gn["jeonse"]["series"][2][1] == 50000   # 전월세는 15개월만 모아 첫 두 달은 3개월 묶음이 안 됨
    assert set(d["price"]["areas"]) == {"11680", "41210"} and d["price"]["areas"]["11680"]["when"]["st"] == "new"
    assert d["summary"]["trade"] == {"up": 2, "down": 0, "flat": 0} and len(d["gg"]) == 1
    assert list(d["bands"]["reg"]) == ["서울"] and len(d["bands"]["months"]) == 9
    assert (date.fromisoformat(d["asof"]) + timedelta(days=1)).isoformat() == "2026-12-24"
