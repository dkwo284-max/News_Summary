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
