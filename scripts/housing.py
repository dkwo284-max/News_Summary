"""부동산 시장판: 뉴질랜드·오클랜드 집값·렌트와 호주와의 동조, 전망·신호등·해설 (3단계는 housing_outlook.py).

자료 (모두 공개, 사람이 브라우저로 보는 공개 페이지·통계 파일만 씀):
- BIS 주거용 부동산 가격 (WS_SPP, 분기): 뉴질랜드·호주 명목·실질 지수와 1년 변화 → 동조(상관·시차)·고점 대비
- OECD 주택가격 (분기): 소득 대비·렌트 대비 집값 (장기 평균 = 100)
- BIS 정책금리 (WS_CBPOL): OCR·호주 기준금리. 추이는 월말 값, 이번 달은 일별 자료의 가장 최근 값 (달 중간에 바뀐 금리가 바로 보이게)
- Tenancy Services 렌트 보증금 (월간, 지역별): 새 임대차 주간 렌트 중간값
- QV House Price Index 공개 페이지·월간 보고서: 전국 평균 집값·3개월 변화, 오클랜드 분기 변화 (보고서 문장에서 숫자만)
- ABS Total Value of Dwellings (분기): 호주 주요 도시 기존 주택 거래 중간값
- 재무부 경제·재정 전망 표, interest.co.nz 은행 금리표, 집값 전망 뉴스 제목 (housing_outlook.py)
- AI 는 한 번만(해설·전망 제목 한국어), 숫자 검증을 통과한 것만 쓰고 실패하면 규칙 해설로 (공용 예산 budget.py)

    python scripts/housing.py              # 받아서 web/public/data/housing.json 저장
    python scripts/housing.py --raw DIR    # 미리 받아 둔 파일로 (개발·테스트용, AI 없음)
    python scripts/housing.py --no-ai      # AI 해설 없이

동조 계산: 두 나라 명목 집값 1년 변화율(분기)의 상관계수. 시차는 '호주 k분기 전 ↔ 뉴질랜드 지금' 상관이 가장 큰 k.
상관은 함께 움직였다는 뜻일 뿐 원인을 말하지 않는다 (화면에도 표시).
"""
from __future__ import annotations

import csv
import html
import io
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parent))
import housing_outlook as ho  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "public" / "data" / "housing.json"
UA = "Mozilla/5.0 (compatible; DailyBriefBot/1.0; +https://github.com/dkwo284-max/News_Summary)"

URL = {
    "bis_spp": "https://stats.bis.org/api/v1/data/WS_SPP/Q.NZ+AU.N+R.628+771/all?startPeriod=2000&format=csv",
    "bis_cbpol": "https://stats.bis.org/api/v1/data/WS_CBPOL/M.NZ+AU/all?startPeriod=2012&format=csv",
    "bis_cbpol_d": "https://stats.bis.org/api/v1/data/WS_CBPOL/D.NZ+AU/all?startPeriod={start}&format=csv",   # 최근 3개월, 일별
    "oecd": "https://sdmx.oecd.org/public/rest/data/OECD.ECO.MPD,DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES,1.0/"
            "NZL+AUS.Q.HPI_YDH_AVG+HPI_RPI_AVG.?startPeriod=2000-Q1&format=csvfilewithlabels",
    "oecd_all": "https://sdmx.oecd.org/public/rest/data/OECD.ECO.MPD,DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES,1.0/"
                "all?startPeriod=2000-Q1&format=csvfilewithlabels&dimensionAtObservation=AllDimensions",
    "bond_page": "https://www.tenancy.govt.nz/about-tenancy-services/data-and-statistics/rental-bond-data/",
    "qv": "https://www.qv.co.nz/price-index/",
    "abs": "https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/total-value-dwellings/latest-release",
}
SRC_PAGES = {
    "bis_spp": "https://data.bis.org/topics/RPP",
    "bis_cbpol": "https://data.bis.org/topics/CBPOL",
    "oecd": "https://www.oecd.org/en/data/indicators/housing-prices.html",
}
AU_CITIES = ["Sydney", "Melbourne", "Brisbane", "Perth", "Adelaide", "Canberra", "Hobart", "Darwin"]
KO = {"Sydney": "시드니", "Melbourne": "멜버른", "Brisbane": "브리즈번", "Perth": "퍼스", "Adelaide": "애들레이드",
      "Canberra": "캔버라", "Hobart": "호바트", "Darwin": "다윈"}
REGION_KO = {"Auckland Region": "오클랜드", "Wellington Region": "웰링턴", "Canterbury Region": "캔터베리", "Waikato Region": "와이카토",
             "Bay of Plenty Region": "베이 오브 플렌티", "Otago Region": "오타고", "Northland Region": "노스랜드",
             "Manawatu-Wanganui Region": "마나와투-왕가누이", "Hawke's Bay Region": "호크스베이", "Nelson Region": "넬슨",
             "Taranaki Region": "타라나키", "Southland Region": "사우스랜드", "Tasman Region": "태즈먼", "Marlborough Region": "말버러",
             "Gisborne Region": "기즈번", "West Coast Region": "웨스트코스트"}


def _f(x) -> float | None:
    try:
        v = float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _r(x: float | None, n: int = 1) -> float | None:
    return None if x is None else round(x, n)


# ── 파서 ────────────────────────────────────────────────────

