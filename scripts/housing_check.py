"""뉴질랜드 '매수 확인판' 자료 (web/src/hcheck.ts): 지역별 집값·거래 건수와 금리를 같은 달 축에 놓는다.

바닥은 지나고 나서야 알 수 있는 값이다: 3달 평균 지수가 3% 넘게 내렸다가 다시 3% 넘게 오른 때의 가장 낮은 달.
거래 바닥은 그 앞 24달~뒤 6달 사이에서 6달 평균 거래가 가장 적었던 달.

매수 온도(0~100) = 네 점수의 평균. 눈금은 시험하기 전에 정한 어림값이고, 결과에 맞춰 고치지 않는다.
  금리: 3개월 금리의 6달 변화 (−1%p 이면 100, +1%p 이면 0)
  거래: 최근 석 달 거래의 1년 변화 (+20% 이면 100, −20% 이면 0)
  흐름: 집값 지수의 3달 변화 (+2% 이면 100, −2% 이면 0)
  가격 수준: 소득 대비 집값과 앞선 10년 평균의 차이 (−20% 이면 100, +20% 이면 0. 전국 값 하나를 모든 지역에 씀)
어느 달의 온도는 그때 이미 나와 있었을 자료만 쓴다: 집값·거래는 두 달 전, 소득 대비 집값은 여섯 달 전까지.
'깎을 여지' 숫자(data/nz-market-notes.json)는 온도에 넣지 않는다(과거 자료가 없어 시험할 수 없음).

출력: web/public/data/housing-check.json
"""
from __future__ import annotations

import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from housing_signal import HIST, RATES, SKIP, mi, ym  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RBNZ = ROOT / "data" / "nz-market-rbnz.json"
DATA = ROOT / "web" / "public" / "data"
OUT = DATA / "housing-check.json"
NOTES = ROOT / "data" / "nz-market-notes.json"
LAG, VLAG = 2, 6             # 집값·거래 / 소득 대비 집값이 늦게 나오는 달 수
CUTS = (0, 35, 50, 65, 101)  # 차가움 · 서늘함 · 따뜻함 · 뜨거움
ERA = "201901"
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


def clamp(x: float) -> float:
    return max(0.0, min(100.0, x))


def pti_gap(pti: dict[str, float], t: int) -> tuple[str, float] | None:
    """t 달에 이미 나와 있던 가장 최근 분기의 (분기, 앞선 10년 평균과의 차이 %)"""
    qs = [(int(q[:4]) * 12 + int(q[-1]) * 3 - 1, q, v) for q, v in sorted(pti.items())]
    past = [x for x in qs if x[0] <= t - VLAG]
    if len(past) < 41:
        return None
    return past[-1][1], (past[-1][2] / st.mean(v for _, _, v in past[-41:-1]) - 1) * 100


def scores(price: list, used: list, i: int, t: int, rates: dict[str, float], gap: float | None) -> dict[str, float] | None:
    """집값·거래 자료의 i 번째 달까지 나와 있던 t 달의 네 점수. 하나라도 없으면 None"""
    if i < 12 or t < 0 or gap is None or None in (price[i], price[i - 3], used[i], used[i - 12]) or used[i - 12] < 30:
        return None
    now = next((rates[ym(m)] for m in range(t, t - 3, -1) if ym(m) in rates), None)
    ago = rates.get(ym(t - 6))
    if now is None or ago is None:
        return None
    return {"rate": clamp(50 - (now - ago) * 50), "sales": clamp(50 + (used[i] / used[i - 12] - 1) * 250),
            "price": clamp(50 + (price[i] / price[i - 3] - 1) * 2500), "value": clamp(50 - gap * 2.5)}


def test(pts: list[tuple[int, float]], price: list, era: int) -> dict | None:
    """[(자리, 온도)] → 온도 구간별 1년 뒤 집값 (중간값, 오른 비율)"""
    rows = [(t, v, (price[t + 12] / price[t] - 1) * 100) for t, v in pts if t + 12 < len(price) and price[t] and price[t + 12]]
    if len(rows) < 250:
        return None

    def say(g: list[float]) -> dict:
        return {"n": len(g), "med": round(st.median(g), 1), "up": round(100 * sum(x > 0 for x in g) / len(g))} if g else {"n": 0}
    return {"n": len(rows), "from": rows[0][0], "all": say([g for *_, g in rows]),
            "bins": [say([g for _, v, g in rows if lo <= v < hi]) for lo, hi in zip(CUTS, CUTS[1:])],
            "eras": [[say([g for t, v, g in rows if (t >= era) == late and (v >= 50) == hot]) for hot in (False, True)]
                     for late in (False, True)]}


