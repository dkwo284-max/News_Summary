"""서울 25개 구 아파트 매매·전세·월세 흐름 (국토교통부 실거래가 공개 자료, 공공데이터포털).

한국 탭 '부동산' 칩 위 시장판용. 구·월마다 실거래를 받아 '전용 84㎡로 환산한 중간값'을 만들고,
최근 3개월을 직전 3개월·1년 전 같은 3개월과 비교해 오르는지 내리는지 판정한다.

- 매매: 아파트 매매 실거래가 공개 자료 (getRTMSDataSvcAptTrade), 해제·직거래는 뺌
- 전세: 아파트 전월세 실거래가 공개 자료 (getRTMSDataSvcAptRent) 중 월세 0원
- 월세: 같은 자료 중 월세 > 0. 보증금이 클수록 월세가 낮아 금액만 비교하면 반전세 비중에 흔들리므로
  보증금 × 연 5% ÷ 12를 더한 '환산 월세'로 비교 (전환율은 비교용 가정값)
- 전월세는 갱신 계약을 뺌(5% 상한이라 시세보다 늦게 움직임). 전용 50~100㎡만 씀(아주 작거나 큰 집은 ㎡당 값이 달라
  84㎡ 환산이 흔들림). 3개월 묶음은 달별 중간값의 가운데 값 — 한 달에 몰린 일괄 계약(공공임대 등)에 덜 흔들림
- 신고 기한이 계약 후 30일이라 지난달 숫자는 아직 늘어나는 중(잠정)
- 단기 보기(quick, 매일 갱신): 이번 달까지 최근 6~7개월 거래를 한 건씩 받아, 최근 4주(어제까지 28일) 거래를
  같은 단지·같은 면적형(전용면적 정수 부분)의 직전 12주 거래 중간값과 비교한다. 단지마다 로그 비율의 가운데 값을 내고,
  구·서울 전체에서 그 20% 절사 평균과 90% 범위(Tukey–McLaughlin, 윈저화 분산 + t 분포)를 낸다. 범위가 0을 걸치면
  '뚜렷하지 않음'. 전세·월세는 같은 단지에서 같은 금액 계약(5억 → 5억)이 많아 단지별 값의 가운데가 0에 붙기 쉬워서,
  가운데 값 대신 절사 평균으로 오름·내림 쏠림을 잡는다. 단지별로 ±1% 밖에서 오른/내린 단지 수도 함께 낸다.
  어떤 단지가 거래됐는지에 덜 흔들리게 하려는 방식이고, 같은 단지 거래가 없는 단지는 비교에서 빠진다.
  서울 전체 주간 흐름은 최근 12주 각 주를 그 12주보다 앞선 12주(고정 기준)와 같은 방식으로 비교한다.

키: 환경변수 DATA_GO_KR_KEY (GitHub Secret). 키나 요청 주소는 로그에 남기지 않는다.
출력: web/public/data/seoul-housing.json
"""
from __future__ import annotations

import json
import math
import os
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "data" / "seoul-housing.json"

API = {
    "trade": "https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade",
    "rent": "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent",
}
SRC = {
    "trade": "https://www.data.go.kr/data/15126469/openapi.do",
    "rent": "https://www.data.go.kr/data/15126474/openapi.do",
}