def parse_bis_spp(text: str) -> dict[str, dict[str, list[tuple[str, float]]]]:
    """→ {'NZ': {'N628': [(q, v)], 'N771': …, 'R628': …, 'R771': …}, 'AU': …} (분기 'YYYY-Qn' 오름차순)."""
    out: dict[str, dict[str, list[tuple[str, float]]]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        v = _f(r.get("OBS_VALUE"))
        if v is None:
            continue
        out.setdefault(r["REF_AREA"], {}).setdefault(r["VALUE"] + r["UNIT_MEASURE"], []).append((r["TIME_PERIOD"], v))
    for c in out.values():
        for k in c:
            c[k].sort()
    return out


def parse_cbpol(text: str) -> dict[str, list[tuple[str, float]]]:
    out: dict[str, list[tuple[str, float]]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        v = _f(r.get("OBS_VALUE"))
        if v is not None:
            out.setdefault(r["REF_AREA"], []).append((r["TIME_PERIOD"], v))
    for k in out:
        out[k].sort()
    return out


def parse_oecd(text: str) -> dict[str, dict[str, list[tuple[str, float]]]]:
    """→ {'NZL': {'HPI_YDH_AVG': [(q, v)], 'HPI_RPI_AVG': …}, 'AUS': …} (분기만, 두 나라만)."""
    out: dict[str, dict[str, list[tuple[str, float]]]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r.get("REF_AREA") not in ("NZL", "AUS") or r.get("FREQ") != "Q" or r.get("MEASURE") not in ("HPI_YDH_AVG", "HPI_RPI_AVG"):
            continue
        v = _f(r.get("OBS_VALUE"))
        if v is not None:
            out.setdefault(r["REF_AREA"], {}).setdefault(r["MEASURE"], []).append((r["TIME_PERIOD"], v))
    for c in out.values():
        for k in c:
            c[k].sort()
    return out

# 지역 타일 지도용 코드 (웹 화면의 배치표와 같은 키)
REGION_CODE = {"Northland Region": "NTL", "Auckland Region": "AKL", "Waikato Region": "WKO", "Bay of Plenty Region": "BOP",
               "Gisborne Region": "GIS", "Hawke's Bay Region": "HKB", "Taranaki Region": "TKI", "Manawatu-Wanganui Region": "MWT",
               "Wellington Region": "WGN", "Tasman Region": "TAS", "Nelson Region": "NSN", "Marlborough Region": "MBH",
               "West Coast Region": "WTC", "Canterbury Region": "CAN", "Otago Region": "OTA", "Southland Region": "STL"}
BOND_MONTHS = 24     # 지도·작은 그래프에 싣는 달 수
BOND_MIN_N = 30      # 3개월 새 계약이 이보다 적으면 변화율을 내지 않음


def ym_back(m: str, k: int) -> str:
    """'2026-10' 에서 k 달 전."""
    t = int(m[:4]) * 12 + int(m[5:7]) - 1 - k
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def bond_trend(by: dict[str, tuple[str, float, float | None]], last: str, kind: str) -> dict:
    """최근 3개월 vs 직전 3개월 / 1년 전 같은 3개월. rent 는 새 계약 수로 가중한 중간값 평균, lodged 는 3개월 합."""
    def win(end: str) -> tuple[float | None, int]:
        pts = [by.get(ym_back(end, i)) for i in (2, 1, 0)]
        if any(p is None for p in pts):
            return None, 0
        n = int(sum(p[2] or 0 for p in pts))
        if kind == "lodged":
            return (float(n) if n else None), n
        return (sum(p[1] * (p[2] or 0) for p in pts) / n if n else None), n

    cur, n3 = win(last)
    prv, _ = win(ym_back(last, 3))
    ago, _ = win(ym_back(last, 12))

    def pct(b: float | None) -> float | None:
        return _r((cur / b - 1) * 100) if cur and b and n3 >= BOND_MIN_N else None

    p = by.get(last)
    now = (p[2] if kind == "lodged" else p[1]) if p else None
    months = [ym_back(last, i) for i in range(BOND_MONTHS - 1, -1, -1)]
    series = [[m, (by[m][2] if kind == "lodged" else by[m][1]) if m in by else None, int(by[m][2] or 0) if m in by else 0] for m in months]
    return {"now": now, "n3": n3, "chg3": pct(prv), "yoy": pct(ago), "series": series}


def parse_bond_regions(text: str) -> dict:
    """Tenancy Services 지역별 월간 CSV → 지역마다 최근 값·1년 변화·최근 24개월, 오클랜드는 60개월."""
    rows: dict[str, list[tuple[str, float, float | None]]] = {}
    for r in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        loc = (r.get("Location") or "").strip()
        med = _f(r.get("Median Rent"))
        if loc in ("", "NA", "ALL") or med is None:
            continue
        rows.setdefault(loc, []).append(((r.get("Time Frame") or "")[:7], med, _f(r.get("Lodged Bonds"))))
    regions = []
    month = ""
    for loc, pts in rows.items():
        pts.sort()
        m, med, _ = pts[-1]
        month = max(month, m)
        by = {p[0]: p for p in pts}
        y, mo = int(m[:4]), int(m[5:7])
        prev = by.get(f"{y - 1:04d}-{mo:02d}")
        lodged3 = sum(p[2] or 0 for p in pts[-3:])
        lodged3_prev = sum((by.get(f"{int(p[0][:4]) - 1:04d}-{p[0][5:7]}") or (0, 0, 0))[2] or 0 for p in pts[-3:])
        regions.append({
            "name": loc, "ko": REGION_KO.get(loc, loc.replace(" Region", "")), "month": m, "median": med,
            "yoy": _r((med / prev[1] - 1) * 100) if prev and prev[1] else None,
            "lodged_yoy": _r((lodged3 / lodged3_prev - 1) * 100) if lodged3_prev else None,
            "hist": [p[1] for p in pts[-24:]],
            **({"hist60": [[p[0], p[1]] for p in pts[-60:]]} if loc == "Auckland Region" else {}),
            **({"code": REGION_CODE[loc]} if loc in REGION_CODE else {}),
        })
    regions.sort(key=lambda x: -x["median"])
    # 지역 타일 지도: 모든 지역을 같은 최근 달 기준으로
    for r in regions:
        by = {p[0]: p for p in rows[r["name"]]}
        r["trend"] = {k: bond_trend(by, month, k) for k in ("rent", "lodged")} if month else {}
    out = {"month": month, "regions": regions}
    if month:
        out |= {"months": [ym_back(month, i) for i in range(BOND_MONTHS - 1, -1, -1)],
                "recent": [ym_back(month, i) for i in (2, 1, 0)], "prev": [ym_back(month, i) for i in (5, 4, 3)], "min_n": BOND_MIN_N}
    return out


def _text(html_src: str) -> str:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", html_src, flags=re.S)
    t = re.sub(r"</(p|h\d|li|div|tr)>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\n\s*\n+", "\n", re.sub(r"[ \t]+", " ", t))


def parse_qv_page(src: str) -> dict:
    """QV 공개 페이지: 기준 달·전국 평균 집값·3개월 변화·한 줄 요약·월간 보고서 주소."""
    out: dict = {}
    m = re.search(r"<h2[^>]*>\s*([A-Z][a-z]+ 20\d\d)\s*</h2>", src)
    if m:
        out["month"] = m.group(1)
    m = re.search(r"Average price</h3>\s*<span[^>]*>([^<]+)</span>", src)
    if m:
        out["avg"] = _f(re.sub(r"[^\d.]", "", html.unescape(m.group(1))))
    m = re.search(r"Change in 3 months</h3>\s*<span[^>]*>([^<]+)<", src)
    if m:
        out["chg3m"] = _f(re.sub(r"[^\d.\-]", "", html.unescape(m.group(1)).replace("−", "-")))
    m = re.search(r"20\d\d</h2>\s*(?:<div[^>]*>\s*)?<p[^>]*>(.*?)</p>", src, re.S)
    if m:
        out["summary"] = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))).strip()[:300]
    m = re.search(r'href="(https://www\.qv\.co\.nz/news/qv-house-price-index[^"]+)"', src)
    if m:
        out["report_url"] = m.group(1)
    return out


