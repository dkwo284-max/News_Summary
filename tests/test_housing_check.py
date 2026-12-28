import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import housing_check as hc  # noqa: E402
import rbnz_market as rm  # noqa: E402


def test_lows_finds_price_low_and_earlier_sales_low():
    price = [100.0] * 6 + [96, 93, 90, 88, 86, 86, 86, 88, 90, 93, 95, 96]
    sales = [50] * 4 + [10] * 6 + [40] * 8
    (p, s), = hc.lows(price, sales)
    assert 10 <= p <= 13 and s is not None and s < p


def test_pick_reads_columns_by_name():
    rows = [("", "Swap rates", ""), ("", "2 year", "3 year"), ("Unit", "%", "%"), ("Series Id", "a", "b"),
            (dt.datetime(2026, 1, 31), 3.1, 3.3)]
    got, _ = rm.pick(rows, rm.FILES["b2"])
    assert got == {"swap2": {"202601": 3.1}, "swap3": {"202601": 3.3}}


def test_find_link_prefers_monthly():
    html = '<a href="/x/hb2-daily.xlsx">d</a><a href="/x/hb2-monthly.xlsx">m</a>'
    assert rm.find_link(html, "b2").endswith("/x/hb2-monthly.xlsx")
    assert rm.find_link('<a href="/x/hb2-daily-close.xlsx">d</a><a href="/x/hb2-monthly-close.xlsx">m</a>', "b2").endswith("/x/hb2-monthly-close.xlsx")


def test_scores_use_only_what_was_out():
    price, used = [100.0] * 12 + [101.0], [100] * 12 + [110]
    rates = {hc.ym(i): 4.0 for i in range(0, 9)} | {hc.ym(i): 3.5 for i in range(9, 20)}
    s = hc.scores(price, used, 12, 14, rates, -10.0)
    assert {k: round(v) for k, v in s.items()} == {"rate": 75, "sales": 75, "price": 75, "value": 75}
    assert hc.scores(price, [20] * 13, 12, 14, rates, -10.0) is None      # 거래가 적은 곳
    assert hc.scores(price, used, 12, 40, rates, -10.0) is None           # 금리가 없는 달


def test_pti_gap_waits_six_months():
    pti = {f"{y}-Q{q}": 100.0 for y in range(2000, 2011) for q in range(1, 5)} | {"2011-Q1": 120.0}
    assert hc.pti_gap(pti, hc.mi("201108"))[0] == "2010-Q4"
    q, v = hc.pti_gap(pti, hc.mi("201109"))
    assert q == "2011-Q1" and round(v, 6) == 20
    assert hc.pti_gap({"2011-Q1": 1.0}, hc.mi("202001")) is None


def test_temperature_bins():
    price = [100.0 + i for i in range(300)]
    t = hc.test([(i, 20.0 if i % 2 else 80.0) for i in range(300)], price, 200)
    assert t["n"] == 288 and [b["n"] for b in t["bins"]] == [144, 0, 0, 144] and t["all"]["up"] == 100
    assert [[x["n"] for x in e] for e in t["eras"]] == [[100, 100], [44, 44]]


def test_notes_are_complete():
    import json
    rows = json.loads(hc.NOTES.read_text(encoding="utf-8"))["rows"]
    for r in rows:
        assert r["side"] in ("buy", "sell", "mid") and r["url"].startswith("https://") and dt.date.fromisoformat(r["until"])
        assert all(r[k] for k in ("ko", "en", "v", "ve", "note", "note_en", "src"))
