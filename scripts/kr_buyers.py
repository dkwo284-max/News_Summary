"""'사는 사람들' 카드용 계산 (한국): 살 여력을 셀 거래 금액 분포와 거래로 본 심리. seoul_housing.py 가 씀 — 추가 패키지 없음.

- 금액 분포: 최근 91일 매매를 싼 순서로 세워 40토막 낸 경계값 41개. '내 조건으로 살 수 있는 가장 비싼 값'이 이 줄의 어디쯤인지
  화면(web/src/buyers.ts)에서 찾아 비율을 낸다. 내 돈·소득은 화면 밖으로 나가지 않으므로 여기서는 계산하지 않는다.
- 거래로 본 심리: 같은 집(단지 × 전용면적)이 90일 안에 다시 팔린 쌍에서, 1% 넘게 비싸게 팔린 비율 − 1% 넘게 싸게 팔린 비율(%p).
  석 달 묶음이라 마지막 묶음에는 신고가 덜 들어온 이번 달이 섞이고, 설문보다 한 달쯤 늦게 움직인다.
  2026-12 점검: 한 달씩 보면 설문 심리(국토연구원·한국은행)와 상관이 약 0.5, 석 달 묶음은 그보다 낮다. 앞날을 먼저 알려 주지는 않았다.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

SPAN = 91        # 금액 분포에 넣는 날수
CUTS = 40        # 금액 분포를 나누는 토막 수
FAMILY = 59      # '전용 59㎡ 이상' 분포의 기준
FEW = 20         # 거래가 이보다 적은 곳은 분포를 내지 않음
GAP = 90         # 앞 거래와 이 날수 안에 다시 팔린 집만 견줌
BAND = 1.0       # ±1% 안은 '비슷한 값'
MOOD_N = 30      # 석 달 비교 쌍이 이보다 적으면 비움
MONTHS = 13      # 심리 흐름에 싣는 달 수


def ymd(d: date) -> int:
    return d.year * 10000 + d.month * 100 + d.day


def nth(x: int) -> int:
    return date(x // 10000, x // 100 % 100, x % 100).toordinal()


def cuts(prices: list[int]) -> dict | None:
    """금액 분포: {n: 거래 수, q: 싼 순서로 0%, 2.5%, … 100% 자리의 금액(만원)}."""
    xs = sorted(prices)
    if len(xs) < FEW:
        return None
    return {"n": len(xs), "q": [int(xs[round(i * (len(xs) - 1) / CUTS)]) for i in range(CUTS + 1)]}


def pairs(rows: list[tuple]) -> dict[str, list[int]]:
    """거래 → {계약 달: [비싸게, 비슷하게, 싸게 팔린 쌍의 수]}. rows: (법정동, 지번, 단지명, 전용면적, 계약일, 금액, 층).
    같은 날 같은 집이 여러 건이면 평균 하나로 본다 — 앞뒤를 알 수 없고, 비싼 쪽을 '직전 거래'로 남기면 다음 거래가 싸게 보인다."""
    day: dict[tuple, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    for dong, jb, nm, area, d, price, _ in rows:
        day[(dong, jb, nm, area)][d].append(price)
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for ds in day.values():
        xs = [(d, sum(v) / len(v)) for d, v in sorted(ds.items())]
        for (d0, p0), (d1, p1) in zip(xs, xs[1:]):
            if nth(d1) - nth(d0) <= GAP:
                g = (p1 / p0 - 1) * 100
                out[str(d1 // 100)][0 if g > BAND else 2 if g < -BAND else 1] += 1
    return dict(out)


def back(ym: str, n: int) -> str:
    i = int(ym[:4]) * 12 + int(ym[4:]) - 1 - n
    return f"{i // 12}{i % 12 + 1:02d}"


def mood(count: dict[str, list[int]], months: list[str]) -> dict:
    """달별 쌍 → 석 달 묶음의 (비싸게 − 싸게) %p 흐름. n·up·dn 은 마지막 묶음."""
    win = [[sum(count.get(back(m, k), [0, 0, 0])[j] for k in range(3)) for j in range(3)] for m in months]
    v = [round((w[0] - w[2]) * 100 / sum(w)) if sum(w) >= MOOD_N else None for w in win]
    return {"n": sum(win[-1]), "up": win[-1][0], "dn": win[-1][2], "v": v}


def build(trades: dict[str, list[tuple]], groups: dict[str, list[str]], asof: date) -> dict:
    """trades: {구코드: 매매 줄}, groups: {묶음 이름: [구코드]} (서울 전체 등)."""
    lo, hi = ymd(asof - timedelta(days=SPAN - 1)), ymd(asof)
    end = f"{asof.year}{asof.month:02d}"
    months = [back(end, k) for k in range(MONTHS)][::-1]
    first = nth(int(back(months[0], 2)) * 100 + 1) - GAP            # 심리에 필요한 가장 오랜 날
    price: dict[str, dict[str, list[int]]] = {"all": {}, "fam": {}}
    cnt: dict[str, dict[str, list[int]]] = {}
    for c, rows in trades.items():
        rec = [r for r in rows if lo <= r[4] <= hi]
        price["all"][c] = [r[5] for r in rec]
        price["fam"][c] = [r[5] for r in rec if r[3] >= FAMILY]
        cnt[c] = pairs([r for r in rows if nth(r[4]) >= first and r[4] <= hi])
    for g, codes in groups.items():
        codes = [c for c in codes if c in trades]
        for k in price:
            price[k][g] = [x for c in codes for x in price[k][c]]
        ms = {m for c in codes for m in cnt[c]}
        cnt[g] = {m: [sum(cnt[c].get(m, [0, 0, 0])[j] for c in codes) for j in range(3)] for m in ms}
    return {"from": (asof - timedelta(days=SPAN - 1)).isoformat(), "to": asof.isoformat(), "family": FAMILY,
            "price": {k: {c: q for c, xs in v.items() if (q := cuts(xs))} for k, v in price.items()},
            "mood": {"months": months, "gap": GAP, "band": BAND, "areas": {c: mood(x, months) for c, x in cnt.items()}}}