VERB_DOWN = r"(?:reduced|decreased|fell|dropped|declined|eased|slipped)"
VERB_UP = r"(?:increased|rose|grew|lifted|climbed)"

# QV 가격지수 페이지에 들어 있는 지역별 설명(JSON)에서 주요 도시만 — (QV 이름, 한국어)
QV_CITIES = [
    ("Wellington City", "웰링턴"), ("Christchurch City", "크라이스트처치"), ("Hamilton City", "해밀턴"),
    ("Tauranga City", "타우랑가"), ("Dunedin City", "더니든"), ("Queenstown-Lakes District", "퀸스타운"),
    ("Lower Hutt City", "로어헛"), ("Palmerston North City", "파머스턴노스"), ("Napier City", "네이피어"),
    ("Nelson City", "넬슨"), ("Whangarei District", "황가레이"), ("Invercargill City", "인버카길"),
]
_norm = lambda x: re.sub(r"[^a-z]", "", x.lower())  # noqa: E731


def parse_qv_cities(src: str) -> list[dict]:
    """QV 페이지의 지역 설명 문장에서 주요 도시 평균 가치·3개월 변화(·1년 변화)를 뽑는다.
    설명은 'X has decreased by -2.40% over the past three month period with the average value now sitting at $…' 꼴."""
    t = src.encode().decode("unicode_escape", "ignore")
    found: dict[str, dict] = {}
    for m in re.finditer(r'"[A-Z][A-Z .\'-]+": \{"name": "([^"]+)", "description": "(.*?)", "overwrite"', t, re.S):
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2)))
        v = re.search(r"average value now sitting at \$\s?([\d,]+)", desc)
        if not v:
            continue
        row: dict = {"name": m.group(1), "avg": int(v.group(1).replace(",", "")), "chg3m": None, "yoy": None}
        c = re.search(rf"({VERB_DOWN}|{VERB_UP}|changed|moved) by (-|−)?\s?([\d.]+)% over the (?:past|last) (?:three|3)[- ]month", desc)
        if c:
            neg = bool(c.group(2)) or bool(re.fullmatch(VERB_DOWN, c.group(1)))
            row["chg3m"] = round(-float(c.group(3)) if neg else float(c.group(3)), 1)
        y = re.search(rf"(-|−)?([\d.]+)% ({VERB_DOWN}|{VERB_UP}|decrease|increase|change)[^.]{{0,60}}(?:same time last year|past year|12 months|annual)", desc)
        if y:
            neg = bool(y.group(1)) or y.group(3) == "decrease" or bool(re.fullmatch(VERB_DOWN, y.group(3)))
            row["yoy"] = round(-float(y.group(2)) if neg else float(y.group(2)), 1)
        found[_norm(m.group(1))] = row
    out = []
    for name, ko in QV_CITIES:
        r = found.get(_norm(name))
        if r:
            out.append({**r, "ko": ko})
    return out



def parse_qv_auckland(src: str) -> dict | None:
    """QV 월간 보고서의 오클랜드 단락에서 평균 집값·분기 변화·올해 들어 변화만 뽑는다 (못 찾으면 None)."""
    t = _text(src)
    m = re.search(r"\n\s*Auckland\s*\n(.*?)(?:\n\s*(?:Bay of Plenty|Waikato|Northland|Wellington|Hawke|Canterbury)[^\n]{0,20}\n)", t, re.S)
    if not m:
        return None
    sec = m.group(1)
    out: dict = {}
    m2 = re.search(rf"average (?:home )?value (?:has )?({VERB_DOWN}|{VERB_UP}) (?:slightly )?by ([\d.]+)% to \$([\d,]+)(?: in the ([A-Za-z]+ quarter))?", sec)
    if m2:
        sign = -1 if re.fullmatch(VERB_DOWN, m2.group(1)) else 1
        out["chg_q"] = sign * float(m2.group(2))
        out["avg"] = _f(m2.group(3))
        if m2.group(4):
            out["period"] = m2.group(4)
    m3 = re.search(r"([\d.]+)% (lower|higher) than at the start of the (?:year|calendar year)", sec)
    if m3:
        out["ytd"] = float(m3.group(1)) * (-1 if m3.group(2) == "lower" else 1)
    m4 = re.search(r"down across Auckland by around ([\d.]+)% over the past 12 months", sec)
    if m4:
        out["y12"] = -float(m4.group(1))
    m5 = re.search(r"around ([\d.]+)% below the [^.]{0,30}peak", sec)
    if m5:
        out["from_peak"] = -float(m5.group(1))
    return out if "avg" in out else None


