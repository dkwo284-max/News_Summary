"""'지금 값은 언제 가격인가' — 한국 아파트(kr_index.py)와 뉴질랜드 집값(nz_prices.py)이 같이 쓰는 규칙."""
from __future__ import annotations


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
