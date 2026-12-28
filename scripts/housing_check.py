"""뉴질랜드 '매수 확인판' 자료 (web/src/hcheck.ts): 지역별 집값·거래 건수와 금리를 같은 달 축에 놓는다.

바닥은 지나고 나서야 알 수 있는 값이다: 3달 평균 지수가 3% 넘게 내렸다가 다시 3% 넘게 오른 때의 가장 낮은 달.
거래 바닥은 그 앞 24달~뒤 6달 사이에서 6달 평균 거래가 가장 적었던 달.

출력: web/public/data/housing-check.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from housing_signal import HIST, RATES, SKIP, mi, ym  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RBNZ = ROOT / "data" / "nz-market-rbnz.json"
OUT = ROOT / "web" / "public" / "data" / "housing-check.json"
FROM = "200501"


def avg(a: list, i: int, n: int) -> float | None:
    w = a[max(0, i - n + 1):i + 1]
    return sum(w) / n if len(w) == n and None not in w else None


def lows(price: list, sales: list) -> list[tuple[int, int | None]]:
    """[(집값 바닥 자리, 거래 바닥 자리)]"""
    out, hi, lo, falling = [], None, None, False
    for i in range(len(price)):
        v = avg(price, i, 3)
        if v is None:
            continue
        if not falling:
            if hi is None or v > hi:
                hi = v
            elif v < hi * 0.97:
                falling, lo = True, (v, i)
        elif v < lo[0]:
            lo = (v, i)
        elif v > lo[0] * 1.03:
            t = lo[1]
            win = [(s, j) for j in range(max(0, t - 24), min(len(sales), t + 7)) if (s := avg(sales, j, 6)) is not None]
            out.append((t, min(win)[1] if win else None))
            falling, hi = False, v
    return out


def build(hist: dict, rates: dict[str, float], rbnz: dict) -> dict:
    f, last = mi(hist["first"]), mi(hist["last"])
    start = max(mi(FROM), f)
    months = [ym(i) for i in range(start, last + 1)]
    areas = {}
    for k, price in hist["ix"].items():
        used = hist["used"].get(k)
        if k in SKIP or not used or price[-1] is None:
            continue
        sales = used[start - f:]            # 원래 '최근 석 달' 합계
        cur, prev = used[-1], used[-13]
        yoy = None if cur is None or prev is None or prev < 30 else round((cur / prev - 1) * 100)
        areas[k] = {
            "p": [None if v is None else round(v / price[-1] * 100, 1) for v in price[start - f:]],
            "s": sales, "yoy": yoy,
            "lows": [[ym(f + t), None if s is None else ym(f + s)] for t, s in lows(price, used) if f + t >= start],
        }
    # 금리 줄은 집값보다 최신까지 (집값 지수가 석 달쯤 늦다)
    series = {"r3": rates, **rbnz.get("series", {})}
    end = max([last, *(mi(max(s)) for s in series.values() if s)])
    rm = [ym(i) for i in range(start, end + 1)]
    return {"first": months[0], "period": months[-1], "areas": areas,
            "rm": [rm[0], rm[-1]], "rates": {k: [s.get(m) for m in rm] for k, s in series.items() if s}}


def main() -> int:
    hist = json.loads(HIST.read_text(encoding="utf-8"))
    rates = json.loads(RATES.read_text(encoding="utf-8"))["NZL"]
    rbnz = json.loads(RBNZ.read_text(encoding="utf-8")) if RBNZ.exists() else {}
    d = build(hist, rates, rbnz)
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"housing-check.json: {len(d['areas'])}곳, {d['first']}~{d['period']}, 금리 {list(d['rates'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