def parse_abs_xlsx(data: bytes) -> dict:
    """ABS 643202 Data1: 도시별 기존 주택(House)·아파트 등(Attached) 거래 중간값 ($'000, 분기)."""
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb["Data1"]
    rows = list(ws.iter_rows(values_only=True))
    head = rows[0]
    data_rows = [r for r in rows[1:] if isinstance(r[0], datetime)]
    cities = []
    for city in AU_CITIES:
        col = {kind: next((i for i, c in enumerate(head) if c and kind in str(c) and f"; {city} ;" in re.sub(r"\s+", " ", str(c))), None)
               for kind in ("Established House", "Attached Dwelling")}
        series = {k: [(r[0], _f(r[i])) for r in data_rows if i is not None and _f(r[i]) is not None] for k, i in col.items()}
        hs = series["Established House"]
        if len(hs) < 5:
            continue
        last, prev, year = hs[-1][1], hs[-2][1], hs[-5][1]
        at = series["Attached Dwelling"]
        cities.append({
            "name": city, "ko": KO[city], "house": round(last * 1000), "house_qoq": _r((last / prev - 1) * 100), "house_yoy": _r((last / year - 1) * 100),
            "unit": round(at[-1][1] * 1000) if at else None, "unit_yoy": _r((at[-1][1] / at[-5][1] - 1) * 100) if len(at) >= 5 else None,
            "hist": [round(v) for _, v in hs[-20:]],
        })
    q = data_rows[-1][0] if data_rows else None
    return {"quarter": f"{q.year}-Q{(q.month - 1) // 3 + 1}" if q else None, "cities": cities}


def parse_abs_page(src: str) -> dict:
    t = re.sub(r"\s+", " ", _text(src))
    out: dict = {}
    m = re.search(r"Reference period ([A-Z][a-z]+ Quarter 20\d\d)", t)
    if m:
        out["period"] = m.group(1)
    m = re.search(r"mean price of residential dwellings (rose|fell) by \$([\d,]+) to \$([\d,]+)", t)
    if m:
        out["mean_price"] = _f(m.group(3))
        out["mean_change"] = _f(m.group(2)) * (1 if m.group(1) == "rose" else -1)
    links = re.findall(r'href="([^"]+643202\.xlsx)"', src)
    out["xlsx"] = urljoin("https://www.abs.gov.au", links[0]) if links else None
    return out


# ── 계산 ────────────────────────────────────────────────────

def pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 6 or n != len(b):
        return None
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    if not sa or not sb:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def aligned(nz: list[tuple[str, float]], au: list[tuple[str, float]]) -> list[tuple[str, float, float]]:
    d = dict(au)
    return [(q, v, d[q]) for q, v in nz if q in d]


def lead_lag(pairs: list[tuple[str, float, float]], window: int = 40, max_lag: int = 4) -> tuple[int, float | None]:
    """최근 window 분기에서 corr(뉴질랜드[t], 호주[t-k]) 가 가장 큰 k (k>0: 호주가 k분기 먼저)."""
    best = (0, None)
    nz = [p[1] for p in pairs]
    au = [p[2] for p in pairs]
    for k in range(-max_lag, max_lag + 1):
        if k >= 0:
            a, b = nz[k:], au[: len(au) - k]
        else:
            a, b = nz[: len(nz) + k], au[-k:]
        a, b = a[-window:], b[-window:]
        c = pearson(a, b)
        if c is not None and (best[1] is None or c > best[1] + 1e-9):
            best = (k, c)
    return best[0], (None if best[1] is None else round(best[1], 2))


def sync_label(c: float | None) -> str:
    if c is None:
        return "계산 불가"
    if c >= 0.7:
        return "강하게 함께 움직임"
    if c >= 0.4:
        return "대체로 함께 움직임"
    if c >= 0:
        return "약하게 함께 움직임"
    return "반대로 움직임"


def cycle(series: list[tuple[str, float]]) -> dict:
    """지수의 최고점·지금 고점 대비(%)."""
    if not series:
        return {}
    pq, pv = max(series, key=lambda x: x[1])
    q, v = series[-1]
    return {"quarter": q, "peak_quarter": pq, "from_peak": _r((v / pv - 1) * 100)}


def build_sync(spp: dict) -> dict:
    nz, au = spp.get("NZ", {}), spp.get("AU", {})
    pairs = aligned(nz.get("N771", []), au.get("N771", []))
    pairs_r = aligned(nz.get("R771", []), au.get("R771", []))
    out: dict = {"basis": "명목 집값 1년 변화율(분기, BIS)"}
    for name, n in (("corr_5y", 20), ("corr_10y", 40), ("corr_all", len(pairs))):
        sub = pairs[-n:]
        c = pearson([p[1] for p in sub], [p[2] for p in sub])
        out[name] = None if c is None else round(c, 2)
    cr = pearson([p[1] for p in pairs_r[-40:]], [p[2] for p in pairs_r[-40:]])
    out["corr_10y_real"] = None if cr is None else round(cr, 2)
    out["lag_q"], out["lag_corr"] = lead_lag(pairs)
    out["label"] = sync_label(out["corr_5y"])
    out["series"] = [{"q": q, "nz": round(a, 1), "au": round(b, 1)} for q, a, b in pairs if q >= "2005"]
    roll = []
    for i in range(20, len(pairs) + 1):
        sub = pairs[i - 20: i]
        c = pearson([p[1] for p in sub], [p[2] for p in sub])
        if c is not None and sub[-1][0] >= "2008":
            roll.append({"q": sub[-1][0], "c": round(c, 2)})
    out["rolling_5y"] = roll
    if pairs:
        q, a, b = pairs[-1]
        out["latest"] = {"q": q, "nz": round(a, 1), "au": round(b, 1), "gap": round(a - b, 1)}
    return out


