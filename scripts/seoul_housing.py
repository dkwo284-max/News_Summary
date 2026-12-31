"""서울 25개 구 + 경기 12곳 아파트 매매·전세·월세 (국토교통부 실거래가 공개 자료, 공공데이터포털).

한국 탭 '부동산' 칩용. 값 변화는 전부 '같은 집끼리' 견준다 — 달마다 팔린 집이 달라서 거래 중간값을 앞뒤로 견주면
'어떤 집이 팔렸는지'가 달라진 것까지 값 변화로 잡히기 때문. 계산은 kr_index.py.

- 3개월·1년 변화: 최근 3개월 묶음을 앞 3개월·1년 전 같은 3개월과 비교(이번 달 포함, 90% 범위가 0을 걸치면 '뚜렷하지 않음').
  두 시기 둘레(6개월)에 팔린 같은 집끼리만 견줌
- 고점 대비: 구마다 거래액이 큰 단지 5곳의 최근 90일 최저가 ÷ 2020년 뒤 최고 실거래가 / 언제 가격: 매매 지수가 지금과 같았던 달
- 금액대별 한 달 변화: 서울 · 경기 전체 · 부산
- '사는 사람들' 카드: 최근 91일 매매의 금액 분포(화면에서 '내 조건으로 살 수 있던 집'을 셈)와 거래로 본 심리 (kr_buyers.py)
- 매매: 아파트 매매 실거래가 공개 자료 (getRTMSDataSvcAptTrade), 해제·직거래는 뺌
- 전세·월세: 아파트 전월세 실거래가 공개 자료 (getRTMSDataSvcAptRent), 갱신 계약은 뺌(5% 상한이라 시세보다 늦게 움직임).
  월세는 보증금 × 연 5% ÷ 12를 더한 '환산 월세'로 비교 (전환율은 비교용 가정값)
- '지금 값'만 거래 중간값: 전용 50~100㎡ 거래를 84㎡로 환산한 달별 중간값 세 개의 가운데 값
- 신고 기한이 계약 후 30일이라 이번 달과 지난달 숫자는 아직 늘어나는 중(잠정)
- 단기 보기(quick, 매일 갱신): 최근 4주(어제까지 28일) 거래를 같은 단지·같은 면적형(전용면적 정수 부분)의 직전 12주
  거래 중간값과 비교한다. 단지마다 로그 비율의 가운데 값을 내고, 구·서울 전체에서 그 20% 절사 평균과
  90% 범위(Tukey–McLaughlin, 윈저화 분산 + t 분포)를 낸다. 전세·월세는 같은 단지에서 같은 금액 계약(5억 → 5억)이 많아
  단지별 값의 가운데가 0에 붙기 쉬워서, 가운데 값 대신 절사 평균으로 오름·내림 쏠림을 잡는다. 단지별로 ±1% 밖에서
  오른/내린 단지 수도 함께 낸다. 서울 전체 주간 흐름은 최근 12주 각 주를 그 12주보다 앞선 12주(고정 기준)와 같은 방식으로 비교한다.

받은 거래는 필요한 칸만 HOUSING_CACHE 폴더에 모아 둔다(Actions 캐시에 보관, 저장소에는 안 올림). 이번 달과 앞 석 달은 날마다,
그 앞 달은 30일마다 다시 받는다(늦게 들어오는 해제 신고). 한도에 걸리면 받은 만큼만 저장하고 다음 날 이어서 받는다.

키: 환경변수 DATA_GO_KR_KEY (GitHub Secret). 키나 요청 주소는 로그에 남기지 않는다.
출력: web/public/data/seoul-housing.json
"""
from __future__ import annotations

import gzip
import json
import math
import os
import statistics
import sys
import threading
import time
import xml.etree.ElementTree as ET
import zlib
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "data" / "seoul-housing.json"
CACHE = Path(os.environ.get("HOUSING_CACHE") or ROOT / ".cache" / "kr-deals")

API = {
    "trade": "https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade",
    "rent": "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent",
}
# 분양권·입주권 전매: 준공됐어도 등기 전인 단지(예: 올림픽파크포레온)는 여기에만 신고된다. 활용신청이 따로라 안 되면 이것만 건너뜀
SILV = "https://apis.data.go.kr/1613000/RTMSDataSvcSilvTrade/getRTMSDataSvcSilvTrade"
SILV_FIRST = "202301"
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
# 서울 남쪽·동쪽에 붙은 경기 12곳
GG = [
    ("41210", "광명시"), ("41290", "과천시"), ("41173", "안양시 동안구"), ("41430", "의왕시"), ("41450", "하남시"),
    ("41131", "성남시 수정구"), ("41133", "성남시 중원구"), ("41135", "성남시 분당구"), ("41465", "용인시 수지구"),
    ("41111", "수원시 장안구"), ("41115", "수원시 팔달구"), ("41117", "수원시 영통구"),
]
AREAS = GU + GG
# 금액대별 표에만 쓰는 나머지 경기 시·구와 부산 (자료가 없는 옛 코드는 0건으로 지나감)
GG_REST = ("41113 41115 41150 41171 41192 41194 41196 41220 41250 41271 41273 41281 41285 41287 41310 41360 41370 41390 41410 41461 41463 "
           "41480 41500 41550 41570 41591 41593 41595 41597 41610 41630 41650 41670 41800 41820 41830").split()
