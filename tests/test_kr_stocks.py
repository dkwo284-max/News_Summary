"""scripts/kr_stocks.py 계산 점검 (네트워크 없음)."""
import importlib.util
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kr_stocks", ROOT / "scripts" / "kr_stocks.py")
ks = importlib.util.module_from_spec(spec)
sys.modules["kr_stocks"] = ks
spec.loader.exec_module(ks)


def _rows(n_days: int, start_price: float, end_price: float):
    d0 = date(2025, 12, 1)
    out = []
    for i in range(n_days + 1):
        p = start_price + (end_price - start_price) * i / n_days
        out.append(((d0 + timedelta(days=i)).isoformat(), p, p))
    return out


def test_returns_and_yield():
    rows = _rows(400, 100.0, 150.0)
    last = rows[-1][0]
    divs = [((date.fromisoformat(last) - timedelta(days=100)).isoformat(), 3.0),
            ((date.fromisoformat(last) - timedelta(days=500)).isoformat(), 2.0)]
    m = ks.metrics({"rows": rows, "divs": divs, "splits": [], "name": "x"})
    assert m["d"] == last
    assert m["dy"] == 2.0  # 3 / 150
    assert m["dn"] == 1
    assert m["dchg"] == 50.0  # 3 vs 2
    assert m["r1y"] == 43.7  # 365일 전(104.375) 대비 150
    assert m["r6m"] is not None and m["r1m"] is not None


def test_short_history():
    assert ks.metrics({"rows": _rows(10, 1, 2), "divs": [], "splits": [], "name": ""}) is None


def test_parse_skips_empty_and_reads_divs():
    js = {"chart": {"result": [{
        "meta": {"longName": "Test Co"},
        "timestamp": [1735689600, 1735776000, 1735862400],
        "indicators": {"quote": [{"close": [100.0, None, 110.0]}], "adjclose": [{"adjclose": [99.0, None, 110.0]}]},
        "events": {"dividends": {"1735776000": {"amount": 500.0, "date": 1735776000}}},
    }]}}
    p = ks.parse(js)
    assert len(p["rows"]) == 2 and p["name"] == "Test Co"
    assert p["divs"][0][1] == 500.0


def test_universe_codes_unique():
    import pytest
    yaml = pytest.importorskip("yaml")
    cfg = yaml.safe_load((ROOT / "scripts" / "kr_stocks.yaml").read_text(encoding="utf-8"))
    codes = [x["t"] for x in cfg["stocks"] + cfg["etfs"]]
    assert len(codes) == len(set(codes))
    assert all(len(c) == 6 for c in codes)
    assert all(x.get("m", "KS") in ("KS", "KQ") for x in cfg["stocks"])