def extend_cbpol(monthly: dict[str, list[tuple[str, float]]], daily: dict[str, list[tuple[str, float]]]) -> tuple[dict, dict]:
    """월말 금리에 아직 월말 값이 없는 달을 일별 자료의 가장 최근 값으로 잇는다. → (이은 자료, {나라: {as_of, changed_on}}).
    as_of 는 일별 자료의 마지막 날, changed_on 은 그 일별 자료 안에서 지금 값으로 바뀐 첫날."""
    out, meta = {c: list(v) for c, v in monthly.items()}, {}
    for c, pts in daily.items():
        if not pts:
            continue
        last = out.get(c, [])[-1][0] if out.get(c) else ""
        by: dict[str, float] = {}
        for d, v in pts:
            by[d[:7]] = v
        out.setdefault(c, []).extend((m, v) for m, v in sorted(by.items()) if m > last)
        if pts[-1][0][:7] < last:   # 일별 자료가 월말 값보다 오래되면 날짜는 붙이지 않음
            continue
        cur = pts[-1][1]
        flip = next((i for i in range(len(pts) - 1, 0, -1) if pts[i - 1][1] != cur), None)
        meta[c] = {"as_of": pts[-1][0], **({"changed_on": pts[flip][0]} if flip is not None else {})}
    return out, meta


def prev_cbpol(rates: dict, daily: dict[str, list[tuple[str, float]]]) -> dict[str, list[tuple[str, float]]]:
    """월말 금리를 못 받았을 때 쓰는 지난 파일의 월별 추이.
    마지막 달이 아직 월말이 아니던 값(as_of 의 달)이고 더 최근 일별 값이 있으면, 그 달은 비워서 새 값이 들어가게 한다."""
    out = {}
    for c in ("NZ", "AU"):
        k = c.lower()
        pts = [(r["m"], r[k]) for r in rates.get("series") or [] if r.get("m") and r.get(k) is not None]
        seen, new = (rates.get(k) or {}).get("as_of") or "", (daily.get(c) or [("", 0)])[-1][0]
        if pts and pts[-1][0] == seen[:7] and new > seen:
            pts.pop()
        if pts:
            out[c] = pts
    return out


def rate_dates(summary: dict, meta: dict, *older: dict) -> dict:
    """금리 요약에 as_of·changed_on 을 붙인다. 일별 자료 안에 바뀐 날이 없으면 브리핑·지난 파일의 날짜를 쓴다 (값과 바뀐 달이 모두 같을 때만)."""
    out = {**summary, **meta}
    for o in older:
        if o.get("value") != out.get("value"):
            continue
        day = o.get("changed_on") or ""
        if day and day[:7] == out.get("changed"):
            out.setdefault("changed_on", day)
        if (o.get("as_of") or "")[:7] == out.get("month"):
            out.setdefault("as_of", o["as_of"])
    return out


def rate_summary(pts: list[tuple[str, float]]) -> dict | None:
    if not pts:
        return None
    m, v = pts[-1]
    by = dict(pts)
    y = f"{int(m[:4]) - 1:04d}-{m[5:7]}"
    prev_change = next(((pm, pv) for pm, pv in reversed(pts) if pv != v), None)
    out = {"value": v, "month": m, "year_ago": by.get(y)}
    if prev_change:
        idx = pts.index(prev_change)
        out["changed"] = pts[idx + 1][0]
        out["previous"] = prev_change[1]
    return out


def valuation(oecd: dict, c: str) -> dict:
    d = oecd.get(c, {})
    out = {}
    for k, name in (("HPI_YDH_AVG", "income"), ("HPI_RPI_AVG", "rent")):
        s = d.get(k) or []
        if s:
            out[name] = {"q": s[-1][0], "v": round(s[-1][1], 1), "hist": [[q, round(v, 1)] for q, v in s if q >= "2005"]}
    return out


MORT_KEYS = ("fl", "m6", "y1", "y2", "y3", "y5")   # 기록에 남기는 기간: 변동·6개월·1·2·3·5년
MORT_HIST_MAX = 120                                # 한 달 두 번 수집 → 약 5년


def mortgage_hist(prev_hist: list | None, mo: dict | None, day: str) -> list:
    """큰 5개 은행 모기지 금리 중간값 기록 [날짜, 변동, 6개월, 1년, 2년, 3년, 5년].
    mo 가 없으면(접속 실패) 지난 기록만 그대로. 같은 날짜는 새 값으로 바꾼다."""
    rows = [r for r in (prev_hist or []) if isinstance(r, list) and len(r) == 1 + len(MORT_KEYS) and r[0] != day]
    if mo and mo.get("median") and day:
        rows.append([day, *[mo["median"].get(k) for k in MORT_KEYS]])
    rows.sort(key=lambda r: r[0])
    return rows[-MORT_HIST_MAX:]


