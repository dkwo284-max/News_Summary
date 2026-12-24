"""같은 집끼리만 견주는 아파트값 계산 (국토교통부 실거래가). seoul_housing.py 가 씀 — numpy·scipy 필요(requirements-housing.txt).

달마다 팔린 집이 달라서, 거래 중간값을 앞뒤 석 달로 견주면 '어떤 집이 팔렸는지'가 달라진 것까지 값 변화로 잡힌다.
그래서 집(단지 × 전용면적)마다 고정값을 두고 달의 효과만 뽑는다:

    log(금액) = 집 고정값 + 층 묶음(1층 · 2~3층 · 4층 이상) + 달

- 한 번만 팔린 집은 달의 효과에 거의 보태지 못하고, 두 번 이상 팔린 집이 값을 정한다(반복 매매 지수와 같은 생각).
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

E = date(2000, 1, 1).toordinal()
BOOT = 60              # 90% 범위를 구할 때 다시 뽑는 횟수
TRIM = 4.0             # 잔차가 이 배수 × MAD 밖이면 뺌
WIN_MIN = 15           # 3개월 묶음에 거래가 이보다 적으면 비움
LEAD_N, LEAD_MIN = 5, 3   # 대장 단지 5곳, 3곳 이상일 때만 값
LEAD_AREA = (59, 85)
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
                 [newest[i][1:] for i in range(len(lots))])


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


def smooth(b, c):
    """3개월 묶음 (거래 건수 가중)."""
    o = np.full(len(b), np.nan)
    bb, cc = np.nan_to_num(b), np.where(np.isfinite(b), c, 0)
    for i in range(2, len(b)):
        w = cc[i - 2:i + 1]
        if w.sum() >= WIN_MIN:
            o[i] = (bb[i - 2:i + 1] * w).sum() / w.sum()
    return o


def pc(x) -> float:
    return round(float(np.exp(x) - 1) * 100, 1) + 0.0


def sign(r) -> str | None:
    return None if r is None else "up" if r[0] > 0 else "down" if r[1] < 0 else "flat"


def index(D: Deals, months: list[str], last: date, need: int = 300, boot: int = BOOT) -> dict | None:
    """달별 지수(지금 = 100)와 3개월·1년 변화, 고점. months: 'YYYYMM' 오래된 순, 마지막은 진행 중인 달."""
    mo = np.array([month_start(m) for m in months])
    sel = np.flatnonzero((D.d >= mo[0]) & (D.d <= day(last)))
    if len(sel) < need:
        return None
    y = D.y[sel] - floor_adj(D, sel)
    t = np.searchsorted(mo, D.d[sel], side="right") - 1
    T = len(months)
    b, bs, cnt = fit(D.u[sel], t, y, T, boot)
    sm = smooth(b, cnt)
    c = T - 1
    if not np.isfinite(sm[c]):
        return None
    SB = np.array([smooth(x, cnt) for x in bs]).reshape(-1, T)

    def change(i):
        if i < 0 or not np.isfinite(sm[i]):
            return None, None
        x = SB[:, c] - SB[:, i]
        x = x[np.isfinite(x)]
        return pc(sm[c] - sm[i]), [pc(q) for q in np.percentile(x, [5, 95])] if len(x) >= 20 else None

    out = {"ix": [None if not np.isfinite(x) else round(float(np.exp(x - sm[c])) * 100, 1) for x in sm], "n3": int(cnt[-3:].sum())}
    out["chg3"], out["chg3r"] = change(T - 4)
    out["yoy"], out["yoyr"] = change(T - 13)
    pk = int(np.nanargmax(sm))
    with np.errstate(all="ignore"):
        x = SB[:, c] - np.nanmax(SB, axis=1)   # 고점 자리도 다시 뽑을 때마다 새로 찾는다
    out["peak"] = {"m": months[pk], "v": pc(sm[c] - sm[pk]), "r": [pc(q) for q in np.nanpercentile(x, [5, 95])]}
    return out


def when(ix: list, months: list[str], peak: dict | None = None, rise: list | None = None) -> dict | None:
    """'지금 값은 언제 가격인가': 고점으로 올라가던 길에서 지금 값과 같았던 달.
    st new = 신고점 갱신 중(마지막 달이 고점이고 3개월 오름이 뚜렷), near = 고점과 거의 같음(오차 안이거나 1% 안), below = 그 아래."""
    v = [(i, a) for i, a in enumerate(ix) if a is not None]
    if len(v) < 24 or ix[-1] is None:
        return None
    pk = max(v, key=lambda q: q[1])[0]
    fall = round(10000 / ix[pk] - 100, 1)
    if pk == len(ix) - 1:
        st = "new" if rise is None or rise[0] > 0 else "near"
    else:
        st = "near" if fall > -1 or (peak and peak["r"][1] >= 0) else "below"
    k = pk
    while k >= 0 and (ix[k] is None or ix[k] > 100):
        k -= 1
    m = None
    if 0 <= k < pk:
        j = next(i for i in range(k + 1, pk + 1) if ix[i] is not None)
        m = k if abs(ix[k] - 100) <= abs(ix[j] - 100) else j
    lo = min((q for q in v if q[0] >= pk), key=lambda q: q[1])
    # early: 2020년 첫 자료보다도 낮은 값(언제 가격인지 말할 수 없음)
    out = {"st": st, "m": months[m] if st == "below" and m is not None else None, "early": st == "below" and m is None}
    out["low"], out["up"] = months[lo[0]], round(10000 / lo[1] - 100, 1)
    # 고점 뒤 바닥에서 1% 넘게 오른 상태면 '~까지 올라옴', 아니면 '~으로 되돌아감'
    out["dir"] = None if st != "below" else "up" if out["up"] >= 1 else "down"
    return out


# ── 대장 단지 · 신고가 비중 · 금액대별 표 ─────────────────────

def clean(n: str) -> str:
    return re.sub(r"아파트$", "", re.sub(r"\(.*?\)", "", n)).strip() or n


def leads(D: Deals, last: date) -> dict | None:
    """구마다 최근 3년 거래액이 가장 큰 단지 5곳: 최근 90일 거래(4층 이상) 중간값 ÷ 2020년 이후 최고 실거래가. 값은 5곳의 가운데 값."""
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
        cur, mx = float(np.median(np.exp(D.y[rec]))), float(np.exp(D.y[hi]))
        out.append({"n": clean(D.names[li][1]), "d": D.names[li][0], "a": a0, "cur": round(cur), "k": int(len(rec)), "last": ymd(D.d[rec[-1]]),
                    "max": round(mx), "maxd": ymd(D.d[hi]), "v": round((cur / mx - 1) * 100, 1) + 0.0})
    return {"v": round(float(np.median([x["v"] for x in out])), 1) + 0.0 if len(out) >= LEAD_MIN else None, "list": out} if out else None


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