BUSAN = "26110 26140 26170 26200 26230 26260 26290 26320 26350 26380 26410 26440 26470 26500 26530 26710".split()
REGION = {
    "서울": [c for c, _ in GU],
    "경기": sorted({c for c, _ in GG} | set(GG_REST)),
    "부산": BUSAN,
}
MAIN = [c for c, _ in AREAS]
REST = [c for r in ("경기", "부산") for c in REGION[r] if c not in MAIN]
KINDS = ("trade", "jeonse", "wolse")
FIRST = "202001"       # 매매 지수·고점의 첫 달
N_MONTHS = 15          # 이번 달까지 15개월 (1년 전 3개월 묶음까지)
N_BANDS = 9            # 금액대별 표: 기준 달 + 8개월
FRESH = 4              # 신고·해제가 계속 들어오는 이번 달과 앞 석 달은 날마다 다시 받음
ROTATE = 30            # 그 앞 달은 이 날수마다 한 번씩 다시 받음
MAX_CALLS = 7000       # 하루에 부를 최대 횟수 (공공데이터포털 개발 계정 한도 안)
MAX_MIN = 35           # 받기에 쓰는 최대 시간(분). 남은 것은 다음 날
PER_SEC = 9            # 1초에 부르는 최대 횟수 (한꺼번에 몰리면 HTTP 429)
WAITS = (5, 20, 60)    # HTTP 429를 받으면 모두 이만큼(초) 쉬고 다시. 세 번 쉬어도 같으면 하루 한도로 봄
MIN_N = 10             # 3개월 거래가 이보다 적으면 '지금 값'을 내지 않음
NEED = 60              # 같은 집 비교에 필요한 최소 거래 (15개월)
STD_AREA = 84          # 전용 84㎡ 환산
AREA = (50, 100)       # '지금 값'과 단기 보기는 전용 50~100㎡(59·74·84㎡형)만 씀
CONV = 0.05            # 월세 비교용 보증금 환산율(연, 가정값)
RULES = 4              # 집계 규칙 판 (4 = 같은 집끼리 비교)
STORE_V = 1            # 모아 둔 거래 줄의 모양. 바뀌면 전부 새로 받음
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


# ── 파싱 (순수 함수) ─────────────────────────────────────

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


def deal_date(it: dict) -> date | None:
    """계약일 (dealYear·dealMonth·dealDay)."""
    y, m, d = (_num(_pick(it, *ns)) for ns in (("dealYear", "년"), ("dealMonth", "월"), ("dealDay", "일")))
    if not (y and m and d):
        return None
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def _home(it: dict) -> list | None:
    """[법정동, 지번, 단지명, 전용면적, 계약일 YYYYMMDD] — 하나라도 없으면 None (지번은 빈칸 허용)."""
    area, d = _num(_pick(it, "excluUseAr", "전용면적")), deal_date(it)
    nm = " ".join((_pick(it, "aptNm", "아파트") or "").split())
    if not (area and d and nm):
        return None
    return [(_pick(it, "umdNm", "법정동") or "").strip(), (_pick(it, "jibun", "지번") or "").strip(), nm, round(area, 2),
            d.year * 10000 + d.month * 100 + d.day]


def trade_rows(items: list[dict], stats: Counter | None = None) -> list[list]:
    """매매 → [법정동, 지번, 단지명, 전용면적, 계약일, 금액(만원), 층]. 해제·직거래는 뺌 (stats에 뺀 까닭을 셈)."""
    st = stats if stats is not None else Counter()
    out = []
    for it in items:
        if (_pick(it, "cdealType", "해제여부") or "").strip().upper() in ("O", "Y"):
            st["cancel"] += 1
            continue
        if "직거래" in (_pick(it, "dealingGbn", "거래유형") or ""):
            st["direct"] += 1
            continue
        hm, amt, fl = _home(it), _num(_pick(it, "dealAmount", "거래금액")), _num(_pick(it, "floor", "층"))
        if hm and amt:
            out.append([*hm, int(amt), None if fl is None else int(fl)])
        else:
            st["bad"] += 1
    return out