def build(raw: dict, prev: dict | None = None) -> dict:
    """raw: 이름 → 원문(문자열·바이트). 일부가 없어도 나머지로 만든다(warnings 에 기록).
    prev: 지난 housing.json — 사이트가 막혀 못 받은 항목은 지난 값을 그대로 둔다(stale 표시)."""
    prev = prev or {}
    warn: list[str] = []
    out: dict = {"updated": datetime.now(timezone.utc).isoformat(timespec="minutes")}

    def keep(region: str, key: str) -> bool:
        """이번에 못 받은 칸을 지난 값으로 채운다 (stale 표시). 채웠으면 True"""
        old = (prev.get(region) or {}).get(key)
        if (out.get(region) or {}).get(key) or not old:
            return False
        out.setdefault(region, {})[key] = {**old, "stale": True}
        return True

    spp = parse_bis_spp(raw["bis_spp"]) if raw.get("bis_spp") else {}
    for c in ("NZ", "AU"):
        s = spp.get(c, {})
        if s.get("N628"):
            n771, r771 = s.get("N771") or [], s.get("R771") or []
            out.setdefault(c.lower(), {})["index"] = {
                **cycle(s["N628"]), "yoy": _r(n771[-1][1]) if n771 else None, "yoy_real": _r(r771[-1][1]) if r771 else None,
                "real_from_peak": cycle(s.get("R628") or []).get("from_peak"),
                "hist": [[q, round(v, 1)] for q, v in s["N628"] if q >= "2005"],
            }
    out["sync"] = build_sync(spp) if spp else {}
    kept = [keep("nz", "index"), keep("au", "index")]
    if not out["sync"].get("series") and (prev.get("sync") or {}).get("series"):
        out["sync"] = {**prev["sync"], "stale": True}
        kept.append(True)
    if any(kept):
        warn.append("BIS 집값 지수 접속 실패 — 지난 값 유지")
    elif not spp:
        warn.append("BIS 집값 지수 없음")

    if raw.get("oecd"):
        oe = parse_oecd(raw["oecd"])
        for c, k in (("NZL", "nz"), ("AUS", "au")):
            v = valuation(oe, c)
            if v:
                out.setdefault(k, {})["valuation"] = v
    if any([keep("nz", "valuation"), keep("au", "valuation")]):
        warn.append("OECD 소득·렌트 대비 집값 접속 실패 — 지난 값 유지")
    elif raw.get("oecd") and not (out.get("nz", {}).get("valuation") or out.get("au", {}).get("valuation")):
        warn.append("OECD 소득·렌트 대비 집값 없음")

    daily = parse_cbpol(raw["bis_cbpol_d"]) if raw.get("bis_cbpol_d") else {}
    brief, old_rates = raw.get("brief_rates") or {}, prev.get("rates") or {}
    # 일별 자료를 못 받았으면 매일 브리핑에 실린 뉴질랜드 값이라도 쓴다 (더 최근일 때만)
    for c, r in brief.items():
        if c in ("NZ", "AU") and r.get("as_of") and r.get("value") is not None and r["as_of"] > (daily.get(c) or [("", 0)])[-1][0]:
            pts = [(r["changed_on"], r["value"])] if r.get("changed_on") and r["changed_on"] < r["as_of"] else []
            daily[c] = [p for p in daily.get(c, []) if not pts or p[0] < pts[0][0]] + pts + [(r["as_of"], r["value"])]
    monthly = parse_cbpol(raw["bis_cbpol"]) if raw.get("bis_cbpol") else {}
    if not monthly.get("NZ"):
        monthly = prev_cbpol(old_rates, daily)
        if monthly:
            warn.append("월말 정책금리 접속 실패 — 지난 추이에 최근 값만 이음")
    if monthly.get("NZ"):
        cb, dmeta = extend_cbpol(monthly, daily)
        if not daily:
            warn.append("일별 정책금리 없음 — 월말 값만")
        one = {c: rate_dates(rate_summary(cb.get(c, [])) or {}, dmeta.get(c, {}), brief.get(c) or {}, old_rates.get(c.lower()) or {}) or None for c in ("NZ", "AU")}
        out["rates"] = {"nz": one["NZ"], "au": one["AU"],
                        "series": [{"m": m, "nz": v, "au": dict(cb.get("AU", [])).get(m)} for m, v in cb.get("NZ", []) if m >= "2015"]}
    else:
        warn.append("정책금리 없음")

    if raw.get("bond"):
        out["rent"] = parse_bond_regions(raw["bond"] if isinstance(raw["bond"], str) else raw["bond"].decode("utf-8", "ignore"))
        out["rent"]["url"] = URL["bond_page"]
    elif prev.get("rent", {}).get("regions"):
        out["rent"] = {**prev["rent"], "stale": True}
        warn.append("렌트 보증금 접속 실패 — 지난 값 유지")
    else:
        warn.append("렌트 보증금 자료 없음")

    if raw.get("qv"):
        qv = parse_qv_page(raw["qv"])
        if raw.get("qv_report"):
            akl = parse_qv_auckland(raw["qv_report"])
            if akl:
                qv["auckland"] = akl
            else:
                warn.append("QV 보고서에서 오클랜드 숫자를 찾지 못함")
        cities = parse_qv_cities(raw["qv"])
        if len(cities) >= 3:
            qv["cities"] = cities
        else:
            warn.append("QV 페이지에서 도시별 집값을 찾지 못함")
        qv["url"] = URL["qv"]
        if qv.get("avg"):
            out.setdefault("nz", {})["qv"] = qv
        else:
            warn.append("QV 페이지 형식이 바뀜 (평균 집값 없음)")
    if keep("nz", "qv"):
        warn.append("QV 접속 실패 — 지난 값 유지")

    if raw.get("abs_page"):
        ab = parse_abs_page(raw["abs_page"])
        if raw.get("abs_xlsx"):
            try:
                ab.update(parse_abs_xlsx(raw["abs_xlsx"]))
            except Exception as e:  # noqa: BLE001
                warn.append(f"ABS 표 읽기 실패: {type(e).__name__}")
        ab["url"] = URL["abs"]
        ab.pop("xlsx", None)
        if ab.get("mean_price") and ab.get("mean_change") is not None and ab["mean_price"] - ab["mean_change"] > 0:
            ab["mean_change_pct"] = _r(ab["mean_change"] / (ab["mean_price"] - ab["mean_change"]) * 100)
        if ab.get("mean_price") or ab.get("cities"):
            out.setdefault("au", {})["abs"] = ab
    if keep("au", "abs"):
        warn.append("호주 통계청 접속 실패 — 지난 값 유지")

    # ── 3단계: 모기지 금리·공식 전망·기관 전망·신호등·규칙 해설
    if raw.get("mortgage"):
        mo = ho.parse_mortgage(raw["mortgage"])
        if mo:
            out["mortgage"] = mo
        else:
            warn.append("모기지 금리표 형식이 바뀜")
    else:
        warn.append("모기지 금리 없음")
    pm = prev.get("mortgage") or {}
    if not out.get("mortgage") and pm.get("banks"):
        out["mortgage"] = {**pm, "stale": True}   # 못 받으면 지난 표를 '지난 값'으로
    if out.get("mortgage"):
        fresh = None if out["mortgage"].get("stale") else out["mortgage"]
        hist = mortgage_hist(pm.get("hist"), fresh, out["updated"][:10])
        if hist:
            out["mortgage"]["hist"] = hist
    outlook: dict = {}
    if raw.get("efu_xlsx"):
        try:
            ef = ho.parse_efu_xlsx(raw["efu_xlsx"])
        except Exception as e:  # noqa: BLE001
            ef = None
            warn.append(f"재무부 전망 표 읽기 실패: {type(e).__name__}")
        if ef:
            outlook["official"] = {**ho.mark_past(ef, out["updated"][:10]), **(raw.get("efu_meta") or {})}
        elif "재무부 전망 표 읽기 실패" not in " ".join(warn):
            warn.append("재무부 전망 표 형식이 바뀜")
    else:
        warn.append("재무부 전망 없음")
    old_look = prev.get("outlook") or {}
    if not outlook.get("official") and old_look.get("official"):
        outlook["official"] = {**ho.mark_past({**old_look["official"]}, out["updated"][:10]), "stale": True}
    for reg in ("nz", "au"):
        if raw.get(f"fc_{reg}"):
            outlook[reg] = ho.parse_forecast_feed(raw[f"fc_{reg}"], reg)
        elif old_look.get(reg):   # 못 받으면 지난 제목을 그대로 (날짜가 함께 보임)
            outlook[reg] = old_look[reg]
    out["outlook"] = outlook
    out["signals"] = ho.signals(out)
    out["commentary"] = {"rule": ho.rule_commentary(out)}

    out["notes"] = [
        "동조는 두 나라 집값 1년 변화율의 상관계수예요. 함께 움직였다는 뜻일 뿐, 한쪽이 다른 쪽을 움직인다는 뜻은 아니에요.",
        "BIS·OECD 분기 자료는 발표가 몇 달 늦어요. 최신 흐름은 QV(뉴질랜드 월간)·ABS(호주 분기) 숫자로 함께 봐요.",
        "소득·렌트 대비 집값은 OECD 가 장기 평균을 100 으로 맞춘 값이라, 100 보다 높을수록 역사적으로 비싼 편이에요.",
        "렌트는 그 달 새로 맺은 임대차의 보증금 신고 기준 주간 렌트 중간값이에요.",
    ]
    out["sources"] = [
        {"label": "BIS 주거용 부동산 가격 (분기)", "url": SRC_PAGES["bis_spp"]},
        {"label": "BIS 정책금리", "url": SRC_PAGES["bis_cbpol"]},
        {"label": "OECD 주택가격 (소득·렌트 대비)", "url": SRC_PAGES["oecd"]},
        {"label": "Tenancy Services 렌트 보증금", "url": URL["bond_page"]},
        {"label": "QV House Price Index", "url": URL["qv"]},
        {"label": "ABS Total Value of Dwellings", "url": URL["abs"]},
        {"label": "interest.co.nz 은행 모기지 금리", "url": ho.MORTGAGE_URL},
    ]
    if outlook.get("official", {}).get("url"):
        out["sources"].append({"label": f"NZ Treasury {outlook['official'].get('name', '')}", "url": outlook["official"]["url"]})
    out["warnings"] = warn
    return out


