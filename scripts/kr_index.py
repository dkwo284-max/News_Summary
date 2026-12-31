"""같은 집끼리만 견주는 아파트값 계산 (국토교통부 실거래가). seoul_housing.py 가 씀 — numpy·scipy 필요(requirements-housing.txt).

달마다 팔린 집이 달라서, 거래 중간값을 앞뒤 석 달로 견주면 '어떤 집이 팔렸는지'가 달라진 것까지 값 변화로 잡힌다.
그래서 집(단지 × 전용면적)마다 고정값을 두고 달의 효과만 뽑는다:

    log(금액) = 집 고정값 + 층 묶음(1층 · 2~3층 · 4층 이상) + 달

- 한 번만 팔린 집은 달의 효과에 거의 보태지 못하고, 두 번 이상 팔린 집이 값을 정한다(반복 매매 지수와 같은 생각).
- 화면 숫자는 전부 '지금과 그때'의 비교라서, 그때마다 지금 둘레와 그때 둘레(앞뒤 6개월까지)의 거래만으로 견준다(versus).
  7년 치를 한꺼번에 넣으면 집마다 오른 속도가 달라 1년 변화가 평균 1.3%p 낮게, 가까운 거래만 이어 붙이면 5년 변화가 6%p 높게 나왔다
  (2026-12 점검: 단지를 반으로 나눠 한쪽으로 계산하고, 다른 쪽에서 두 시기에 모두 팔린 집을 직접 견줌. 37곳 × 끝 달 8개).
- 동떨어진 거래(잔차가 4×MAD 밖: 가족 사이 거래·입력 실수 등)는 두 번 걸러 낸다.
- 화면 값은 3개월 묶음(거래 건수 가중). 마지막 달은 신고가 덜 들어온 진행 중인 달.
- 90% 범위는 집 단위로 다시 뽑아(부트스트랩) 구한다. 범위가 0을 걸치면 '뚜렷하지 않음'.
- 명목 가격이고 2020년부터만 본다.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import scipy.sparse as sp

from price_when import when  # noqa: F401  (seoul_housing.py 가 K.when 으로 씀)

E = date(2000, 1, 1).toordinal()
BOOT = 60              # 90% 범위를 구할 때 다시 뽑는 횟수
TRIM = 4.0             # 잔차가 이 배수 × MAD 밖이면 뺌
WIN_MIN = 15           # 3개월 묶음에 거래가 이보다 적으면 비움
NEAR = 6               # 두 시기를 견줄 때 3개월 묶음 둘레로 더 쓰는 달 수
LINK = 10              # 두 시기에 모두 팔린 집이 이보다 적으면 견주지 않음
WIDE = (12.0, 20.0)    # 3개월·1년 변화의 90% 범위 폭(%p)이 이보다 넓으면 값을 비움 (한 단지 안에서도 계약마다 값이 크게 다른 곳: 공공임대·일괄 계약 등)
LEAD_N, LEAD_MIN = 5, 3   # 대장 단지 5곳, 3곳 이상일 때만 값
LEAD_AREA = (59, 85)
DROP_N, DROP_MIN, DROP_AREA, DROP_DAYS, DROP_DEALS = 10, 8, 40, (90, 180), 6   # 많이 내린 단지: 10곳까지, 같은 면적 거래 8건 이상, 전용 40㎡ 이상
ODD = 0.20             # 같은 집의 가까운 거래보다 20% 넘게 동떨어진 한 건은 뺌
BANDS = {   # 금액대(억 원). 마지막은 그 이상
    "서울": (0, 6, 9, 12, 15, 20, 30, None),
    "경기": (0, 3, 4, 5, 6, 8, 10, 15, None),
    "부산": (0, 2, 3, 4, 5, 7, 10, None),
}


@dataclass
class Deals:
    u: np.ndarray      # 집 종류 번호 (단지 × 전용면적)
    d: np.ndarray      # 계약일 (2000-01-01 부터 날수)
    y: np.ndarray      # log(금액)
    f: np.ndarray      # 층 묶음 0 = 1층 이하, 1 = 2~3층, 2 = 4층 이상
    lot: np.ndarray    # 집 종류 → 단지 번호
    area: np.ndarray   # 집 종류 → 전용면적
    names: list        # 단지 번호 → (법정동, 가장 최근 이름)
    fl: np.ndarray | None = None   # 신고된 층 (모르면 -99) — 거래를 하나씩 보여 줄 때만 씀


def day(x: int | date) -> int:
    d = x if isinstance(x, date) else date(x // 10000, x // 100 % 100, x % 100)
    return d.toordinal() - E


def ymd(n: int) -> str:
    return date.fromordinal(int(n) + E).isoformat()


def month_start(ym: str) -> int:
    return date(int(ym[:4]), int(ym[4:6]), 1).toordinal() - E


def load(rows, last: date) -> Deals:
    """rows: (법정동, 지번, 단지명, 전용면적, 계약일 YYYYMMDD, 금액, 층). 같은 지번이면 같은 단지로 보되(이름이 바뀐 단지가 있음),
    최근 2년에 두 이름의 거래 기간이 겹치면 서로 다른 단지로 나눈다."""
    rows = [r for r in rows if r[5] and r[5] > 0]
    c = last - timedelta(days=730)
    cut = c.year * 10000 + c.month * 100 + c.day
    span: dict = defaultdict(dict)
    for r in rows:
        if r[4] >= cut:
            s = span[r[0], r[1]].setdefault(r[2], [r[4], r[4]])
            s[0], s[1] = min(s[0], r[4]), max(s[1], r[4])
    multi = set()
    for k, v in span.items():
        end = 0
        for a, b in sorted(v.values()):
            if end and a <= end:
                multi.add(k)
            end = max(end, b)
    lots: dict = {}
    units: dict = {}
    newest: dict[int, tuple] = {}
    u, d, p, f = [], [], [], []
    for dong, jb, nm, area, dt, price, fl in rows:
        k = (dong, jb, nm) if (dong, jb) in multi else (dong, jb)
        li = lots.setdefault(k, len(lots))
        if li not in newest or dt >= newest[li][0]:
            newest[li] = (dt, dong, nm)
        u.append(units.setdefault((li, area), len(units)))
        d.append(day(dt))
        p.append(price)
        f.append(2 if fl is None or fl > 3 else 0 if fl <= 1 else 1)
    return Deals(np.array(u, np.int64), np.array(d, np.int64), np.log(np.array(p, float)), np.array(f, np.int8),
                 np.array([k[0] for k in units], np.int64), np.array([k[1] for k in units], float),
                 [newest[i][1:] for i in range(len(lots))], np.array([-99 if r[6] is None else r[6] for r in rows], np.int16))


def merge(ds: list[Deals]) -> Deals:
    """여러 구의 거래를 하나로 (금액대별 표용)."""
    nu = np.cumsum([0] + [len(x.lot) for x in ds])
    nl = np.cumsum([0] + [len(x.names) for x in ds])
    return Deals(np.concatenate([x.u + a for x, a in zip(ds, nu)]), np.concatenate([x.d for x in ds]), np.concatenate([x.y for x in ds]),
                 np.concatenate([x.f for x in ds]), np.concatenate([x.lot + a for x, a in zip(ds, nl)]), np.concatenate([x.area for x in ds]),
                 [n for x in ds for n in x.names])


# ── 지수 ──────────────────────────────────────────────────

def floor_adj(D: Deals, sel: np.ndarray) -> np.ndarray:
    """층 묶음 효과: 같은 집·같은 분기 안에서 1층·2~3층이 4층 이상보다 얼마나 싼지 (거래마다 뺄 값)."""
    u, f, y, q = D.u[sel], D.f[sel], D.y[sel], D.d[sel] // 91
    k = np.unique(np.stack([u, q], 1), axis=0, return_inverse=True)[1].ravel()
    n = np.bincount(k)
    X = np.stack([(f == 0) * 1.0, (f == 1) * 1.0], 1)
    a = X - np.stack([np.bincount(k, X[:, j]) / n for j in (0, 1)], 1)[k]
    b = y - (np.bincount(k, y) / n)[k]
    g = np.abs(b) < 0.25
    e = np.linalg.lstsq(a[g], b[g], rcond=None)[0] if g.sum() > 50 else np.zeros(2)
    return np.select([f == 0, f == 1], [e[0], e[1]], 0.0)


def _solve(N, St, Sy, nu, w):
    """집 고정값을 없앤 뒤 달의 효과만 푼다. w = 집마다 가중(다시 뽑힌 횟수)."""
    iv = np.where(nu > 0, w / np.maximum(nu, 1), 0.0)
    WN = N.multiply(iv[:, None]).tocsr()
    L = np.diag(np.asarray(N.T @ w).ravel()) - (N.T @ WN).toarray()
    r = np.asarray(St.T @ w).ravel() - np.asarray(WN.T @ Sy).ravel()
    good = np.diag(L) > 1e-6
    b = np.full(len(good), np.nan)
    k = int(good.sum())
    if k < 2:
        return b
    A = L[np.ix_(good, good)]
    one = np.ones((k, 1))
    b[good] = np.linalg.lstsq(np.block([[A, one], [one.T, np.zeros((1, 1))]]), np.r_[r[good], 0], rcond=None)[0][:k]
    return b


def fit(u, t, y, T: int, boot: int = 0, seed: int = 1):
    """기간 효과 (T개, 자료 없으면 NaN), 다시 뽑은 결과 (boot × T), 기간별 쓴 건수."""
    _, ui = np.unique(u, return_inverse=True)
    U = int(ui.max()) + 1
    w = np.ones(len(y))
    for it in range(3):
        g = w > 0
        N = sp.csr_matrix((np.ones(int(g.sum())), (ui[g], t[g])), shape=(U, T))
        St = sp.csr_matrix((y[g], (ui[g], t[g])), shape=(U, T))
        Sy = np.bincount(ui[g], y[g], U)
        nu = np.asarray(N.sum(1)).ravel()
        b = _solve(N, St, Sy, nu, np.ones(U))
        if it == 2:
            break
        r = y - np.nan_to_num(b)[t]
        e = r - (np.bincount(ui[g], r[g], U) / np.maximum(nu, 1))[ui]
        many = g & (nu[ui] > 1)
        s = 1.4826 * np.median(np.abs(e[many])) + 1e-9 if many.any() else np.inf
        w = (np.abs(e) <= TRIM * s).astype(float)
    cnt = np.bincount(t[w > 0], minlength=T)
    rng = np.random.default_rng(seed)
    bs = [_solve(N, St, Sy, nu, np.bincount(rng.integers(0, U, U), minlength=U).astype(float)) for _ in range(boot)]
    return b, np.array(bs).reshape(-1, T), cnt


def versus(u, t, y, e: int, m: int, boot: int = 0):
    """같은 집끼리 견준 log(e 달 값 ÷ m 달 값)과 다시 뽑은 값들. 값은 그 달까지 3개월 묶음(거래 건수 가중).
    t 는 오름차순. 두 묶음과 그 둘레 NEAR개월의 거래만 쓴다. 거래나 이어 주는 집이 모자라면 (None, 빈 배열)."""
    a, z = np.searchsorted(t, [e - 2 - NEAR, e + 1])
    b0, b1 = np.searchsorted(t, [m - 2 - NEAR, min(m + NEAR, e) + 1])
    if len(np.intersect1d(u[a:z], u[b0:b1])) < LINK:
        return None, np.empty(0)
    s = np.arange(min(a, b0), z) if b1 >= a else np.r_[b0:b1, a:z]
    ms, tt = np.unique(t[s], return_inverse=True)
    b, bs, cnt = fit(u[s], tt, y[s], len(ms), boot)

    def win(x, i):
        w = np.where((ms >= i - 2) & (ms <= i) & np.isfinite(x), cnt, 0)
        return (np.nan_to_num(x) * w).sum() / w.sum() if w.sum() >= WIN_MIN else np.nan
    d = win(b, e) - win(b, m)
    if not np.isfinite(d):
        return None, np.empty(0)
    x = np.array([win(r, e) - win(r, m) for r in bs])
    return float(d), x[np.isfinite(x)]


def pc(x) -> float:
    return round(float(np.exp(x) - 1) * 100, 1) + 0.0


def sign(r) -> str | None:
    return None if r is None else "up" if r[0] > 0 else "down" if r[1] < 0 else "flat"


def index(D: Deals, months: list[str], last: date, need: int = 300, boot: int = BOOT) -> dict | None:
    """달별 지수(지금 = 100)와 3개월·1년 변화, 고점. months: 'YYYYMM' 오래된 순, 마지막은 진행 중인 달.
    거래가 적거나 값이 너무 흔들려 믿기 어려우면 None."""
    mo = np.array([month_start(m) for m in months])
    sel = np.flatnonzero((D.d >= mo[0]) & (D.d <= day(last)))
    if len(sel) < need:
        return None
    sel = sel[np.argsort(D.d[sel], kind="stable")]
    y, u = D.y[sel] - floor_adj(D, sel), D.u[sel]
    t = np.searchsorted(mo, D.d[sel], side="right") - 1
    c = len(months) - 1
    if (t >= c - 2).sum() < WIN_MIN:
        return None
    v = [None] * 2 + [versus(u, t, y, c, m)[0] for m in range(2, c)] + [0.0]     # 첫 두 달은 3개월 묶음이 안 됨

    def change(m):
        if m < 2 or v[m] is None:
            return None, None
        x = versus(u, t, y, c, m, boot)[1]
        return pc(v[m]), [pc(q) for q in np.percentile(x, [5, 95])] if len(x) >= 20 else None

    out = {"ix": [None if x is None else round(float(np.exp(-x)) * 100, 1) for x in v], "n3": int((t >= c - 2).sum())}
    out["chg3"], out["chg3r"] = change(c - 3)
    out["yoy"], out["yoyr"] = change(c - 12)
    if any(r and r[1] - r[0] > w for r, w in zip((out["chg3r"], out["yoyr"]), WIDE)):
        return None
    pk = min((m for m in range(2, c + 1) if v[m] is not None), key=lambda m: v[m])
    pv, pr = change(pk) if pk < c else (0.0, [0.0, 0.0])
    out["peak"] = {"m": months[pk], "v": pv, "r": pr or [pv, pv]}
    return out


# ── 대장 단지 · 신고가 비중 · 금액대별 표 ─────────────────────

def clean(n: str) -> str:
    return re.sub(r"아파트$", "", re.sub(r"\(.*?\)", "", n)).strip() or n


def leads(D: Deals, last: date) -> dict | None:
    """구마다 최근 3년 거래액이 가장 큰 단지 5곳: 최근 90일 거래(4층 이상) 최저가 ÷ 2020년 이후 최고 실거래가. 값은 5곳의 가운데 값.
    deals = 그 거래 하나하나 [계약일, 금액(만원), 층], 싼 것부터."""
    L = day(last)
    lot, a = D.lot[D.u], D.area[D.u].astype(int)
    r3 = D.d >= L - 3 * 365
    amt = np.bincount(lot[r3], np.exp(D.y[r3]), len(D.names))
    out = []
    for li in np.argsort(-amt):
        if len(out) == LEAD_N or amt[li] == 0:
            break
        m = (lot == li) & (a >= LEAD_AREA[0]) & (a <= LEAD_AREA[1])
        if not (m & r3).any():
            continue
        v, n = np.unique(a[m & r3], return_counts=True)
        a0 = int(v[n.argmax()])
        q = np.flatnonzero(m & (a == a0) & (D.d >= month_start("202001")))
        q = q[np.argsort(D.d[q], kind="stable")]
        rec = q[(D.d[q] >= L - 90) & (D.f[q] == 2)]
        if len(rec) < 1 or len(q) < 12:
            continue
        hi = q[np.argmax(D.y[q])]
        cur, mx = float(np.exp(D.y[rec].min())), float(np.exp(D.y[hi]))
        each = sorted(([ymd(D.d[i]), round(float(np.exp(D.y[i]))), int(D.fl[i]) if D.fl is not None and D.fl[i] > -99 else None] for i in rec[::-1]), key=lambda x: x[1])   # 값이 같으면 최근 거래 먼저
        out.append({"n": clean(D.names[li][1]), "d": D.names[li][0], "a": a0, "cur": round(cur), "k": int(len(rec)), "last": each[0][0],
                    "max": round(mx), "maxd": ymd(D.d[hi]), "deals": each, "v": round((cur / mx - 1) * 100, 1) + 0.0})
    return {"v": round(float(np.median([x["v"] for x in out])), 1) + 0.0 if len(out) >= LEAD_MIN else None, "list": out} if out else None


def _odd(D: Deals, i: int, q: np.ndarray, side: int) -> bool:
    """같은 집(단지·면적)에서 날짜가 가까운 다른 거래 5건(앞뒤 2년)의 가운데 값보다 20% 넘게 싸거나(side −1) 비싼(+1) 거래인가."""
    o = q[(q != i) & (np.abs(D.d[q] - D.d[i]) <= 730)]
    if len(o) < 2:
        return False
    o = o[np.argsort(np.abs(D.d[o] - D.d[i]), kind="stable")[:5]]
    return bool(np.exp((D.y[i] - np.median(D.y[o])) * side) > 1 / (1 - ODD))


def drops(D: Deals, last: date) -> list[dict]:
    """최고가보다 가장 많이 내린 단지: 단지마다 (최고가 뒤에 나온 최근 90일 거래, 없으면 180일 거래의 최저가 ÷ 2020년 뒤 최고가)가 가장 낮은 면적 하나.
    전용 40㎡ 이상, 2020년 뒤 같은 면적 거래 DROP_MIN 건 이상. 4층 이상 거래만 최저가로 보고, 같은 집의 가까운 거래와 20% 넘게 동떨어진
    한 건(가족 간 거래·신고 실수일 수 있음)은 최저가에서도 최고가에서도 뺀다. odd = 그렇게 뺀 최근 거래."""
    L = day(last)
    lot, a = D.lot[D.u], D.area[D.u].astype(int)
    s = np.flatnonzero((D.d >= month_start("202001")) & (a >= DROP_AREA))
    s = s[np.lexsort((D.d[s], a[s], lot[s]))]
    cut = np.flatnonzero(np.diff(lot[s]) | np.diff(a[s])) + 1
    best: dict[int, dict] = {}
    for q in np.split(s, cut):
        if len(q) < DROP_MIN:
            continue
        top = next((i for i in q[np.argsort(-D.y[q], kind="stable")] if not _odd(D, i, q, 1)), None)
        if top is None:
            continue
        rec = next((r for w in DROP_DAYS if len(r := q[(D.d[q] >= max(L - w, D.d[top] + 1)) & (D.f[q] == 2)])), [])
        ok = [i for i in rec if not _odd(D, i, q, -1)]
        odd = len(rec) - len(ok)
        if not ok:
            continue
        rec = np.array(ok, int)
        cur, mx = float(np.exp(D.y[rec].min())), float(np.exp(D.y[top]))
        each = sorted(([ymd(D.d[i]), round(float(np.exp(D.y[i]))), int(D.fl[i]) if D.fl is not None and D.fl[i] > -99 else None] for i in rec[::-1]), key=lambda x: x[1])
        li = int(lot[q[0]])
        x = {"n": clean(D.names[li][1]), "d": D.names[li][0], "a": int(a[q[0]]), "cur": round(cur), "k": int(len(rec)), "last": each[0][0],
             "max": round(mx), "maxd": ymd(D.d[top]), "deals": each[:DROP_DEALS], "v": round((cur / mx - 1) * 100, 1) + 0.0}
        if odd:
            x["odd"] = odd
        if x["v"] < 0 and (li not in best or x["v"] < best[li]["v"]):
            best[li] = x
    return sorted(best.values(), key=lambda x: x["v"])[:DROP_N]


def records(D: Deals, last: date) -> dict | None:
    """최근 91일 거래 n건 가운데 신고가(같은 집의 예전 최고가를 넘음) hi건, 예전 최고가보다 10% 넘게 낮은 거래 lo건. 2020년 뒤 예전 거래가 5건 이상인 집만."""
    c3 = day(last) - 91
    s = np.flatnonzero((D.d >= month_start("202001")) & (D.d <= day(last)))
    s = s[np.lexsort((D.d[s], D.u[s]))]
    n = hi = lo = 0
    pu, mx, k = -1, -1e9, 0
    for i in s:
        if D.u[i] != pu:
            pu, mx, k = D.u[i], -1e9, 0
        if D.d[i] >= c3 and k >= 5:
            n += 1
            hi += D.y[i] > mx + 1e-9
            lo += D.y[i] <= mx + np.log(0.9)
        mx = max(mx, D.y[i])
        k += 1
    return {"n": n, "hi": int(hi), "lo": int(lo)} if n else None


def bands(D: Deals, edges, months: list[str], last: date, boot: int = 150) -> dict | None:
    """금액대별 한 달 변화 (%). months 첫 달은 기준(표에 안 나옴). 집마다 기간 안 거래의 중간 금액으로 금액대를 고정한다."""
    mo = np.array([month_start(m) for m in months])
    sel = np.flatnonzero((D.d >= mo[0]) & (D.d <= day(last)))
    if len(sel) < 500:
        return None
    y = D.y[sel] - floor_adj(D, sel)
    t = np.searchsorted(mo, D.d[sel], side="right") - 1
    _, ui = np.unique(D.u[sel], return_inverse=True)
    o = np.lexsort((y, ui))
    cu = np.bincount(ui)
    st = np.r_[0, np.cumsum(cu)[:-1]]
    p = np.exp((y[o][st + (cu - 1) // 2] + y[o][st + cu // 2]) / 2)[ui] / 1e4   # 억 원
    rows = []
    for lo, hi in [(None, None), *zip(edges[:-1], edges[1:])]:
        g = np.ones(len(p), bool) if lo is None else (p >= lo) & (p < (hi if hi is not None else np.inf))
        row = {"lo": lo, "hi": hi, "d": [None] * (len(months) - 1), "un": [0] * (len(months) - 1), "n": [0] * (len(months) - 1)}
        rows.append(row)
        if g.sum() < 100:
            continue
        b, bs, cnt = fit(ui[g], t[g], y[g], len(months), boot)
        ch, cb = np.diff(b), np.diff(bs, axis=1)
        for i in range(len(ch)):
            row["n"][i] = int(cnt[i + 1])
            x = cb[:, i][np.isfinite(cb[:, i])]
            if np.isfinite(ch[i]) and len(x) >= 20 and min(cnt[i], cnt[i + 1]) >= WIN_MIN:
                a, z = (pc(q) for q in np.percentile(x, [5, 95]))
                row["d"][i], row["un"][i] = pc(ch[i]), int(a <= 0 <= z)
    return {"rows": rows, "n": int(len(sel))}
