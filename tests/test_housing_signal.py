"""집값 흐름 신호(housing_signal.py): 규칙 → 미래를 보지 않는 시험 → 달마다 기록 → 1년 뒤 채점."""
import json

import pytest

import housing_signal as S

FIRST, N = "200001", 60


def market(ix, used=None, rates=None, lag=3, last=None):
    ix = {k: v if isinstance(v, list) else [v] * N for k, v in ix.items()}
    flat = {S.ym(S.mi(FIRST) + i): 5.0 for i in range(-24, N + 6)}
    return S.Market(FIRST, ix, used, {**flat, **(rates or {})}, lag, last)


def ramp(at, step, base=1000.0):
    """at 번째 달부터 달마다 step% 씩 변하는 지수"""
    out = []
    for i in range(N):
        out.append(round(base, 4))
        if i >= at:
            base *= 1 + step / 100
    return out


I = S.mi(FIRST) + 40                                   # 시험하는 자료 달
UP = {S.ym(I + 2): 5.6}                                # 신호가 나오는 때(자료 달 + 3) 바로 앞 달의 금리가 반년 전보다 0.6 높음


def test_months_count_across_years():
    assert S.ym(S.mi("201512") + 1) == "201601" and S.mi("202609") - S.mi("202509") == 12


def test_rising_flat_and_risk():
    m = market({"up": ramp(30, 0.4), "flat": 1000.0, "down": ramp(30, -0.4)}, rates=UP)
    assert m.state("up", I) == "u"
    assert m.state("flat", I) == "m"                   # 금리가 올라도 값·거래가 버티면 위험이 아님
    assert m.state("down", I) == "d"
    assert market({"down": ramp(30, -0.4)}).state("down", I) == "m"      # 값만 내린 것은 위험으로 보지 않음(시험에서 효과가 약했음)


def test_fewer_sales_with_rising_rates_is_a_risk_even_if_price_rises():
    used = [100] * (N - 25) + [85] * 25                # 1년 전보다 15% 적음 (3개월 묶음)
    m = market({"a": ramp(30, 0.4)}, {"a": used}, UP)
    assert round(m.vol("a", I)) == -15 and m.state("a", I) == "d"
    assert market({"a": ramp(30, 0.4)}, {"a": used}).state("a", I) == "u"                       # 금리가 그대로면 위험 아님
    assert market({"a": ramp(30, 0.4)}, {"a": [None] * N}, UP).state("a", I) == "u"             # 건수가 없으면 금리와 값만


@pytest.mark.parametrize("v,want", [(5.49, "m"), (5.5, "d")])
def test_rate_line_is_half_a_point(v, want):
    assert market({"a": ramp(30, -0.4)}, rates={S.ym(I + 2): v}).state("a", I) == want


def test_signal_never_sees_later_data():
    a, b = ramp(30, -0.4), ramp(30, -0.4)
    i = I - S.mi(FIRST)
    b[i + 1:] = [9999.0] * (N - i - 1)                 # 뒤의 값과 신호가 나온 뒤의 금리를 바꿔도 신호는 같아야 함
    late = {S.ym(I + 3): 0.1, S.ym(I + 4): 99.0}
    m, n = market({"a": a}, rates=UP), market({"a": b}, rates={**UP, **late})
    assert m.state("a", I) == n.state("a", I) == "d" and m.rate(I)[0] == I + 2
    assert n.rate(I + 1)[0] == I + 3


def test_missing_months_give_no_signal():
    a = ramp(30, 0.4)
    a[40] = None
    m = market({"a": a})
    assert m.state("a", I) is None and m.state("a", I + 6) is None and m.state("a", I + 1) == "u"
    assert m.state("a", S.mi(FIRST) + 3) is None and m.after("a", S.mi(FIRST) + N) is None


def test_result_starts_when_the_signal_is_out():
    a = [100.0] * N
    i = I - S.mi(FIRST) - 12
    a[i + 3 + 12] = 110.0                              # 자료 달 + 3달(발표) + 12달
    assert round(market({"a": a}).after("a", I - 12), 6) == 10


def test_tally_and_backtest_add_up():
    assert S.tally([2, -2, 0.5, 9]) == [4, 50, 25, 2.4] and S.tally([]) == [0, None, None, None]
    m = market({"a": ramp(20, 0.4), "b": ramp(20, -0.4)}, rates=UP)
    t = S.backtest(m, ["a", "b"], [("앞", S.mi(FIRST), I), ("뒤", I + 1, I + 99)])
    A = t["all"]
    assert t["areas"] == 2 and A["b"][0] == A["u"][0] + A["m"][0] + A["d"][0] == sum(e["b"][0] for _, e in t["eras"])
    assert A["u"][1] == 100 and A["b"][1] < 100


def test_episodes_join_close_months():
    r = {S.ym(I + k): 5.6 for k in (2, 4)}
    m = market({"nz": ramp(5, -0.4)}, rates=r)
    e = S.episodes(m, "nz")
    assert len(e) == 1 and e[0]["a"] == S.ym(I + 3) and e[0]["b"] >= S.ym(I + 5) and e[0]["r"] < 0


def test_now_lists_a_letter_for_every_month_shown():
    m = market({"a": ramp(30, 0.4), "gone": [1000.0] * 20 + [None] * (N - 20)}, {"a": [50] * N})
    out = S.now(m, ["a", "gone"], "200101")
    assert list(out) == ["a"] and out["a"]["s"] == "u" and out["a"]["v"] == 0
    assert len(out["a"]["h"]) == S.mi("200412") + 3 - S.mi("200101") + 1 and out["a"]["h"][-1] == "u"