FRESH = ("bis_spp", "bis_cbpol", "oecd", "bond", "qv", "abs_page", "mortgage")   # 하나라도 새로 받아야 파일을 고친다


def validate(d: dict) -> list[str]:
    """올리기 전 점검: 핵심(동조·두 나라 지수)이 없으면 올리지 않는다."""
    errs = []
    if not d.get("sync", {}).get("series"):
        errs.append("동조 시계열 없음")
    for c in ("nz", "au"):
        if not d.get(c, {}).get("index", {}).get("hist"):
            errs.append(f"{c} 지수 없음")
    s = d.get("sync", {})
    for k in ("corr_5y", "corr_10y"):
        v = s.get(k)
        if v is not None and not -1 <= v <= 1:
            errs.append(f"{k} 범위 밖")
    return errs


# ── 수집 ────────────────────────────────────────────────────

def fetch_all() -> dict:
    import httpx

    raw: dict = {}
    with httpx.Client(timeout=60, headers={"User-Agent": UA}, follow_redirects=True) as c:
        def get(key: str, url: str, binary: bool = False):
            try:
                r = c.get(url)
                r.raise_for_status()
                raw[key] = r.content if binary else r.text
            except Exception as e:  # noqa: BLE001
                print(f"warn: {key} failed: {type(e).__name__} {e}"[:200], file=sys.stderr)

        get("bis_spp", URL["bis_spp"])
        get("bis_cbpol", URL["bis_cbpol"])
        get("bis_cbpol_d", URL["bis_cbpol_d"].format(start=(datetime.now(timezone.utc) - timedelta(days=100)).date().isoformat()))
        get("oecd", URL["oecd"])
        if not raw.get("oecd") or "HPI_YDH_AVG" not in raw["oecd"]:
            get("oecd", URL["oecd_all"])
        get("bond_page", URL["bond_page"])
        m = re.search(r'href="([^"]*detailed-monthly-region-tenancy[^"]*\.csv[^"]*)"', raw.get("bond_page", ""), re.I)
        if m:
            get("bond", urljoin("https://www.tenancy.govt.nz", html.unescape(m.group(1))))
        get("qv", URL["qv"])
        rep = parse_qv_page(raw.get("qv", "")).get("report_url")
        if rep:
            get("qv_report", rep)
        get("abs_page", URL["abs"])
        x = parse_abs_page(raw.get("abs_page", "")).get("xlsx")
        if x:
            get("abs_xlsx", x, binary=True)
        get("mortgage", ho.MORTGAGE_URL)
        for reg, u in ho.FORECAST_FEEDS.items():
            get(f"fc_{reg}", u)
        # 재무부: 가장 최근 발표(12월 → 선거 전 → 5월 → 작년)의 표 파일
        for cand in ho.efu_candidates(datetime.now(timezone.utc).year):
            try:
                r = c.get(cand["url"])
                if r.status_code != 200:
                    continue
                link = ho.efu_xlsx_link(r.text)
                if not link:
                    continue
                x = c.get(urljoin(cand["url"], link))
                x.raise_for_status()
                raw["efu_xlsx"], raw["efu_meta"] = x.content, cand
                break
            except Exception as e:  # noqa: BLE001
                print(f"warn: treasury {cand['url']} {type(e).__name__}"[:200], file=sys.stderr)
    return raw