# 법정동 코드 앞 5자리
GU = [
    ("11110", "종로구"), ("11140", "중구"), ("11170", "용산구"), ("11200", "성동구"), ("11215", "광진구"),
    ("11230", "동대문구"), ("11260", "중랑구"), ("11290", "성북구"), ("11305", "강북구"), ("11320", "도봉구"),
    ("11350", "노원구"), ("11380", "은평구"), ("11410", "서대문구"), ("11440", "마포구"), ("11470", "양천구"),
    ("11500", "강서구"), ("11530", "구로구"), ("11545", "금천구"), ("11560", "영등포구"), ("11590", "동작구"),
    ("11620", "관악구"), ("11650", "서초구"), ("11680", "강남구"), ("11710", "송파구"), ("11740", "강동구"),
]
KINDS = ("trade", "jeonse", "wolse")
N_MONTHS = 15          # 최근 3개월 + 1년 전 같은 3개월을 비교하려면 15개월
REFETCH = 3            # 신고가 계속 들어오는 최근 달은 매번 다시 받음
MIN_N = 10             # 비교 구간 거래가 이보다 적으면 판정하지 않음
FLAT = 0.5             # ±0.5% 안은 '보합'
STD_AREA = 84          # 전용 84㎡ 환산
AREA = (50, 100)       # 전용 50~100㎡(59·74·84㎡형)만 씀
CONV = 0.05            # 월세 비교용 보증금 환산율(연, 가정값)
RULES = 3              # 집계 규칙 판. 바뀌면 지난 파일의 달별 값은 버리고 15개월을 새로 받음
# 단기 보기 (같은 단지 비교)
QUICK_DAYS = 28        # 최근 4주 (어제까지)
QUICK_BASE = 84        # 비교 기준: 그 앞 12주
QUICK_WEEKS = 12       # 서울 전체 주간 흐름 주 수
QUICK_MIN = 8          # 비교된 단지(단지·면적형)가 이보다 적으면 판정하지 않음
TRIM = 0.2             # 단지별 변화율의 20% 절사 평균
SAME = 1.0             # 단지별 변화가 ±1% 안이면 '비슷'
REPORT_DAYS = 30       # 신고 기한(계약 후 30일) — 이 안의 주는 잠정
# t 분포 95% 분위수(양쪽 90% 범위), 자유도 1~30
T95 = (6.314, 2.920, 2.353, 2.132, 2.015, 1.943, 1.895, 1.860, 1.833, 1.812, 1.796, 1.782, 1.771, 1.761, 1.753,
       1.746, 1.740, 1.734, 1.729, 1.725, 1.721, 1.717, 1.714, 1.711, 1.708, 1.706, 1.703, 1.701, 1.699, 1.697)


class ApiError(Exception):
    pass


# ── 파싱·집계 (순수 함수) ─────────────────────────────────

def _num(s: str | None) -> float | None:
    if s is None:
        return None
    s = s.replace(",", "").strip()
    try:
        return float(s) if s else None
    except ValueError:
        return None


def _pick(item: dict, *names: str) -> str | None:
    for n in names:
        if item.get(n) not in (None, ""):
            return item[n]
    return None


def parse_xml(text: str) -> tuple[list[dict], int]:
    """응답 XML → (거래 목록, 전체 건수). 오류 코드면 ApiError (메시지에 키·주소 없음)."""
    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError as e:
        raise ApiError(f"XML 아님 ({text.strip()[:60]!r})") from e
    code = (root.findtext(".//resultCode") or root.findtext(".//returnReasonCode") or "").strip()
    if code and code not in ("00", "000"):
        msg = (root.findtext(".//resultMsg") or root.findtext(".//returnAuthMsg") or "").strip()
        raise ApiError(f"resultCode {code} {msg}"[:120])
    items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
    total = int(_num(root.findtext(".//totalCount")) or len(items))
    return items, total


def trade_value(it: dict, stats: Counter | None = None) -> float | None:
    """매매 1건 → ㎡당 가격(만원). 해제·직거래·면적 밖은 None (stats에 뺀 까닭을 셈)."""
    st = stats if stats is not None else Counter()
    if (_pick(it, "cdealType", "해제여부") or "").strip().upper() in ("O", "Y"):
        st["cancel"] += 1
        return None
    if "직거래" in (_pick(it, "dealingGbn", "거래유형") or ""):
        st["direct"] += 1
        return None
    amt, area = _num(_pick(it, "dealAmount", "거래금액")), _num(_pick(it, "excluUseAr", "전용면적"))
    if not amt or not area:
        return None
    if not AREA[0] <= area <= AREA[1]:
        st["size"] += 1
        return None
    return amt / area