def rent_rows(items: list[dict], stats: Counter | None = None) -> list[list]:
    """전월세 → [법정동, 지번, 단지명, 전용면적, 계약일, 보증금(만원), 월세(만원), 층]. 갱신 계약은 뺌."""
    st = stats if stats is not None else Counter()
    out = []
    for it in items:
        if "갱신" in (_pick(it, "contractType", "계약구분") or ""):
            st["renew"] += 1
            continue
        hm, dep, mon = _home(it), _num(_pick(it, "deposit", "보증금액")) or 0, _num(_pick(it, "monthlyRent", "월세금액")) or 0
        fl = _num(_pick(it, "floor", "층"))
        if hm and (dep or mon):
            out.append([*hm, int(dep), int(mon), None if fl is None else int(fl)])
        else:
            st["bad"] += 1
    return out


def by_kind(trades: list[list], rents: list[list]) -> dict[str, list[tuple]]:
    """모아 둔 줄 → {종류: [(법정동, 지번, 단지명, 전용면적, 계약일, 금액, 층)]}. 월세 금액 = 월세 + 보증금 × CONV ÷ 12."""
    out: dict[str, list[tuple]] = {"trade": [tuple(r) for r in trades], "jeonse": [], "wolse": []}
    for dong, jb, nm, area, d, dep, mon, fl in rents:
        if mon > 0:
            out["wolse"].append((dong, jb, nm, area, d, mon + dep * CONV / 12, fl))
        else:
            out["jeonse"].append((dong, jb, nm, area, d, dep, fl))
    return out


def with_silv(trades: list[tuple], silv: list[list]) -> list[tuple]:
    """매매에 분양권·입주권 거래를 더함. 같은 동에 이름이 같은 단지가 매매에 있으면 그 지번으로 맞춘다(등기 전후로 지번이 달라짐)."""
    import kr_index as K
    key = lambda dong, nm: (dong, "".join(K.clean(nm).split()))   # noqa: E731
    home = {key(r[0], r[2]): (r[1], r[2]) for r in sorted(trades, key=lambda r: r[4])}
    out = list(trades)
    for r in silv:
        jb, nm = home.get(key(r[0], r[2]), (r[1], r[2]))
        out.append((r[0], jb, nm, *r[3:]))
    return out


# ── 달 목록 · 지금 값 ─────────────────────────────────────

def months_to(end: date, n: int) -> list[str]:
    """end 가 든 달까지 n개월, 오래된 순 'YYYYMM'."""
    k = end.year * 12 + end.month - 1
    return [f"{i // 12}{i % 12 + 1:02d}" for i in range(k - n + 1, k + 1)]


def months_since(first: str, end: date) -> list[str]:
    return months_to(end, (end.year - int(first[:4])) * 12 + end.month - int(first[4:]) + 1)