def breadth(ix: dict[str, list]) -> dict:
    """시·군 가운데 석 달 전보다 오른 곳의 비율과, 전국이 1년째 내린 상태에서 그 비율이 60%를 넘어선 뒤의 결과"""
    nz, tas = ix["nz"], [v for k, v in ix.items() if k.startswith("ta:")]
    share = []
    for i in range(len(nz)):
        g = [v[i] > v[i - 3] for v in tas if i >= 3 and v[i] and v[i - 3]]
        share.append(100 * sum(g) / len(g) if len(g) >= 20 else None)
    hits = [i for i in range(13, len(nz)) if share[i] is not None and share[i - 1] is not None and share[i] >= 60 > share[i - 1] and nz[i] < nz[i - 12]]
    done = [i for i in hits if i + 12 < len(nz)]
    return {"now": None if share[-1] is None else round(share[-1]), "n": len(done), "up": sum(nz[i + 12] > nz[i] for i in done)}


def build(hist: dict, rates: dict[str, float], rbnz: dict) -> dict:
    f, last = mi(hist["first"]), mi(hist["last"])
    start = max(mi(FROM), f)
    months = [ym(i) for i in range(start, last + 1)]
    tmax = last + LAG
    gaps = {t: pti_gap(hist.get("pti") or {}, t) for t in range(f, tmax + 1)}
    areas = {}
    for k, price in hist["ix"].items():
        used = hist["used"].get(k)
        if k in SKIP or not used or price[-1] is None:
            continue
        sales = used[start - f:]            # 원래 '최근 석 달' 합계
        cur, prev = used[-1], used[-13]
        yoy = None if cur is None or prev is None or prev < 30 else round((cur / prev - 1) * 100)
        pts, now = [], None
        for i in range(len(price)):
            t = f + i + LAG
            now = scores(price, used, i, t, rates, gaps[t] and gaps[t][1])
            if now:
                pts.append((i + LAG, st.mean(now.values())))
        by = dict(pts)
        areas[k] = {
            "t": [None if (v := by.get(i - f)) is None else round(v) for i in range(start, tmax + 1)],
            "now": now and {a: round(b) for a, b in now.items()}, "c3": None if price[-4] is None else round((price[-1] / price[-4] - 1) * 100, 1),
            "c12": None if price[-13] is None else round((price[-1] / price[-13] - 1) * 100, 1), "test": test(pts, price, mi(ERA) - f),
            "p": [None if v is None else round(v / price[-1] * 100, 1) for v in price[start - f:]],
            "s": sales, "yoy": yoy,
            "lows": [[ym(f + t), None if s is None else ym(f + s)] for t, s in lows(price, used) if f + t >= start],
        }
    # 금리 줄은 집값보다 최신까지 (집값 지수가 석 달쯤 늦다)
    series = {"r3": rates, **rbnz.get("series", {})}
    end = max([tmax, *(mi(max(s)) for s in series.values() if s)])
    rm = [ym(i) for i in range(start, end + 1)]
    for a in areas.values():
        if a["test"]:
            a["test"]["from"] = ym(f + a["test"]["from"])
    g = gaps[tmax]
    return {"tm": ym(tmax), "gap": g and {"q": g[0], "v": round(g[1], 1)}, "breadth": breadth(hist["ix"]) if "nz" in hist["ix"] else None,
            "first": months[0], "period": months[-1], "areas": areas,
            "rm": [rm[0], rm[-1]], "rates": {k: [s.get(m) for m in rm] for k, s in series.items() if s}}


def read(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def demand() -> dict:
    """순이민(12달 합)과 새 모기지"""
    m, l = read(DATA / "migration.json"), read(DATA / "nz-lending.json")
    n = (m.get("trend") or {}).get("net") or {}
    return {"mig": {"m": m["latest"].replace("-", ""), "now": n["now"], "ago": n["prev12"]} if n and m.get("latest") else None,
            "lend": {"m": l["m"], "yoy": l["totalYoy"], "inv": l["invYoy"]} if l.get("m") else None}


def main() -> int:
    hist = json.loads(HIST.read_text(encoding="utf-8"))
    rates = json.loads(RATES.read_text(encoding="utf-8"))["NZL"]
    rbnz = json.loads(RBNZ.read_text(encoding="utf-8")) if RBNZ.exists() else {}
    d = build(hist, rates, rbnz)
    d["demand"], d["notes"] = demand(), {k: v for k, v in read(NOTES).items() if k != "_"}
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"housing-check.json: {len(d['areas'])}곳, {d['first']}~{d['period']}, 금리 {list(d['rates'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