def rent_values(it: dict, stats: Counter | None = None) -> tuple[str, float] | None:
    """전월세 1건 → ('jeonse', ㎡당 보증금) 또는 ('wolse', ㎡당 환산 월세 = 월세 + 보증금×CONV/12) (만원).
    갱신 계약·면적 밖은 None."""
    st = stats if stats is not None else Counter()
    dep, mon = _num(_pick(it, "deposit", "보증금액")), _num(_pick(it, "monthlyRent", "월세금액")) or 0
    area = _num(_pick(it, "excluUseAr", "전용면적"))
    if not area:
        return None
    if "갱신" in (_pick(it, "contractType", "계약구분") or ""):
        st["renew"] += 1
        return None
    if not AREA[0] <= area <= AREA[1]:
        st["size"] += 1
        return None
    if mon > 0:
        return "wolse", (mon + (dep or 0) * CONV / 12) / area
    return ("jeonse", dep / area) if dep else None


def aggregate(trades: list[dict], rents: list[dict], stats: Counter | None = None) -> dict[str, dict]:
    """한 구·한 달 → {kind: {n, v}} (v = 전용 84㎡ 환산 중간값, 만원)."""
    vals: dict[str, list[float]] = {k: [] for k in KINDS}
    for it in trades:
        v = trade_value(it, stats)
        if v:
            vals["trade"].append(v)
    for it in rents:
        r = rent_values(it, stats)
        if r:
            vals[r[0]].append(r[1])
    out = {}
    for k, xs in vals.items():
        if xs:
            out[k] = {"n": len(xs), "v": round(statistics.median(xs) * STD_AREA, 1 if k == "wolse" else 0)}
    return out


def months_back(today: datetime, n: int) -> list[str]:
    """이번 달(진행 중)은 빼고 지난달까지 n개월, 오래된 순 'YYYYMM'."""
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}{m:02d}")
    return out[::-1]


def window(series: dict[str, dict], months: list[str]) -> tuple[float | None, int]:
    """여러 달 → 달별 중간값의 가운데 값, 거래 수 합.
    거래 수로 가중하면 한 달에 몰린 일괄 계약(공공임대·새 단지 입주 등)이 묶음 전체를 끌고 가서 가운데 값을 씀."""
    pts = [series[m] for m in months if m in series and series[m].get("n")]
    n = sum(p["n"] for p in pts)
    if n < MIN_N:
        return None, n
    return statistics.median([p["v"] for p in pts]), n


def pct(a: float | None, b: float | None) -> float | None:
    return round((a / b - 1) * 100, 1) if a and b else None


def trend(series: dict[str, dict], months: list[str]) -> dict:
    """최근 3개월 vs 직전 3개월, vs 1년 전 같은 3개월."""
    r3, p3, y3 = months[-3:], months[-6:-3], months[-15:-12]
    rv, rn = window(series, r3)
    pv, _ = window(series, p3)
    yv, _ = window(series, y3) if len(months) >= 15 else (None, 0)
    c3 = pct(rv, pv)
    return {"now": round(rv, 1) if rv is not None else None, "n3": rn, "chg3": c3, "yoy": pct(rv, yv),
            "dir": None if c3 is None else "up" if c3 > FLAT else "down" if c3 < -FLAT else "flat"}


