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

키: 환경변수 DATA_GO_KR_KEY (GitHub Secret). 키나 요청 주소는 로그에 남기지 않는다.
출력: web/public/data/seoul-housing.json
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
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


def collect(key: str, months: list[str], prev: dict) -> tuple[dict, list[str], Counter]:
    import httpx
    old = prev.get("monthly", {}) if prev.get("rules") == RULES else {}   # 규칙이 바뀌었으면 전부 새로 받음
    keep = set(months[:-REFETCH])
    monthly: dict[str, dict[str, dict]] = {c: {m: v for m, v in old.get(c, {}).items() if m in keep} for c, _ in GU}
    jobs = [(c, m) for c, _ in GU for m in months if m not in monthly[c]]
    warn: list[str] = []
    stats: Counter = Counter()

    def one(job):
        c, m = job
        st: Counter = Counter()
        try:
            return c, m, aggregate(fetch_all(client, key, "trade", c, m), fetch_all(client, key, "rent", c, m), st), None, st
        except ApiError as e:
            return c, m, None, str(e), st

    with httpx.Client(timeout=40, headers={"User-Agent": "daily-brief-seoul-housing"}) as client:
        with ThreadPoolExecutor(max_workers=6) as ex:
            for c, m, agg, err, st in ex.map(one, jobs):
                stats.update(st)
                if agg is not None:
                    monthly[c][m] = agg
                else:
                    warn.append(err or f"{c} {m}")
    return monthly, warn, stats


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
    monthly, warn, st = collect(key, months, prev)
    for w in warn[:10]:
        print("warn:", w, file=sys.stderr)
    data = build(monthly, months, kst.isoformat(timespec="minutes"))
    data["monthly"] = monthly
    data["warnings"] = sorted({w.split(":")[-1].strip() for w in warn})[:5]
    errs = validate(data)
    if errs:
        print("invalid:", "; ".join(errs), file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    s = data["summary"]
    print(f"seoul-housing.json: {OUT.stat().st_size // 1024}KB, 매매 상승 {s['trade']['up']} 하락 {s['trade']['down']}, "
          f"전세 상승 {s['jeonse']['up']} 하락 {s['jeonse']['down']}, 실패 {len(warn)}건 · 새로 받은 달에서 뺀 거래: "
          f"해제 {st['cancel']} · 직거래 {st['direct']} · 갱신 {st['renew']} · 면적 밖 {st['size']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
