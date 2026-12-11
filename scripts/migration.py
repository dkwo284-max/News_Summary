"""뉴질랜드 이민자·유학생 추이 → web/public/data/migration.json (AI 없음)

- 이민자: Stats NZ 'International migration' 월간 발표(잠정 추정치, 12/16 규칙)의 CSV.
  발표 페이지를 찾아 CSV(또는 ZIP 속 CSV)를 받고, 월별 도착·출국·순유입과 비자 종류별 도착,
  뉴질랜드 시민/외국인, 한국(마지막 거주국 기준)을 뽑는다. 연도별 합계, 최근 12개월 누적(실시간 추세), 전년 대비를 계산.
- 유학생: 교육기관 등록 유학생 수(ENZ·교육부 연간 발표). 1년에 한 번 나오는 숫자라 출처와 함께 아래 표에 적어 두고,
  새 발표가 나오면 사람이(또는 주간 점검 작업이) 고친다. 같은 기준의 숫자를 못 찾은 해는 None.
- 실행: GitHub Actions(migration.yml)에서 매달. `--raw DIR` 로 받아 둔 파일로 다시 계산할 수 있다.
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import re
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web/public/data/migration.json"
UA = "Mozilla/5.0 (compatible; DailyBriefBot/1.0; +https://github.com/dkwo284-max/News_Summary)"
BASE = "https://www.stats.govt.nz"
INDEX_PAGES = [f"{BASE}/topics/migration", f"{BASE}/information-releases/"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
FIRST_YEAR = 2015

# 교육기관 등록 유학생 수(연간, 전 부문: 학교·대학·폴리텍·사립 교육기관·어학원). 같은 기준을 확인한 해만 넣는다.
STUDENTS = [
    {"y": 2016, "n": 131609, "src": "ENZ International Education Dashboard 2016", "url": "https://www.enz.govt.nz/assets/Uploads/International-Education-Dashboard-for-2016.pdf"},
    {"y": 2017, "n": 125392, "src": "ENZ (2018.6)", "url": "https://www.enz.govt.nz/news-and-research/ed-news/2017-student-enrolments-show-focus-on-value/"},
    {"y": 2018, "n": 117276, "src": "교육부 자료 (ICEF 보도)", "url": "https://monitor.icef.com/2019/12/new-zealands-international-enrolment-declined-in-2018/"},
    {"y": 2019, "n": 115705, "src": "ENZ 연차보고서", "url": "https://www.enz.govt.nz/assets/Education-New-Zealand-Annual-Report-Purongo-a-Tau-202324-FINAL-1.pdf"},
    {"y": 2020, "n": None, "src": "국경 봉쇄기 — 같은 기준 연간 숫자 미확인", "url": ""},
    {"y": 2021, "n": None, "src": "국경 봉쇄기 — 같은 기준 연간 숫자 미확인", "url": ""},
    {"y": 2022, "n": 41360, "src": "ENZ (2024.7)", "url": "https://enz.govt.nz/news-and-research/ed-news/69000-international-student-enrolments-in-2023"},
    {"y": 2023, "n": 69135, "src": "ENZ (2024.7)", "url": "https://enz.govt.nz/news-and-research/ed-news/69000-international-student-enrolments-in-2023"},
    {"y": 2024, "n": 83425, "src": "ENZ (2025.7)", "url": "https://www.enz.govt.nz/news-and-research/ed-news/new-zealand-international-education-enrolments-2024"},
    {"y": 2025, "n": 92580, "src": "ENZ (2026.5)", "url": "https://www.enz.govt.nz/news-and-research/ed-news/latest-data-shows-continued-growth-in-international-enrolments"},
]
# 올해 중간 집계(같은 기간 전년 대비)
STUDENTS_YTD = {"y": 2026, "label": "2026년 1~4월", "label_en": "Jan–Apr 2026", "n": 68780, "yoy": 8.0,
                "src": "ENZ (2026.5)", "url": "https://www.enz.govt.nz/news-and-research/ed-news/latest-data-shows-continued-growth-in-international-enrolments"}

# 부자(백만장자) 이동: 공식 통계가 없어 민간 추정(New World Wealth·Henley & Partners)과 INZ 투자이민(AIP) 공식 수치를 함께 둔다.
# 순유입 = 들어온 백만장자 − 나간 백만장자(1년에 6개월 이상 머문 사람, 유동 투자자산 100만 달러 이상). 나라별 '나간 사람' 수는 따로 공개되지 않는다.
# 뉴질랜드 숫자를 확인한 해만 넣고, 확인 못 한 해는 None.
WEALTH = {
    "net": [
        {"y": 2019, "n": 1400, "kind": "추정", "kind_en": "estimate", "src": "New World Wealth·AfrAsia Bank, Global Wealth Migration Review 2020", "url": "https://issuu.com/newworldwealth/docs/gwmr_2020"},
        {"y": 2020, "n": None, "kind": "", "kind_en": "", "src": "뉴질랜드 수치 미확인", "url": ""},
        {"y": 2021, "n": None, "kind": "", "kind_en": "", "src": "뉴질랜드 수치 미확인", "url": ""},
        {"y": 2022, "n": 800, "kind": "전망", "kind_en": "forecast", "src": "Henley Global Citizens Report 2022", "url": "https://www.henleyglobal.com/newsroom/press-releases/henley-global-citizens-report-june-2022-millionaires-on-the-move"},
        {"y": 2023, "n": 700, "kind": "전망", "kind_en": "forecast", "src": "Henley Private Wealth Migration Report 2023", "url": "https://www.henleyglobal.com/newsroom/press-releases/henley-private-wealth-migration-report-2023"},
        {"y": 2024, "n": None, "kind": "", "kind_en": "", "src": "뉴질랜드 수치 미확인", "url": ""},
        {"y": 2025, "n": 150, "kind": "잠정", "kind_en": "provisional", "src": "Henley Private Wealth Migration Report 2025", "url": "https://www.henleyglobal.com/newsroom/press-releases/henley-private-wealth-migration-report-2025"},
    ],
    "score": {"y": 2026, "rank": 2, "score": 75.8, "first": "싱가포르 79.5", "first_en": "Singapore 79.5",
              "src": "Henley Private Wealth Migration Report 2026", "url": "https://www.henleyglobal.com/newsroom/press-releases/henley-private-wealth-migration-report-2026"},
    "aip": {"since": "2025-04-01", "asof": "2026-03-16", "apps": 609, "people": 1948,
            "src": "INZ 투자자 비자(Active Investor Plus) 현황", "url": "https://www.immigration.govt.nz/about-us/media-centre/common-topics/investor-category",
            "invest_bn": 3.39, "invest_asof": "2026-02", "invest_src": "이민부 장관 발표 (2026.2)",
            "invest_url": "https://www.national.org.nz/news/20260216-hon-erica-stanford-active-investor-plus-delivers-3-billion"},
    "caveat_url": "https://taxjustice.net/wp-content/uploads/2025/06/The-millionaire-exodus-myth-A-critical-reconsideration-of-the-Henley-Partners-Private-Wealth-Migration-report-June2025.pdf",
}

VISA_KEYS = ["work", "student", "residence", "visitor", "citizen", "other"]


def _f(x) -> float | None:
    try:
        return float(str(x).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


# ── 발표 페이지 찾기 ──────────────────────────────────────────

REL_RE = re.compile(r'href="((?:https://www\.stats\.govt\.nz)?/information-releases/international-migration-([a-z]+)-(\d{4})/?)"', re.I)


def find_releases(src: str) -> list[tuple[str, str]]:
    """페이지 HTML → [(YYYY-MM, 절대 URL)] 최신순. 'International migration: <Month> <Year>' 발표만."""
    seen: dict[str, str] = {}
    for href, mon, yr in REL_RE.findall(src):
        mon = mon.lower()
        if mon not in MONTHS:
            continue
        key = f"{yr}-{MONTHS.index(mon) + 1:02d}"
        seen.setdefault(key, urljoin(BASE, href if href.endswith("/") else href + "/"))
    return sorted(seen.items(), reverse=True)


def guess_releases(now: datetime, n: int = 5) -> list[tuple[str, str]]:
    """목록 페이지를 못 읽을 때: 최근 몇 달의 발표 주소를 규칙대로 만든다(발표는 보통 두 달 뒤 중순)."""
    out = []
    y, m = now.year, now.month
    for _ in range(n + 1):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append((f"{y}-{m:02d}", f"{BASE}/information-releases/international-migration-{MONTHS[m - 1]}-{y}/"))
    return out


def find_data_links(src: str, page_url: str) -> list[str]:
    """발표 페이지 → CSV/ZIP 내려받기 링크(중복 제거, CSV 먼저)."""
    links = []
    src = src.replace("\\/", "/")  # JSON 안에 들어 있는 주소("\/assets\/…")도 찾기
    found = re.findall(r'href="([^"]+\.(?:csv|zip)(?:\?[^"]*)?)"', src, re.I)
    found += re.findall(r'((?:https://www\.stats\.govt\.nz)?/assets/[^"\'\s<>]+?\.(?:csv|zip))\b', src, re.I)
    for href in found:
        u = urljoin(page_url, html.unescape(href))
        if not any(x.split("?")[0] == u.split("?")[0] for x in links):
            links.append(u)
    return sorted(links, key=lambda u: (not u.lower().split("?")[0].endswith(".csv"), u))


def page_title(src: str) -> str:
    m = re.search(r"<title>([^<]+)</title>", src, re.I)
    return html.unescape(m.group(1)).split("|")[0].strip() if m else ""


def csv_texts(name: str, blob: bytes) -> list[tuple[str, str]]:
    """CSV 또는 ZIP → [(파일 이름, 텍스트)]."""
    if blob[:2] == b"PK":
        out = []
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for n in z.namelist():
                if n.lower().endswith(".csv"):
                    out.append((n, z.read(n).decode("utf-8-sig", "replace")))
        return out
    return [(name, blob.decode("utf-8-sig", "replace"))]


# ── CSV 해석 ─────────────────────────────────────────────────

def _col(cols: list[str], *keys: str) -> str | None:
    for k in keys:
        for c in cols:
            if c == k:
                return c
    for k in keys:
        for c in cols:
            if k in c:
                return c
    return None


def _is_total(v: str) -> bool:
    v = v.strip().lower()
    return v.startswith("total") or v in ("all", "all citizenships", "all visas", "all countries", "both sexes", "total all ages")


def _month(v: str) -> str | None:
    v = v.strip()
    m = re.match(r"^(\d{4})[-M/ ]?(\d{1,2})$", v) or re.match(r"^(\d{4})-(\d{2})-\d{2}", v)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = re.match(r"^([A-Za-z]{3,9})[- ](\d{4})$", v)  # 'Aug 2026', 'August-2026'
    if m:
        k = [i for i, n in enumerate(MONTHS) if n.startswith(m.group(1).lower()[:3])]
        if k:
            return f"{m.group(2)}-{k[0] + 1:02d}"
    return None


def visa_key(v: str) -> str:
    s = v.lower()
    if "student" in s or "study" in s:
        return "student"
    if "work" in s:
        return "work"
    if "resid" in s:
        return "residence"
    if "visit" in s:
        return "visitor"
    if "citizen" in s or "new zealand" in s or "australia" in s:
        return "citizen"
    return "other"


def direction_key(v: str) -> str | None:
    s = v.strip().lower()
    if s.startswith("arr"):
        return "arr"
    if s.startswith("dep"):
        return "dep"
    if s.startswith("net"):
        return "net"
    return None


def describe(text: str, limit: int = 25) -> str:
    """해석 실패 진단: 열 이름과 범주 열의 값 몇 개."""
    rd = csv.DictReader(io.StringIO(text))
    cols = rd.fieldnames or []
    vals: dict[str, set] = defaultdict(set)
    for i, r in enumerate(rd):
        for c in cols:
            if len(vals[c]) < limit:
                vals[c].add((r.get(c) or "")[:40])
        if i > 200000:
            break
    return "columns=" + json.dumps(cols) + "\n" + "\n".join(f"  {c}: {sorted(v)[:limit]}" for c, v in vals.items())


def parse_csv(text: str) -> dict | None:
    """Stats NZ 이민 CSV → {'months': {YYYY-MM: {...}}, 'provisional_from': YYYY-MM|None}. 맞는 열이 없으면 None.

    값: arr/dep/net(전체), nz_arr/nz_dep(뉴질랜드 시민), kr_arr/kr_dep(마지막 거주국이 한국), v_<비자>(전체 도착의 비자별)."""
    rd = csv.DictReader(io.StringIO(text))
    cols0 = rd.fieldnames or []
    low = {c: c.strip().lower().replace(" ", "_") for c in cols0}
    cols = list(low.values())
    c_per = _col(cols, "year_month", "month", "period", "time")
    c_dir = _col(cols, "direction")
    c_est = _col(cols, "estimate", "count", "value", "data_value")
    if not (c_per and c_dir and c_est):
        return None
    c_cit = _col(cols, "citizenship")
    c_visa = _col(cols, "visa")
    c_cty = _col(cols, "country_of_residence", "country", "residence")
    c_status = _col(cols, "status")
    c_rel = _col(cols, "month_of_release", "release")
    others = [c for c in cols if c not in {c_per, c_dir, c_est, c_cit, c_visa, c_cty, c_status, c_rel}
              and any(k in c for k in ("sex", "age", "passenger", "type"))]

    months: dict[str, dict] = defaultdict(dict)
    prov: set[str] = set()
    for r0 in rd:
        r = {low[k]: (v or "") for k, v in r0.items() if k in low}
        m = _month(r.get(c_per, ""))
        d = direction_key(r.get(c_dir, ""))
        v = _f(r.get(c_est))
        if not m or not d or v is None:
            continue
        # 나이·성별 같은 다른 범주는 '전체' 행만
        if any(r.get(c) and not _is_total(r[c]) and "long-term" not in r[c].lower() and "migrant" not in r[c].lower() for c in others):
            continue
        cty = r.get(c_cty, "") if c_cty else "TOTAL"
        cit = r.get(c_cit, "") if c_cit else "TOTAL"
        visa = r.get(c_visa, "") if c_visa else "TOTAL"
        cty_tot, cit_tot, visa_tot = _is_total(cty), _is_total(cit), _is_total(visa)
        slot = months[m]
        if c_status and "prov" in r.get(c_status, "").lower():
            prov.add(m)
        if not cty_tot:
            # 한국: 국적이 아니라 '마지막 거주국'(도착은 한국에서 온 사람, 출국은 한국으로 간 사람)
            if cit_tot and re.search(r"korea", cty, re.I) and not re.search(r"north|democratic", cty, re.I):
                if visa_tot:
                    slot["kr_" + d] = v
                elif d == "arr":
                    k = "kv_" + visa_key(visa)
                    slot[k] = slot.get(k, 0) + v
            continue
        if cit_tot and visa_tot:
            slot[d] = v
        elif visa_tot and re.fullmatch(r"\s*(nz|new zealand)( citizens?)?\s*", cit, re.I):
            slot["nz_" + d] = v
        elif cit_tot and not visa_tot and d == "arr":
            k = "v_" + visa_key(visa)
            slot[k] = slot.get(k, 0) + v
    months = {k: v for k, v in months.items() if "arr" in v or "net" in v}
    if not months:
        return None
    for v in months.values():
        if "net" not in v and "arr" in v and "dep" in v:
            v["net"] = v["arr"] - v["dep"]
    return {"months": dict(sorted(months.items())), "provisional_from": min(prov) if prov else None}


def merge_parsed(parts: list[dict]) -> dict | None:
    """파일 여러 개에서 나온 값을 월별로 합친다(먼저 나온 값 우선)."""
    parts = [p for p in parts if p]
    if not parts:
        return None
    months: dict[str, dict] = {}
    prov = None
    for p in parts:
        for m, v in p["months"].items():
            slot = months.setdefault(m, {})
            for k, x in v.items():
                slot.setdefault(k, x)
        prov = prov or p.get("provisional_from")
    return {"months": dict(sorted(months.items())), "provisional_from": prov}


# ── 집계 ─────────────────────────────────────────────────────

def _sum(rows: list[dict], k: str) -> float | None:
    vals = [r.get(k, 0 if r and k in VISA_KEYS else None) for r in rows]
    if not vals or any(v is None for v in vals):
        return None
    return float(sum(vals))


def _pct(a: float | None, b: float | None) -> float | None:
    if a is None or b in (None, 0):
        return None
    return round((a - b) / abs(b) * 100, 1)


def _i(v: float | None) -> int | None:
    return None if v is None else int(round(v))


def build(parsed: dict, release: dict) -> dict:
    ms = parsed["months"]
    keys = sorted(m for m in ms if int(m[:4]) >= FIRST_YEAR - 1)
    latest = keys[-1]
    ly, lm = int(latest[:4]), int(latest[5:])

    def row(m: str) -> dict:
        v = ms[m]
        r = {"m": m, "arr": _i(v.get("arr")), "dep": _i(v.get("dep")), "net": _i(v.get("net"))}
        for k in ("nz_arr", "nz_dep", "kr_arr", "kr_dep"):
            if k in v:
                r[k] = _i(v[k])
        if "nz_arr" in v and "nz_dep" in v:
            r["nz_net"] = _i(v["nz_arr"] - v["nz_dep"])
            if v.get("net") is not None:
                r["oth_net"] = _i(v["net"] - (v["nz_arr"] - v["nz_dep"]))
        if "kr_arr" in v and "kr_dep" in v:
            r["kr_net"] = _i(v["kr_arr"] - v["kr_dep"])
        vis = {k[2:]: _i(x) for k, x in v.items() if k.startswith("v_")}
        if vis:
            r["visa"] = vis
        kv = {k[3:]: _i(x) for k, x in v.items() if k.startswith("kv_")}
        if kv:
            r["kr_visa"] = kv
        return r

    rows = [row(m) for m in keys]
    by_m = {r["m"]: r for r in rows}
    fields = ["arr", "dep", "net", "nz_net", "oth_net", "kr_arr", "kr_net"]

    def agg(sel: list[dict]) -> dict:
        out: dict = {}
        for f in fields:
            out[f] = _i(_sum(sel, f))
        for key in ("visa", "kr_visa"):
            vs = {k: _i(_sum([r.get(key, {}) for r in sel], k)) for k in VISA_KEYS}
            out[key] = {k: v for k, v in vs.items() if v}
        return {k: v for k, v in out.items() if v not in (None, {})}

    # 연도별(1~12월). 올해처럼 덜 찬 해는 months 로 표시하고 전년 같은 기간도 함께.
    annual = []
    for y in range(FIRST_YEAR, ly + 1):
        sel = [by_m[f"{y}-{k:02d}"] for k in range(1, 13) if f"{y}-{k:02d}" in by_m]
        if not sel:
            continue
        a = {"y": y, "months": len(sel), **agg(sel)}
        if len(sel) < 12:
            prev = [by_m[f"{y - 1}-{k:02d}"] for k in range(1, len(sel) + 1) if f"{y - 1}-{k:02d}" in by_m]
            if len(prev) == len(sel):
                a["prev_same"] = agg(prev)
        annual.append(a)

    # 최근 12개월 누적(매달): 추세선
    roll = []
    for i in range(11, len(rows)):
        sel = rows[i - 11:i + 1]
        r = {"m": rows[i]["m"], **{k: v for k, v in agg(sel).items()}}
        if int(r["m"][:4]) >= FIRST_YEAR:
            roll.append(r)

    def trend(key: str, sub: str | None = None) -> dict | None:
        def g(r):
            return (r.get("visa") or {}).get(sub) if sub else r.get(key)
        if len(roll) < 13 or g(roll[-1]) is None:
            return None
        now, p3, p12 = g(roll[-1]), g(roll[-4]), g(roll[-13])
        d3 = None if p3 is None else now - p3
        # 3개월 사이 변화가 기준값의 1% 미만이면 '보합'. 순유입처럼 0 근처를 오가는 값은 도착 규모를 기준으로.
        base = abs(roll[-1].get("arr") or now) if key.endswith("net") else abs(now)
        state = "flat" if d3 is None or abs(d3) < max(base, 1) * 0.01 else ("up" if d3 > 0 else "down")
        return {"now": now, "prev3": p3, "prev12": p12, "chg3": d3, "yoy": None if p12 is None else now - p12,
                "yoy_pct": _pct(now, p12), "state": state}

    trends = {k: t for k, t in {
        "net": trend("net"), "arr": trend("arr"), "dep": trend("dep"),
        "student": trend("visa", "student"), "work": trend("visa", "work"),
        "nz_net": trend("nz_net"), "oth_net": trend("oth_net"), "kr_arr": trend("kr_arr"),
    }.items() if t}

    peak = max(roll, key=lambda r: r.get("net", -1e18)) if roll else None
    return {
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "latest": latest,
        "latest_label": f"{ly}년 {lm}월",
        "provisional_from": parsed.get("provisional_from"),
        "release": release,
        "annual": annual,
        "roll": roll[-121:],
        "monthly": rows[-36:],
        "trend": trends,
        "peak_net": {"m": peak["m"], "net": peak.get("net")} if peak else None,
        "students": {"enrol": STUDENTS, "ytd": STUDENTS_YTD},
        "wealth": WEALTH,
        "notes": [
            "이민자 = 12/16 규칙의 장기 이주자(16개월 중 12개월 이상 머물거나 떠난 사람). 최근 16개월은 잠정치라 다음 발표에서 고쳐질 수 있어요.",
            "비자별 도착은 입국 당시 비자 기준이에요. '유학 비자 도착'은 장기 체류 유학생만 세고, 교육기관 등록 유학생 수(아래)와는 기준이 달라요.",
            "'한국에서 온 이주자'는 국적이 아니라 마지막 거주국이 한국인 장기 도착자예요(나라별 자료는 도착만 있어요).",
            "등록 유학생 수는 학교·대학·폴리텍·사립 교육기관·어학원을 합친 연간 숫자예요(ENZ·교육부 발표).",
        ],
        "sources": [
            {"label": "Stats NZ International migration", "url": release.get("url") or f"{BASE}/topics/migration"},
            {"label": "ENZ 유학생 등록 통계", "url": STUDENTS_YTD["url"]},
        ],
    }


def validate(d: dict) -> list[str]:
    err = []
    if not d.get("annual"):
        err.append("annual 없음")
    if len(d.get("roll", [])) < 24:
        err.append("12개월 누적이 24개월 미만")
    last = (d.get("roll") or [{}])[-1]
    if not (5_000 <= (last.get("arr") or 0) <= 400_000):
        err.append(f"최근 12개월 도착 {last.get('arr')} 이 범위 밖")
    return err


# ── 받기 ─────────────────────────────────────────────────────

def fetch(raw_dir: Path) -> dict:
    import httpx

    raw_dir.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=90, headers={"User-Agent": UA}, follow_redirects=True) as c:
        rels: list[tuple[str, str]] = []
        for u in INDEX_PAGES:
            try:
                r = c.get(u)
                r.raise_for_status()
                rels += find_releases(r.text)
            except Exception as e:  # noqa: BLE001
                print(f"warn: index {u} {type(e).__name__} {e}"[:200], file=sys.stderr)
        rels = sorted(dict(rels).items(), reverse=True) or guess_releases(datetime.now(timezone.utc))
        print("releases:", [k for k, _ in rels[:4]], file=sys.stderr)
        for key, url in rels[:4]:
            try:
                r = c.get(url)
                if r.status_code != 200:
                    print(f"skip {url} {r.status_code}", file=sys.stderr)
                    continue
                links = find_data_links(r.text, url)
                print(f"{url}: {len(links)} files", *links, sep="\n  ", file=sys.stderr)
                if not links:
                    hrefs = re.findall(r'href=["\']([^"\']+)["\']', r.text)
                    cand = [x for x in hrefs if re.search(r"asset|download|csv|xls|zip|explore|data", x, re.I)]
                    print("  no csv/zip; candidate links:", *cand[:40], sep="\n    ", file=sys.stderr)
                    print(f"  page {len(r.text)} chars, title={page_title(r.text)!r}, csv-mentions={len(re.findall('csv', r.text, re.I))}", file=sys.stderr)
                    for mm in list(re.finditer(r"(?i)csv|download", r.text))[:6]:
                        print("   …" + r.text[max(0, mm.start() - 160):mm.start() + 80].replace("\n", " ") + "…", file=sys.stderr)
                    if len(r.text) < 3000:
                        print(r.text[:1500], file=sys.stderr)
                    continue
                files = []
                for i, lk in enumerate(links[:6]):
                    x = c.get(lk)
                    x.raise_for_status()
                    name = lk.split("?")[0].rsplit("/", 1)[-1]
                    (raw_dir / name).write_bytes(x.content)
                    files.append(name)
                meta = {"month": key, "url": url, "title": page_title(r.text), "files": files, "links": links[:6]}
                (raw_dir / "release.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
                return meta
            except Exception as e:  # noqa: BLE001
                print(f"warn: release {url} {type(e).__name__} {e}"[:200], file=sys.stderr)
    raise SystemExit("Stats NZ 발표 파일을 받지 못함")


def from_raw(raw_dir: Path) -> tuple[dict | None, dict]:
    meta = json.loads((raw_dir / "release.json").read_text())
    parts = []
    for name in meta["files"]:
        for n, text in csv_texts(name, (raw_dir / name).read_bytes()):
            p = parse_csv(text)
            print(f"{n}: {'ok ' + str(len(p['months'])) + ' months' if p else 'no match'}", file=sys.stderr)
            if p is None or not any("arr" in v for v in p["months"].values()):
                print(describe(text, 60)[:6000], file=sys.stderr)
            parts.append(p)
    release = {"month": meta["month"], "url": meta["url"], "title": meta.get("title", "")}
    return merge_parsed(parts), release


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, help="받아 둔 파일 폴더(없으면 새로 받음)")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    raw_dir = a.raw or (ROOT / ".cache/migration")
    if not a.raw:
        fetch(raw_dir)
    parsed, release = from_raw(raw_dir)
    if not parsed:
        print("error: CSV 해석 실패 — 위 열 목록을 보고 parse_csv 를 고치세요", file=sys.stderr)
        return 1
    data = build(parsed, release)
    errs = validate(data)
    if errs:
        print("error: " + "; ".join(errs), file=sys.stderr)
        return 1
    a.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    t = data["trend"].get("net", {})
    print(f"ok: latest {data['latest']} · 12개월 순유입 {t.get('now')} ({t.get('state')}) · annual {len(data['annual'])}y", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