def build(monthly: dict[str, dict[str, dict]], months: list[str], updated: str) -> dict:
    """monthly: {구코드: {YYYYMM: {kind: {n, v}}}} → 화면용 JSON."""
    gus, summary = [], {k: {"up": 0, "down": 0, "flat": 0} for k in KINDS}
    for code, ko in GU:
        per = monthly.get(code, {})
        g: dict = {"code": code, "ko": ko}
        for k in KINDS:
            series = {m: per[m][k] for m in months if k in per.get(m, {})}
            t = trend(series, months)
            t["series"] = [[m, series[m]["v"], series[m]["n"]] if m in series else [m, None, 0] for m in months]
            g[k] = t
            if t["dir"]:
                summary[k][t["dir"]] += 1
        gus.append(g)
    return {
        "updated": updated, "rules": RULES, "area": list(AREA), "conv": CONV,
        "months": months, "recent": months[-3:], "prev": months[-6:-3], "provisional": months[-1],
        "unit": {"trade": "만원 (전용 84㎡ 환산)", "jeonse": "만원 (전용 84㎡ 환산 보증금)", "wolse": "만원/월 (전용 84㎡ 환산, 보증금 연 5% 환산 포함)"},
        "flat_band": FLAT, "min_n": MIN_N, "gu": gus, "summary": summary,
        "sources": [{"label": "국토교통부 아파트 매매 실거래가 (공공데이터포털)", "url": SRC["trade"]},
                    {"label": "국토교통부 아파트 전월세 실거래가 (공공데이터포털)", "url": SRC["rent"]}],
    }


def validate(d: dict) -> list[str]:
    errs = []
    have = sum(1 for g in d.get("gu", []) if g["trade"]["now"] is not None)
    if have < 20:
        errs.append(f"매매 숫자가 있는 구가 {have}곳뿐")
    if sum(1 for g in d.get("gu", []) if g["jeonse"]["now"] is not None) < 20:
        errs.append("전세 숫자가 있는 구가 20곳 미만")
    return errs


# ── 단기 보기: 같은 단지·같은 면적형 비교 (순수 함수) ─────────

def deal_date(it: dict) -> date | None:
    """계약일 (dealYear·dealMonth·dealDay)."""
    y, m, d = (_num(_pick(it, *ns)) for ns in (("dealYear", "년"), ("dealMonth", "월"), ("dealDay", "일")))
    if not (y and m and d):
        return None
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def apt_key(it: dict, gu: str) -> str | None:
    """같은 단지·같은 면적형 묶음 열쇠: 구 | 단지(일련번호, 없으면 법정동·지번·단지명) | 전용면적 정수 부분(84.97 → 84)."""
    area = _num(_pick(it, "excluUseAr", "전용면적"))
    if not area:
        return None
    seq = (_pick(it, "aptSeq") or "").strip()
    if seq:
        apt = seq
    else:
        nm = " ".join((_pick(it, "aptNm", "아파트") or "").split())
        if not nm:
            return None
        apt = f"{(_pick(it, 'umdNm', '법정동') or '').strip()}|{(_pick(it, 'jibun', '지번') or '').strip()}|{nm}"
    return f"{gu}|{apt}|{int(area)}"


def deal_records(trades: list[dict], rents: list[dict], gu: str) -> list[tuple[str, str, date, float]]:
    """한 구·한 달 거래 → [(종류, 단지 열쇠, 계약일, ㎡당 값)]. 빼는 거래(해제·직거래·갱신·면적 밖)는 3개월 집계와 같다."""
    out: list[tuple[str, str, date, float]] = []
    for it in trades:
        v = trade_value(it)
        d, k = (deal_date(it), apt_key(it, gu)) if v else (None, None)
        if d and k:
            out.append(("trade", k, d, v))
    for it in rents:
        r = rent_values(it)
        d, k = (deal_date(it), apt_key(it, gu)) if r else (None, None)
        if r and d and k:
            out.append((r[0], k, d, r[1]))
    return out