def test_log_is_written_once_and_scored_a_year_later():
    ix = {"a": ramp(30, 0.4), "b": ramp(30, -0.4)}
    at = lambda k: market(ix, last=S.ym(I + k))        # noqa: E731 — k 달 뒤에 본 자료
    log = S.keep_log([], at(0), S.now(at(0), ["a", "b"], FIRST), "2003-08-01")
    assert log == S.keep_log(log, at(0), S.now(at(0), ["a", "b"], FIRST), "2003-08-08") and log[0]["s"] == {"a": "u", "b": "m"}
    log = S.keep_log(log, at(14), {}, "x")
    assert "r" not in log[0]
    log = S.keep_log(log, at(15), {}, "2004-11-01")
    assert log[0]["r"]["on"] == "2004-11-01" and log[0]["r"]["u"][:3] == [1, 100, 0] and log[0]["r"]["b"][0] == 2
    v = S.log_out(log, 3)
    assert v["n"] == 1 and v["next"] is None and v["done"][0]["at"] == S.ym(I + 3) and v["done"][0]["m"][2] == 100


def test_next_score_month():
    assert S.log_out([{"p": "202609", "on": "x", "s": {}}], 3) == {"n": 1, "first": "202612", "next": "202803", "done": []}


def test_parse_rates():
    t = "REF_AREA,TIME_PERIOD,OBS_VALUE,x\nNZL,2026-11,3.194,\nNZL,2026-10,3.0,\nKOR,2026-11,,\nKOR,2026-10,2.9,\n"
    assert S.parse_rates(t) == {"NZL": {"202610": 3.0, "202611": 3.19}, "KOR": {"202610": 2.9}}


def test_korean_last_month_waits_for_reports():
    ix = [100.0 + i for i in range(84)]
    d = {"asof": "2026-12-20", "price": {"first": "202001", "areas": {"11680": {"ix": ix}}}}
    r = {S.ym(S.mi("201901") + i): 3.0 for i in range(100)}
    assert S.kr_part(d, r)[1]["period"] == "202610"
    m, x = S.kr_part({**d, "asof": "2026-12-21"}, r)
    assert x["period"] == "202611" and m.v("11680", S.mi("202612")) is None and x["areas"]["11680"]["v"] is None


@pytest.fixture
def files(tmp_path, monkeypatch):
    for k in ("HIST", "RATES", "LOG", "SEOUL", "OUT"):
        monkeypatch.setattr(S, k, tmp_path / getattr(S, k).name)
    monkeypatch.setattr(S.sys, "argv", ["housing_signal.py", "--offline"])
    return tmp_path


def test_main_keeps_the_other_country_and_old_values(files, capsys):
    n = 12 * 26
    S.HIST.write_text(json.dumps({"first": "200001", "last": S.ym(S.mi("200001") + n - 1), "ix": {"nz": [100 + i for i in range(n)], "ta:x": [100 + i for i in range(n)], "ta:aucklandcity": [100] * n},
                                  "used": {k: [50] * n for k in ("nz", "ta:x", "ta:aucklandcity")}}))
    S.RATES.write_text(json.dumps({"NZL": {S.ym(S.mi("199901") + i): 4.0 for i in range(n + 24)}}))
    assert S.main() == 0
    d = json.loads(S.OUT.read_text())
    assert set(d["nz"]["areas"]) == {"nz", "ta:x"} and "kr" not in d and d["nz"]["test"]["areas"] == 1 and d["nz"]["log"]["n"] == 1
    before = S.OUT.read_text()
    assert S.main() == 0 and S.OUT.read_text() == before and "새 신호 없음" in capsys.readouterr().out
    S.RATES.write_text("{}")                           # 금리를 잃어버려도 지난 신호는 남는다
    assert S.main() == 0 and json.loads(S.OUT.read_text())["nz"] == d["nz"]


def test_saved_file_matches_the_rules():
    """저장소에 있는 실제 결과: 시험 숫자가 화면 글과 어긋나지 않는지 (다섯 시기 모두 평균보다 나아야 '신호'라고 부를 수 있음)"""
    d = json.loads((S.ROOT / "web" / "public" / "data" / "housing-signal.json").read_text(encoding="utf-8"))
    t = d["nz"]["test"]
    assert len(t["eras"]) == 5
    for name, e in t["eras"]:
        assert e["d"][1] < e["b"][1] and e["d"][2] > e["b"][2], name
        assert e["u"][1] > e["b"][1], name
    assert {len(a["h"]) for a in d["nz"]["areas"].values()} == {S.mi(d["nz"]["period"]) + 3 - S.mi("201501") + 1}


def test_scoring_counts_areas_not_totals():
    """전국·오클랜드 전체는 기록만 하고 채점 건수에는 넣지 않는다 (시군과 겹침)"""
    ix = {k: [100.0 + i for i in range(40)] for k in ("nz", "rg:auckland", "ta:a", "lb:b")}
    m = S.Market("200001", ix, None, {}, 3)
    log = S.keep_log([{"p": "200101", "on": "x", "s": {k: "u" for k in ix}}], m, {}, "today")
    assert log[0]["r"]["b"][0] == 2 and log[0]["r"]["u"][0] == 2 and set(log[0]["s"]) == set(ix)