def brief_rates(data_dir: Path) -> dict:
    """매일 브리핑(latest.json)에 실린 기준금리 — 일별 BIS 를 못 받았을 때의 예비 값."""
    try:
        ex = json.loads((data_dir / "latest.json").read_text(encoding="utf-8")).get("extras") or {}
        return (ex.get("policy_rates") or {}).get("rates") or {}
    except (OSError, ValueError):
        return {}


def load_raw(d: Path) -> dict:
    """개발용: 탐색 때 받아 둔 파일 이름 그대로."""
    names = {"bis_spp": "bis_spp.csv", "bis_cbpol": "bis_cbpol.csv", "bis_cbpol_d": "bis_cbpol_d.csv", "oecd": "oecd_hp.csv", "qv": "qv.html",
             "qv_report": "qv_article.html", "abs_page": "abs_latest.html"}
    raw: dict = {}
    for k, n in names.items():
        p = d / n
        if p.exists():
            raw[k] = p.read_text(errors="ignore")
    b = sorted(d.glob("bond_detailed-monthly-region-tenancy-*.csv"))
    if b:
        raw["bond"] = b[-1].read_text(errors="ignore")
    x = d / "abs_643202.xlsx"
    if x.exists():
        raw["abs_xlsx"] = x.read_bytes()
    for k, n in (("mortgage", "interest_borrowing.html"), ("fc_nz", "gn_nz_forecast.xml"), ("fc_au", "gn_au_forecast.xml")):
        if (d / n).exists():
            raw[k] = (d / n).read_text(errors="ignore")
    if (d / "treasury_befu26_0.xlsx").exists():
        raw["efu_xlsx"] = (d / "treasury_befu26_0.xlsx").read_bytes()
        raw["efu_meta"] = {"url": ho.EFU_BASE + "budget-economic-and-fiscal-update-2026", "name": "Budget Update 2026", "name_ko": "2026년 5월 예산 경제·재정 전망"}
    return raw


def add_ai(data: dict, no_ai: bool) -> None:
    """AI 해설 1회 (공용 예산 안에서). 실패해도 규칙 해설이 남는다."""
    if no_ai or not os.environ.get("GEMINI_API_KEY"):
        return
    try:
        from budget import allowance, describe, nz_today
        from common import load_config
        from llm import make_llm
        from usage import record, used_today

        cfg = load_config()
        data_dir = ROOT / cfg["output"]["data_dir"]
        day = nz_today()
        left, info = allowance("daily-brief", used_today(data_dir, day), int(cfg["llm"].get("guaranteed", 7)), day)
        print(describe("daily-brief", left, info), file=sys.stderr)
        if left < 1:
            print("warn: AI 예산 없음 — 규칙 해설만", file=sys.stderr)
            return
        llm = make_llm(cfg)
        llm.max_requests = 1
        try:
            ho.apply_ai(data, llm, llm.model_for("summary"))
        finally:
            if llm.requests:
                record(data_dir, day, llm.requests, cfg, kind="side")
    except Exception as e:  # noqa: BLE001
        print(f"warn: AI 해설 건너뜀: {type(e).__name__} {e}"[:300], file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    raw = load_raw(Path(argv[argv.index("--raw") + 1])) if "--raw" in argv else fetch_all()
    if "--raw" not in argv:
        raw["brief_rates"] = brief_rates(OUT.parent)
    try:
        prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else None
    except ValueError:
        prev = None
    if not any(raw.get(k) for k in FRESH):
        print("invalid: 이번에 받은 자료가 하나도 없음 — 지난 파일을 그대로 둠", file=sys.stderr)
        return 1
    data = build(raw, prev)
    add_ai(data, "--no-ai" in argv or "--raw" in argv)
    errs = validate(data)
    for w in data["warnings"]:
        print("warn:", w, file=sys.stderr)
    if errs:
        print("invalid:", "; ".join(errs), file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    s = data["sync"]
    print(f"housing.json: {OUT.stat().st_size // 1024}KB, sync 5y {s.get('corr_5y')} 10y {s.get('corr_10y')} lag {s.get('lag_q')}q "
          f"(r={s.get('lag_corr')}), warnings {len(data['warnings'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