def quick_span(today: date) -> tuple[date, list[str]]:
    """(기준일 = 어제, 받아야 할 달 'YYYYMM' 목록 — 주간 흐름의 고정 기준 12주 첫날이 든 달부터 이번 달까지)."""
    asof = today - timedelta(days=1)
    first = asof - timedelta(days=7 * QUICK_WEEKS - 1 + QUICK_BASE)
    out, y, m = [], first.year, first.month
    while (y, m) <= (today.year, today.month):
        out.append(f"{y}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return asof, out


def t90(df: int) -> float:
    """양쪽 90% 범위용 t 분위수 (자유도 30 넘으면 코니시–피셔 근사)."""
    if df <= len(T95):
        return T95[max(df, 1) - 1]
    z = 1.6449
    return z + (z ** 3 + z) / (4 * df)


def trim_ci(xs: list[float]) -> tuple[float, float, float]:
    """20% 절사 평균과 90% 범위 (Tukey–McLaughlin: 윈저화 분산, 자유도 = 남은 개수 − 1)."""
    xs = sorted(xs)
    n = len(xs)
    g = int(TRIM * n)
    core = xs[g:n - g]
    tm = sum(core) / len(core)
    win = [xs[g]] * g + core + [xs[n - g - 1]] * g
    wm = sum(win) / n
    sw = math.sqrt(sum((x - wm) ** 2 for x in win) / (n - 1))
    half = t90(len(core) - 1) * sw / ((1 - 2 * TRIM) * math.sqrt(n))
    return tm, tm - half, tm + half


def compare(recs: list[tuple[str, date, float]], lo: date, hi: date, blo: date, bhi: date) -> dict:
    """[lo, hi] 거래를 같은 단지·면적형의 [blo, bhi] 거래 중간값과 비교.
    단지마다 로그 비율의 가운데 값 → 그 20% 절사 평균(m)과 90% 범위(lo~hi, %) · 비교된 단지 수 n · 그 기간 거래 수 c
    · 단지별로 +1% 넘게 오른 곳 up / ±1% 안 same / −1% 넘게 내린 곳 dn
    · sig(1 오름 / -1 내림 / 0 뚜렷하지 않음 / None 판정 없음 — 소수 첫째 자리로 반올림한 범위가 0을 걸치는지로 판정)."""
    base: dict[str, list[float]] = defaultdict(list)
    tgt: dict[str, list[float]] = defaultdict(list)
    for k, d, v in recs:
        if blo <= d <= bhi:
            base[k].append(v)
        elif lo <= d <= hi:
            tgt[k].append(v)
    ratios = [statistics.median([math.log(v / bm) for v in vs]) for k, vs in tgt.items() if base.get(k) and (bm := statistics.median(base[k])) > 0]
    up, dn = math.log1p(SAME / 100), math.log1p(-SAME / 100)
    out: dict = {"n": len(ratios), "c": sum(len(v) for v in tgt.values()), "keys": len(tgt), "m": None, "lo": None, "hi": None, "sig": None,
                 "up": sum(r > up for r in ratios), "same": sum(dn <= r <= up for r in ratios), "dn": sum(r < dn for r in ratios)}
    if len(ratios) >= QUICK_MIN:
        pc = lambda x: round((math.exp(x) - 1) * 100, 1) + 0.0  # noqa: E731  (−0.0 → 0.0)
        m, a, b = (pc(x) for x in trim_ci(ratios))
        out.update(m=m, lo=a, hi=b, sig=1 if a > 0 else -1 if b < 0 else 0)
    return out


def quick_view(recs: dict[str, list[tuple[str, str, date, float]]], asof: date) -> dict:
    """recs: {구코드: [(종류, 단지 열쇠, 계약일, 값)]} → 화면용 'quick' (구별 최근 4주 · 서울 전체 최근 4주 · 서울 전체 주간 흐름)."""
    rlo, rhi = asof - timedelta(days=QUICK_DAYS - 1), asof
    blo, bhi = rlo - timedelta(days=QUICK_BASE), rlo - timedelta(days=1)
    weeks = [(asof - timedelta(days=7 * k + 6), asof - timedelta(days=7 * k)) for k in range(QUICK_WEEKS)][::-1]   # 오래된 주 → 최근 주
    wblo, wbhi = weeks[0][0] - timedelta(days=QUICK_BASE), weeks[0][0] - timedelta(days=1)
    per: dict[str, dict[str, list]] = {c: {k: [] for k in KINDS} for c, _ in GU}
    seoul: dict[str, list] = {k: [] for k in KINDS}
    for c, rows in recs.items():
        for kind, key, d, v in rows:
            if c in per and kind in seoul:
                per[c][kind].append((key, d, v))
                seoul[kind].append((key, d, v))
    gu, summary = {}, {k: {"up": 0, "down": 0, "unclear": 0, "na": 0} for k in KINDS}
    for c, _ in GU:
        gu[c] = {k: compare(per[c][k], rlo, rhi, blo, bhi) for k in KINDS}
        for k in KINDS:
            s = gu[c][k]["sig"]
            summary[k]["na" if s is None else "up" if s == 1 else "down" if s == -1 else "unclear"] += 1
    iso = date.isoformat
    return {
        "asof": iso(asof), "recent": [iso(rlo), iso(rhi)], "base": [iso(blo), iso(bhi)], "min_n": QUICK_MIN, "ci": 90,
        "gu": gu, "summary": summary,
        "seoul": {k: compare(seoul[k], rlo, rhi, blo, bhi) for k in KINDS},
        "weeks": [{"s": iso(s), "e": iso(e), "prov": (asof - e).days < REPORT_DAYS} for s, e in weeks],
        "wbase": [iso(wblo), iso(wbhi)],
        "line": {k: [compare(seoul[k], s, e, wblo, wbhi) for s, e in weeks] for k in KINDS},
    }


def validate_quick(q: dict) -> list[str]:
    errs = []
    if (q.get("seoul", {}).get("trade", {}).get("n") or 0) < 30:
        errs.append("단기 보기: 서울 전체 매매 비교 단지가 30곳 미만")
    if sum(1 for g in q.get("gu", {}).values() if g["trade"]["sig"] is not None) < 15:
        errs.append("단기 보기: 매매 판정이 된 구가 15곳 미만")
    return errs


# ── 수집 ────────────────────────────────────────────────────

def fetch_all(client, key: str, api: str, lawd: str, ym: str) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        last: Exception | None = None
        for attempt in range(3):
            try:
                r = client.get(API[api], params={"serviceKey": key, "LAWD_CD": lawd, "DEAL_YMD": ym, "pageNo": page, "numOfRows": 1000})
                if r.status_code != 200:
                    raise ApiError(f"HTTP {r.status_code}")
                got, total = parse_xml(r.text)
                break
            except ApiError as e:
                if "resultCode" in str(e) or "HTTP 401" in str(e) or "HTTP 403" in str(e):
                    raise  # 키·권한·한도 오류는 재시도해도 같음
                last = e
            except Exception as e:  # noqa: BLE001  (네트워크 오류: 메시지에 주소가 섞이므로 종류만 남김)
                last = ApiError(type(e).__name__)
            time.sleep(2 * (attempt + 1))
        else:
            raise ApiError(f"{api} {lawd} {ym}: {last}")
        items += got
        if len(items) >= total or not got:
            return items
        page += 1


def collect(key: str, months: list[str], prev: dict, qmonths: list[str] = ()) -> tuple[dict, list[str], Counter, dict]:
    """15개월 달별 집계 + 단기 보기용 거래별 기록(qmonths: 이번 달까지 최근 6~7개월 — 매번 다시 받음)."""
    import httpx
    old = prev.get("monthly", {}) if prev.get("rules") == RULES else {}   # 규칙이 바뀌었으면 전부 새로 받음
    keep = set(months[:-REFETCH]) - set(qmonths)
    monthly: dict[str, dict[str, dict]] = {c: {m: v for m, v in old.get(c, {}).items() if m in keep} for c, _ in GU}
    mset, qset = set(months), set(qmonths)
    jobs = [(c, m) for c, _ in GU for m in sorted(mset | qset) if m not in monthly[c]]
    warn: list[str] = []
    stats: Counter = Counter()
    recs: dict[str, list] = {c: [] for c, _ in GU}

    def one(job):
        c, m = job
        st: Counter = Counter()
        try:
            t, r = fetch_all(client, key, "trade", c, m), fetch_all(client, key, "rent", c, m)
            return c, m, (aggregate(t, r, st) if m in mset else None), (deal_records(t, r, c) if m in qset else []), None, st
        except ApiError as e:
            return c, m, None, [], str(e), st

    with httpx.Client(timeout=40, headers={"User-Agent": "daily-brief-seoul-housing"}) as client:
        with ThreadPoolExecutor(max_workers=6) as ex:
            for c, m, agg, rec, err, st in ex.map(one, jobs):
                stats.update(st)
                if err:
                    warn.append(err)
                    continue
                if agg is not None:
                    monthly[c][m] = agg
                recs[c] += rec
    return monthly, warn, stats, recs


def normalize_key(raw: str) -> str:
    """공공데이터포털 인증키는 'Encoding'(%2B 등)과 'Decoding' 두 형식이다. 어느 쪽을 넣어도
    되도록 한 번 풀어 둔다(요청 때 httpx가 다시 인코딩하므로 인코딩된 키를 그대로 쓰면 이중 인코딩)."""
    key = (raw or "").strip()
    return unquote(key) if "%" in key else key


def main() -> int:
    key = normalize_key(os.environ.get("DATA_GO_KR_KEY", ""))
    if not key:
        print("DATA_GO_KR_KEY 없음 — 건너뜀", file=sys.stderr)
        return 0
    kst = datetime.now(timezone(timedelta(hours=9)))
    months = months_back(kst, N_MONTHS)
    asof, qmonths = quick_span(kst.date())
    try:
        prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    except ValueError:
        prev = {}
    # 먼저 한 번만 불러 보고(키 승인·활용신청 확인), 안 되면 바로 멈춤
    import httpx
    for attempt in range(3):   # 접속 지연(ConnectTimeout 등)은 잠깐 뒤 풀리는 일이 많아 1분 쉬고 다시
        try:
            with httpx.Client(timeout=40, headers={"User-Agent": "daily-brief-seoul-housing"}) as c:
                for api in API:
                    fetch_all(c, key, api, "11110", months[-1])
            break
        except ApiError as e:
            if "resultCode" in str(e) or "HTTP 40" in str(e) or attempt == 2:
                print(f"invalid: 첫 호출 실패 — {e} (공공데이터포털 활용신청 승인·키를 확인)", file=sys.stderr)
                return 1
            print(f"warn: 첫 호출 실패 — {e}, 60초 뒤 다시", file=sys.stderr)
            time.sleep(60)
    monthly, warn, st, recs = collect(key, months, prev, qmonths)
    for w in warn[:10]:
        print("warn:", w, file=sys.stderr)
    data = build(monthly, months, kst.isoformat(timespec="minutes"))
    data["monthly"] = monthly
    data["warnings"] = sorted({w.split(":")[-1].strip() for w in warn})[:5]
    errs = validate(data)
    if errs:
        print("invalid:", "; ".join(errs), file=sys.stderr)
        return 1
    # 단기 보기는 덧붙임: 모자라면 빼고(화면에서 버튼이 숨음) 나머지는 그대로 저장
    q = quick_view(recs, asof)
    qerr = validate_quick(q)
    if qerr:
        print("warn:", "; ".join(qerr), "— 단기 보기는 이번에 뺌", file=sys.stderr)
    else:
        data["quick"] = q
        qs = q["seoul"]
        print("quick: " + " · ".join(f"{k} {qs[k]['m']}% ({qs[k]['lo']}~{qs[k]['hi']}, 단지 {qs[k]['n']})" for k in KINDS)
              + f" · 거래 {sum(len(v) for v in recs.values())}건 · {q['recent'][0]}~{q['recent'][1]}", file=sys.stderr)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    s = data["summary"]
    print(f"seoul-housing.json: {OUT.stat().st_size // 1024}KB, 매매 상승 {s['trade']['up']} 하락 {s['trade']['down']}, "
          f"전세 상승 {s['jeonse']['up']} 하락 {s['jeonse']['down']}, 실패 {len(warn)}건 · 새로 받은 달에서 뺀 거래: "
          f"해제 {st['cancel']} · 직거래 {st['direct']} · 갱신 {st['renew']} · 면적 밖 {st['size']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