def level(rows: list[tuple], months: list[str], wolse: bool = False) -> dict[str, dict]:
    """달마다 {n: 거래 수, v: 전용 84㎡ 환산 중간값(만원)} — 전용 50~100㎡ 거래만."""
    vals: dict[str, list[float]] = defaultdict(list)
    mset = set(months)
    for _, _, _, area, d, price, _ in rows:
        m = str(d // 100)
        if m in mset and AREA[0] <= area <= AREA[1]:
            vals[m].append(price / area)
    return {m: {"n": len(x), "v": round(statistics.median(x) * STD_AREA, 1 if wolse else 0)} for m, x in vals.items()}


def window(series: dict[str, dict], months: list[str]) -> tuple[float | None, int]:
    """여러 달 → 달별 중간값의 가운데 값, 거래 수 합.
    거래 수로 가중하면 한 달에 몰린 일괄 계약(공공임대·새 단지 입주 등)이 묶음 전체를 끌고 가서 가운데 값을 씀."""
    pts = [series[m] for m in months if m in series and series[m].get("n")]
    n = sum(p["n"] for p in pts)
    if n < MIN_N:
        return None, n
    return statistics.median([p["v"] for p in pts]), n


# ── 구마다: 같은 집끼리 견준 변화 ───────────────────────────

def trend(rows: list[tuple], D, months: list[str], ix_months: list[str], asof: date, kind: str) -> tuple[dict, dict | None]:
    """한 구·한 종류. D = kr_index.load(rows), ix_months: 지수를 낼 달(오래된 순, 마지막 15개월 이상). 돌려줌: (화면용, 매매 지수 원본)."""
    import kr_index as K
    lv = level(rows, months, kind == "wolse")
    now, n3 = window(lv, months[-3:])
    x = K.index(D, ix_months, asof, need=NEED) if len(rows) >= NEED else None
    ix = x["ix"][-len(months):] if x else [None] * len(months)
    nd = 1 if kind == "wolse" else 0
    t = {"now": round(now, 1) if now is not None else None, "n3": n3,
         "chg3": x and x["chg3"], "chg3r": x and x["chg3r"], "yoy": x and x["yoy"], "yoyr": x and x["yoyr"],
         "dir": K.sign(x["chg3r"]) if x else None,
         # 흐름: 지금 값에 지수를 곱한 값 (팔린 집이 달라져서 생기는 출렁임이 없음)
         "series": [[m, round(now * i / 100, nd) if now is not None and i is not None else None, lv.get(m, {}).get("n", 0)] for m, i in zip(months, ix)]}
    return t, x


def build(store: "Store", asof: date, updated: str) -> dict:
    """모아 둔 거래 → 화면용 JSON (단기 보기는 따로 붙임)."""
    import kr_buyers as Y
    import kr_index as K
    months, full = months_to(asof, N_MONTHS), months_since(FIRST, asof)
    out: dict[str, list] = {"gu": [], "gg": []}
    price: dict[str, dict] = {}
    deals: dict[str, list[tuple]] = {}
    for code, ko in AREAS:
        rows = by_kind(store.rows("trade", code), store.rows("rent", code, set(months)))
        deals[code] = rows["trade"]
        have = store.covered("trade", code, full)          # 이번 달부터 빈 달 없이 거슬러 올라간 달들
        g: dict = {"code": code, "ko": ko}
        for k in KINDS:
            D = K.load(rows[k], asof)
            g[k], x = trend(rows[k], D, months, have if k == "trade" and len(have) > len(months) else months, asof, k)
            if k == "trade" and x and have == full:
                price[code] = {"ix": x["ix"], "peak": x["peak"], "when": K.when(x["ix"], full, x["peak"], x["chg3r"]), "lead": K.leads(D, asof), "drop": K.drops(K.load(with_silv(rows[k], store.rows("silv", code)), asof), asof), "rec": K.records(D, asof)}
        out["gu" if code[:2] == "11" else "gg"].append(g)
    summary = {k: {"up": 0, "down": 0, "flat": 0} for k in KINDS}
    for g in out["gu"]:
        for k in KINDS:
            if g[k]["dir"]:
                summary[k][g[k]["dir"]] += 1
    # 금액대별 한 달 변화: 받은 달이 다 차 있는 지역만
    bm = months_to(asof, N_BANDS)
    reg = {}
    for name, codes in REGION.items():
        if sum(store.at("trade", c, m) is not None for c in codes for m in bm) < 0.97 * len(codes) * len(bm):
            continue
        ds = [K.load(r, asof) for c in codes if (r := [tuple(x) for x in store.rows("trade", c, set(bm))])]
        b = K.bands(K.merge(ds), K.BANDS[name], bm, asof) if ds else None
        if b:
            reg[name] = b
    return {
        "updated": updated, "rules": RULES, "asof": asof.isoformat(), "area": list(AREA), "conv": CONV,
        "months": months, "recent": months[-3:], "prev": months[-6:-3], "provisional": months[-1],
        "unit": {"trade": "만원 (전용 84㎡ 환산)", "jeonse": "만원 (전용 84㎡ 환산 보증금)", "wolse": "만원/월 (전용 84㎡ 환산, 보증금 연 5% 환산 포함)"},
        "flat_band": 0, "min_n": MIN_N, **out, "summary": summary,
        "price": {"first": FIRST, "areas": price}, "bands": {"months": bm, "reg": reg},
        "buyers": Y.build(deals, {"seoul": [c for c, _ in GU], "gg": [c for c, _ in GG]}, asof),
        "sources": [{"label": "국토교통부 아파트 매매 실거래가 (공공데이터포털)", "url": SRC["trade"]},
                    {"label": "국토교통부 아파트 전월세 실거래가 (공공데이터포털)", "url": SRC["rent"]}],
    }


def validate(d: dict) -> list[str]:
    errs = []
    for k, f, what in (("trade", "now", "매매 값"), ("trade", "chg3", "매매 3개월 변화"), ("jeonse", "now", "전세 값")):
        have = sum(1 for g in d.get("gu", []) if g[k][f] is not None)
        if have < 20:
            errs.append(f"{what}이 있는 구가 {have}곳뿐")
    return errs


# ── 단기 보기: 같은 단지·같은 면적형 비교 (순수 함수) ─────────

def deal_records(kinds: dict[str, list[tuple]], gu: str, months: set[str]) -> list[tuple[str, str, date, float]]:
    """한 구의 거래 → [(종류, 묶음 열쇠, 계약일, ㎡당 값)]. 열쇠: 구 | 법정동 | 지번 | 단지명 | 전용면적 정수 부분(84.97 → 84). 전용 50~100㎡만."""
    out: list[tuple[str, str, date, float]] = []
    for kind, rows in kinds.items():
        for dong, jb, nm, area, d, price, _ in rows:
            if str(d // 100) in months and AREA[0] <= area <= AREA[1]:
                out.append((kind, f"{gu}|{dong}|{jb}|{nm}|{int(area)}", date(d // 10000, d // 100 % 100, d % 100), price / area))
    return out


def quick_span(today: date) -> tuple[date, list[str]]:
    """(기준일 = 어제, 받아야 할 달 'YYYYMM' 목록 — 주간 흐름의 고정 기준 12주 첫날이 든 달부터 기준일이 든 달까지)."""
    asof = today - timedelta(days=1)
    first = asof - timedelta(days=7 * QUICK_WEEKS - 1 + QUICK_BASE)
    return asof, months_since(f"{first.year}{first.month:02d}", asof)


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
    """recs: {구코드: [(종류, 단지 열쇠, 계약일, 값)]} → 화면용 'quick' (구별 최근 4주 · 서울 전체 최근 4주 · 서울 전체 주간 흐름).
    summary 는 서울 25개 구만 센다."""
    rlo, rhi = asof - timedelta(days=QUICK_DAYS - 1), asof
    blo, bhi = rlo - timedelta(days=QUICK_BASE), rlo - timedelta(days=1)
    weeks = [(asof - timedelta(days=7 * k + 6), asof - timedelta(days=7 * k)) for k in range(QUICK_WEEKS)][::-1]   # 오래된 주 → 최근 주
    wblo, wbhi = weeks[0][0] - timedelta(days=QUICK_BASE), weeks[0][0] - timedelta(days=1)
    seoul_codes = {c for c, _ in GU}
    per: dict[str, dict[str, list]] = {c: {k: [] for k in KINDS} for c, _ in AREAS}
    seoul: dict[str, list] = {k: [] for k in KINDS}
    for c, rows in recs.items():
        for kind, key, d, v in rows:
            if c in per and kind in seoul:
                per[c][kind].append((key, d, v))
                if c in seoul_codes:
                    seoul[kind].append((key, d, v))
    gu, summary = {}, {k: {"up": 0, "down": 0, "unclear": 0, "na": 0} for k in KINDS}
    for c, _ in AREAS:
        gu[c] = {k: compare(per[c][k], rlo, rhi, blo, bhi) for k in KINDS}
        for k in KINDS if c in seoul_codes else ():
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


# ── 받은 거래 모아 두기 ─────────────────────────────────────

class Store:
    """{api}-{구코드}.json.gz = {"v": 줄 모양 판, "m": {"YYYYMM": {"at": 받은 날, "rows": [...]}}}. 파일이 없거나 깨졌으면 빈 것으로 본다."""

    def __init__(self, root: Path):
        self.root, self.d, self.dirty = Path(root), {}, set()

    def _get(self, api: str, code: str) -> dict:
        k = (api, code)
        if k not in self.d:
            p = self.root / f"{api}-{code}.json.gz"
            try:
                x = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
            except (OSError, EOFError, ValueError, zlib.error):
                x = {}
            self.d[k] = x["m"] if isinstance(x, dict) and x.get("v") == STORE_V else {}
        return self.d[k]

    def at(self, api: str, code: str, ym: str) -> str | None:
        return self._get(api, code).get(ym, {}).get("at")

    def rows(self, api: str, code: str, months: set[str] | None = None) -> list[list]:
        return [r for m, x in sorted(self._get(api, code).items()) if months is None or m in months for r in x["rows"]]

    def covered(self, api: str, code: str, months: list[str]) -> list[str]:
        """마지막 달부터 빈 달 없이 거슬러 올라간 달들 (오래된 순)."""
        d, n = self._get(api, code), 0
        while n < len(months) and months[-1 - n] in d:
            n += 1
        return months[len(months) - n:]

    def put(self, api: str, code: str, ym: str, rows: list[list], at: str) -> None:
        self._get(api, code)[ym] = {"at": at, "rows": rows}
        self.dirty.add((api, code))

    def prune(self, api: str, code: str, keep: set[str]) -> None:
        d = self._get(api, code)
        for m in [m for m in d if m not in keep]:
            del d[m]
            self.dirty.add((api, code))

    def save(self) -> int:
        self.root.mkdir(parents=True, exist_ok=True)
        n = len(self.dirty)
        for api, code in self.dirty:
            p = self.root / f"{api}-{code}.json.gz"
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps({"v": STORE_V, "m": self.d[api, code]}, ensure_ascii=False, separators=(",", ":")).encode(), 5))
            tmp.replace(p)
        self.dirty.clear()
        return n


def spans(today: date) -> dict[str, list[str]]:
    """쓰는 달: 매매 전체(full) · 전월세와 1년 비교(short) · 금액대 표(band)."""
    asof, qm = quick_span(today)
    return {"full": months_since(FIRST, asof), "short": sorted(set(months_to(asof, N_MONTHS)) | set(qm)), "band": months_to(asof, N_BANDS)}


def plan(store: Store, today: date, silv: bool = False) -> list[tuple[str, list[tuple[str, str, str]]]]:
    """받을 것을 급한 순서로 묶음: [(이름, [(api, 구코드, 달)])]. 오늘 이미 받은 달은 건너뜀."""
    td, sp = today.isoformat(), spans(today)
    full, short, band = sp["full"], sp["short"], sp["band"]
    fresh = short[-FRESH:]
    old = lambda api, c, m: (store.at(api, c, m) or "") < td   # noqa: E731
    main, rest = MAIN, REST
    a = [(api, c, m) for m in fresh[::-1] for c in main for api in API if old(api, c, m)]
    b = [(api, c, m) for m in short[::-1] if m not in fresh for c in main for api in API if store.at(api, c, m) is None]
    e = [("trade", c, m) for m in band[::-1] for c in rest if (old("trade", c, m) if m in fresh else store.at("trade", c, m) is None)]
    f = [("trade", c, m) for c in main for m in full[::-1] if m not in short and store.at("trade", c, m) is None]
    # 돌아가며 다시 받기: 받은 지 오래된 달부터, 하루에 전체의 1/ROTATE 남짓
    keep = [("trade", c, m) for c in main for m in full if m not in fresh] + [("rent", c, m) for c in main for m in short if m not in fresh] \
        + [("trade", c, m) for c in rest for m in band if m not in fresh]
    lim = (today - timedelta(days=ROTATE)).isoformat()
    g = sorted((j for j in keep if (store.at(*j) or td) <= lim), key=lambda j: store.at(*j))[:math.ceil(len(keep) / ROTATE * 1.5)]
    s = [("silv", c, m) for m in months_since(SILV_FIRST, today)[::-1] for c in main if (old("silv", c, m) if m in fresh else store.at("silv", c, m) is None)] if silv else []
    return [("최근 달", a), ("1년", b), ("금액대 표", e), ("2020년부터", f), ("다시 받기", g), *([("분양권·입주권", s)] if silv else [])]


# ── 수집 ────────────────────────────────────────────────────

class Meter:
    """부른 횟수·속도와 멈춤 표시 (여러 실이 같이 씀)."""

    def __init__(self, max_calls: int = MAX_CALLS, max_min: float = MAX_MIN, per_sec: float = PER_SEC):
        self.n, self.why, self.max_calls, self.gap, self.held = 0, "", max_calls, 1 / per_sec, 0
        self.end = time.monotonic() + max_min * 60
        self.next, self.lock = 0.0, threading.Lock()

    def tick(self) -> None:
        """한 번 부르기 전에: 횟수를 세고, 앞 호출과 간격이 벌어질 때까지 기다림."""
        with self.lock:
            self.n += 1
            at = self.next = max(self.next + self.gap, time.monotonic())
        time.sleep(max(0.0, at - time.monotonic()))

    def hold(self, sec: float) -> None:
        """HTTP 429: 모든 실이 sec 초 뒤에 이어서 부름."""
        with self.lock:
            self.held += 1
            self.next = max(self.next, time.monotonic() + sec)

    def stop(self) -> str:
        if not self.why:
            if self.n >= self.max_calls:
                self.why = f"하루 횟수 {self.max_calls} 도달"
            elif time.monotonic() > self.end:
                self.why = "시간 다 됨"
        return self.why


def is_quota(msg: str) -> bool:
    """하루 한도 초과 (공공데이터포털 결과 코드 22, HTTP 429)."""
    return "resultCode 22" in msg or "HTTP 429" in msg or "LIMITED_NUMBER" in msg


def fetch_all(client, key: str, api: str, lawd: str, ym: str, meter: Meter | None = None) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        last: Exception | None = None
        busy = 0
        for attempt in range(3 + len(WAITS)):
            try:
                if meter:
                    meter.tick()
                r = client.get(API.get(api, SILV), params={"serviceKey": key, "LAWD_CD": lawd, "DEAL_YMD": ym, "pageNo": page, "numOfRows": 1000})
                if r.status_code == 429:
                    if not meter or busy >= len(WAITS):   # 쉬어도 같으면 하루 한도
                        raise ApiError(f"HTTP 429 {' '.join(r.text.replace(key, '***').split())[:80]}")
                    meter.hold(WAITS[busy])
                    busy += 1
                    continue
                if r.status_code != 200:
                    raise ApiError(f"HTTP {r.status_code}")
                got, total = parse_xml(r.text)
                break
            except ApiError as e:
                if "resultCode" in str(e) or "HTTP 401" in str(e) or "HTTP 403" in str(e) or "HTTP 429" in str(e):
                    raise  # 키·권한·한도 오류는 재시도해도 같음
                last = e
            except Exception as e:  # noqa: BLE001  (네트워크 오류: 메시지에 주소가 섞이므로 종류만 남김)
                last = ApiError(type(e).__name__)
            if attempt - busy >= 2:
                raise ApiError(f"{api} {lawd} {ym}: {last}")
            time.sleep(2 * (attempt - busy + 1))
        else:
            raise ApiError(f"{api} {lawd} {ym}: {last}")
        items += got
        if len(items) >= total or not got:
            return items
        page += 1


def collect(key: str, store: Store, today: date, meter: Meter, silv: bool = False) -> tuple[list[str], Counter, dict[str, tuple[int, int, int]]]:
    """plan() 순서대로 받아 store 에 넣는다. 돌려줌: (경고, 뺀 거래 수, 묶음마다 (할 일, 받음, 실패))."""
    import httpx
    warn: list[str] = []
    stats: Counter = Counter()
    done: dict[str, tuple[int, int, int]] = {}

    def one(job):
        api, c, m = job
        if meter.stop():
            return job, None, None, Counter()
        st: Counter = Counter()
        try:
            items = fetch_all(client, key, api, c, m, meter)
            return job, (rent_rows if api == "rent" else trade_rows)(items, st), None, st
        except ApiError as e:
            if is_quota(str(e)):
                meter.why = "하루 한도 초과"
            return job, None, str(e), st

    with httpx.Client(timeout=40, headers={"User-Agent": "open-data-reader/1.0"}) as client:
        with ThreadPoolExecutor(max_workers=6) as ex:
            for name, jobs in plan(store, today, silv):
                ok = bad = 0
                for (api, c, m), rows, err, st in ex.map(one, jobs):
                    stats.update(st)
                    if rows is not None:
                        store.put(api, c, m, rows, today.isoformat())
                        ok += 1
                    elif err:
                        warn.append(err)
                        bad += 1
                done[name] = (len(jobs), ok, bad)
                store.save()
    sp = spans(today)
    for c in MAIN + REST:   # 더 안 쓰는 달은 지움
        store.prune("trade", c, set(sp["full"] if c in MAIN else sp["band"]))
        store.prune("rent", c, set(sp["short"]))
    store.save()
    return warn, stats, done


def normalize_key(raw: str) -> str:
    """공공데이터포털 인증키는 'Encoding'(%2B 등)과 'Decoding' 두 형식이다. 어느 쪽을 넣어도
    되도록 한 번 풀어 둔다(요청 때 httpx가 다시 인코딩하므로 인코딩된 키를 그대로 쓰면 이중 인코딩)."""
    key = (raw or "").strip()
    return unquote(key) if "%" in key else key


def report(d: dict) -> None:
    """실행 기록에 남기는 확인용 숫자."""
    P = d["price"]["areas"]
    for g in d["gu"] + d["gg"]:
        t, p = g["trade"], P.get(g["code"])
        r = lambda x: "–" if x is None else f"{x[0]:+}~{x[1]:+}"   # noqa: E731
        print(f"  {g['ko']}: 3개월 {t['chg3']} ({r(t['chg3r'])}) · 1년 {t['yoy']} · 전세 {g['jeonse']['chg3']} · 월세 {g['wolse']['chg3']}"
              + (f" · 고점 {p['peak']['m']} {p['peak']['v']} · {p['when']['st']} {p['when']['m'] or ''} · 대장 {(p['lead'] or {}).get('v')} ({len((p['lead'] or {}).get('list', []))}곳)"
                 f" · 신고가 {p['rec']['hi']}/{p['rec']['n']}" if p and p["when"] and p["rec"] else " · 2020년부터 모으는 중"))
    for c, p in P.items():
        print("DROP", c, " | ".join(f"{x['d']} {x['n']} {x['a']} {x['cur']}/{x['max']}({x['maxd'][:7]}) {x['last']} k{x['k']} o{x.get('odd', 0)} {x['v']}" for x in p["drop"]))
    for p in P.values():      # 임시: 기준을 정하기 전에는 화면 자료에 넣지 않음
        p.pop("drop", None)
    for name, b in d["bands"]["reg"].items():
        print(f"  금액대 {name}: 전체 {b['rows'][0]['d']} · 거래 {b['n']}건")
    y = d["buyers"]
    print(f"  사는 사람들: 최근 91일 매매 서울 {y['price']['all']['seoul']['n']}건 · 가운데 값 {y['price']['all']['seoul']['q'][20]}만원 · 심리(석 달) 서울 {y['mood']['areas']['seoul']['v']}")


def main() -> int:
    key = normalize_key(os.environ.get("DATA_GO_KR_KEY", ""))
    if not key:
        print("DATA_GO_KR_KEY 없음 — 건너뜀", file=sys.stderr)
        return 0
    kst = datetime.now(timezone(timedelta(hours=9)))
    today = kst.date()
    asof, qmonths = quick_span(today)
    # 먼저 한 번만 불러 보고(키 승인·활용신청 확인), 안 되면 바로 멈춤
    import httpx
    for attempt in range(3):   # 접속 지연(ConnectTimeout 등)은 잠깐 뒤 풀리는 일이 많아 1분 쉬고 다시
        try:
            with httpx.Client(timeout=40, headers={"User-Agent": "open-data-reader/1.0"}) as c:
                for api in API:
                    fetch_all(c, key, api, "11110", qmonths[-1])
            break
        except ApiError as e:
            if "resultCode" in str(e) or "HTTP 4" in str(e) or attempt == 2:
                print(f"invalid: 첫 호출 실패 — {e} (공공데이터포털 활용신청 승인·키를 확인)", file=sys.stderr)
                return 1
            print(f"warn: 첫 호출 실패 — {e}, 60초 뒤 다시", file=sys.stderr)
            time.sleep(60)
    silv = True
    try:
        with httpx.Client(timeout=40, headers={"User-Agent": "open-data-reader/1.0"}) as c:
            got = fetch_all(c, key, "silv", "11740", qmonths[-1])
        print("silv ok", len(got), sorted(got[0]) if got else "", file=sys.stderr)
    except ApiError as e:
        silv = False
        print(f"warn: 분양권·입주권 자료를 못 받음 — {e} (공공데이터포털에서 '아파트 분양권전매 실거래가 자료' 활용신청이 필요)", file=sys.stderr)
    store, meter = Store(CACHE), Meter()
    t0 = time.monotonic()
    warn, st, done = collect(key, store, today, meter, silv)
    print(f"받기: {meter.n}번 · {time.monotonic() - t0:.0f}초" + (f" · 몰려서 쉼 {meter.held}번" if meter.held else "") + " · " + " · ".join(f"{k} {ok}/{n}" + (f"(실패 {bad})" if bad else "") for k, (n, ok, bad) in done.items())
          + (f" · 멈춤: {meter.why}" if meter.why else ""), file=sys.stderr)
    for w in warn[:10]:
        print("warn:", w, file=sys.stderr)
    n, ok, _ = done["최근 달"]
    if n and ok < 0.8 * n:
        print(f"invalid: 최근 달을 {ok}/{n}만 받음 — 지난 파일을 그대로 둠", file=sys.stderr)
        return 1
    data = build(store, asof, kst.isoformat(timespec="minutes"))
    for c, dong, w in (("11740", "둔촌동", "포레온"), ("11680", "압구정동", "현대3"), ("11680", "압구정동", "현대1"), ("11680", "압구정동", "현대")):   # 임시
        rs = sorted((r for r in store.rows("trade", c) if r[0] == dong and w in r[2] and r[4] >= 20250901), key=lambda r: r[4])
        print("CHK", w, sorted({(r[1], r[2]) for r in rs}), [r[3:] for r in rs][-40:] if w != "현대" else "")
    data["warnings"] = sorted({w.split(":")[-1].strip() for w in warn})[:5]
    errs = validate(data)
    if errs:
        print("invalid:", "; ".join(errs), file=sys.stderr)
        return 1
    # 단기 보기는 덧붙임: 모자라면 빼고(화면에서 버튼이 숨음) 나머지는 그대로 저장
    qs = set(qmonths)
    recs = {c: deal_records(by_kind(store.rows("trade", c, qs), store.rows("rent", c, qs)), c, qs) for c, _ in AREAS}
    q = quick_view(recs, asof)
    qerr = validate_quick(q)
    if qerr:
        print("warn:", "; ".join(qerr), "— 단기 보기는 이번에 뺌", file=sys.stderr)
    else:
        data["quick"] = q
        s4 = q["seoul"]
        print("quick: " + " · ".join(f"{k} {s4[k]['m']}% ({s4[k]['lo']}~{s4[k]['hi']}, 단지 {s4[k]['n']})" for k in KINDS)
              + f" · 거래 {sum(len(v) for v in recs.values())}건 · {q['recent'][0]}~{q['recent'][1]}", file=sys.stderr)
    report(data)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    s = data["summary"]
    print(f"seoul-housing.json: {OUT.stat().st_size // 1024}KB, 서울 매매 오름 {s['trade']['up']} 내림 {s['trade']['down']}, 전세 오름 {s['jeonse']['up']} 내림 {s['jeonse']['down']}, "
          f"고점 자료 {len(data['price']['areas'])}/{len(AREAS)}곳, 실패 {len(warn)}건 · 새로 받은 달에서 뺀 거래: "
          f"해제 {st['cancel']} · 직거래 {st['direct']} · 갱신 {st['renew']} · 빈칸 {st['bad']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
