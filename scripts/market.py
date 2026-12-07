"""채용 레이더 '시장 지형' 데이터: MBIE Jobs Online(정부 온라인 공고 지수) + SEEK(지원자 수·광고 연봉 지수) → web/public/data/market.json (AI 없음).

- 구인 온도(heat): 최근 4분기 평균 공고 지수 ÷ 2017~2019 평균(같은 직군·지역) — 계절 효과를 없애려고 4분기 평균을 씀.
- 1·3·10년 변화: MBIE 'Quarterly AVI growth charts' 원본 값 그대로.
- 세부 직종 250개: MBIE 'Detailed occupational data'의 1년 변화(전국).
- 경쟁 온도: SEEK 지원자 수/공고 지수(지역별만 공개, 직군별 없음), 광고 연봉 지수(산업별).
- 직군과 산업을 교차한 공식 표는 없으므로 만들지 않음.
사용: python scripts/market.py [--raw DIR]  (--raw 를 주면 내려받지 않고 DIR 의 파일을 읽음 — 테스트용)
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import math
import re
import sys
from pathlib import Path

PAGE = "https://www.mbie.govt.nz/business-and-employment/employment-and-skills/labour-market-reports-data-and-analysis/jobs-online"
SEEK_PAGE = "https://nz.seek.com/about/news/article/employment-and-salary-data"
OUT = Path("web/public/data/market.json")
GL = Path("web/public/data/pathways.json")
UA = {"User-Agent": "DailyBrief-JobMarket/1.0 (personal job-search dashboard; monthly download of public data)"}

# MBIE 파일 이름(링크 문구)으로 찾기
FILES = {
    "detail": r"Detailed occupational data",
    "ind": r"Vacancies by industry",
    "occ": r"Vacancies by occupation",
    "sk": r"Vacancies by skills\b",
    "growth": r"AVI growth charts",
    "monthly": r"Monthly Unadjusted Series",
}
REG = [("nz", "전국"), ("akl", "오클랜드"), ("wlg", "웰링턴"), ("can", "캔터베리"), ("wai", "와이카토"), ("bop", "베이오브플렌티"),
       ("otg", "오타고·사우스랜드"), ("mwt", "마나와투·타라나키"), ("gis", "기즈번·호크스베이"), ("nld", "노스랜드"), ("mrl", "넬슨·말버러·웨스트코스트")]
XLSX_REG = {"AKL": "akl", "BOP": "bop", "Cant": "can", "GIS": "gis", "MRL": "mrl", "MWT": "mwt", "NLD": "nld", "OTG": "otg", "WAI": "wai", "WLG": "wlg"}
# (차원, 코드, 엑셀 이름, 월간 CSV 열(전국), 한국어, 영어)
GROUPS = {
    "occ": [("mgr", "Managers", "Managers", "관리자", "Managers"),
            ("pro", "Professionals", "Professionals", "전문직", "Professionals"),
            ("ttw", "Trades and Technical", "Technicians and Trades Workers", "기술·기능직", "Technicians & trades"),
            ("com", "Community Services", "Community and Personal Service Workers", "돌봄·대인 서비스", "Community & personal service"),
            ("cla", "Clerical_Admin", "Clerical and Administrative Workers", "사무·행정", "Clerical & admin"),
            ("sla", "Sales", "Sales Workers", "판매직", "Sales workers"),
            ("mac", "Machinery_Drivers", "Machinery Operators and Drivers", "기계조작·운전", "Machinery operators & drivers"),
            ("lab", "Labourers", "Labourers", "단순노무", "Labourers")],
    "ind": [("acc", "Accounting", "Business services", "회계·비즈니스 서비스", "Accounting & business services"),
            ("it", "IT", "IT", "IT", "IT"),
            ("con", "Construction", "Construction", "건설", "Construction"),
            ("mnf", "Manufacturing", "Manufacturing", "제조", "Manufacturing"),
            ("hea", "Health", "Health care", "보건의료", "Health"),
            ("edu", "Education", "Education", "교육", "Education"),
            ("hos", "Hospitality", "Hospitality", "숙박·외식·관광", "Hospitality & tourism"),
            ("sal", "Sales", "Sales", "영업·유통", "Sales & retail"),
            ("pri", "Primary", "Primary", "1차산업(농림어업·광업)", "Primary industries"),
            ("oth", "Other", "Other", "기타", "Other")],
    "sk": [("hs", "Highly Skilled", "Highly-Skilled", "1단계 · 학사 이상", "Level 1 · bachelor or higher"),
           ("s", "Skilled", "Skilled", "2단계 · 디플로마·전문학사", "Level 2 · diploma / associate degree"),
           ("ss", "Semi-skilled", "Semi-Skilled", "3단계 · 레벨4 자격·숙련 기능", "Level 3 · NZQF level 4 / trade"),
           ("ls", "Low skilled", "Low-Skilled", "4단계 · 레벨2~3 자격", "Level 4 · NZQF level 2–3"),
           ("us", "Unskilled", "Unskilled", "5단계 · 고졸 이하", "Level 5 · secondary school")],
}
DIM_KO = {"occ": "직군", "ind": "산업", "sk": "숙련도(학력)"}
SKILL_NOTE = "ANZSCO 숙련도: 1단계 학사 이상(또는 경력 5년), 2단계 디플로마·전문학사(또는 3년), 3단계 NZQF 레벨4·숙련 기능(또는 3년), 4단계 레벨2~3 자격(또는 1년), 5단계 레벨1·고졸 이하."
# SEEK 광고 연봉 지수의 분류 → MBIE 산업
SEEK_IND = {"acc": ["Accounting", "Banking & Financial Services"], "it": ["Information & Communication Technology"], "con": ["Construction"],
            "mnf": ["Manufacturing, Transport & Logistics"], "hea": ["Healthcare & Medical"], "edu": ["Education & Training"],
            "hos": ["Hospitality & Tourism"], "sal": ["Sales", "Retail & Consumer Products"], "pri": ["Mining, Resources & Energy"]}
SEEK_REG = {"Total": "nz", "Auckland": "akl", "Wellington": "wlg", "Canterbury": "can"}
BASE_YEARS = (2017, 2018, 2019)


# ---------- 파일 받기 ----------
def _client():
    import httpx
    return httpx.Client(timeout=90, follow_redirects=True, headers=UA)


def fetch_all(raw: Path | None) -> dict:
    """{key: bytes}. raw 디렉터리가 있으면 거기서 이름으로 찾음."""
    out = {}
    if raw:
        names = {p.name: p for p in raw.iterdir()}
        pick = {"detail": "detailed-occupational", "ind": "vacancies-by-industry", "occ": "vacancies-by-occupation",
                "sk": "vacancies-by-skills-", "growth": "avi-growth", "monthly": "jol-monthly"}
        for k, frag in pick.items():
            hit = [p for n, p in names.items() if frag in n]
            if hit:
                out[k] = hit[0].read_bytes()
        for n, p in names.items():
            if n.startswith("seek-"):
                out.setdefault("seek_files", []).append(p.read_bytes())
        out["mbie_links"] = {}
        return out
    import httpx
    c = _client()
    html = c.get(PAGE).text
    links = {}
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        label = re.sub(r"<[^>]+>|\s+", " ", m.group(2)).strip()
        for k, pat in FILES.items():
            if k not in links and re.search(pat, label, re.I) and not re.search(r"(?i)pdf", label):
                links[k] = (str(httpx.URL(PAGE).join(m.group(1))), label)
    for k, (u, _) in links.items():
        r = c.get(u)
        r.raise_for_status()
        out[k] = r.content
    out["mbie_links"] = {k: {"url": u, "label": l} for k, (u, l) in links.items()}
    try:
        sp = c.get(SEEK_PAGE).text
        for u in dict.fromkeys(m.group(1) for m in re.finditer(r'href="(https://[^"]*graphassets\.com/[^"]+)"', sp) if "resize=" not in m.group(1)):
            b = c.get(u).content
            if b[:2] == b"PK":
                out.setdefault("seek_files", []).append(b)
    except Exception as e:  # SEEK 는 보조 자료라 실패해도 진행
        out["seek_error"] = str(e)[:200]
    return out


# ---------- 파싱 ----------
def _d(s: str) -> dt.date:
    d, m, y = s.split("/")
    return dt.date(int(y), int(m), int(d))


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def parse_xlsx_series(b: bytes) -> dict:
    """그룹 × 지역 분기 지수 → {(그룹 엑셀 이름, 지역코드): [(date, value)]}"""
    import openpyxl
    ws = openpyxl.load_workbook(io.BytesIO(b), data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    hi = next(i for i, r in enumerate(rows) if r and r[0] == "Date")
    grp_row, reg_row = rows[hi], rows[hi + 1]
    cols, cur = {}, None
    for j in range(1, len(grp_row)):
        g = grp_row[j]
        if isinstance(g, str) and g.strip():
            cur = g.strip()
        r = reg_row[j] if j < len(reg_row) else None
        if cur and isinstance(r, str) and r.strip() in XLSX_REG:
            cols[j] = (cur, XLSX_REG[r.strip()])
    out = {k: [] for k in cols.values()}
    for r in rows[hi + 2:]:
        if not isinstance(r[0], (dt.date, dt.datetime)):
            continue
        d = r[0].date() if isinstance(r[0], dt.datetime) else r[0]
        for j, k in cols.items():
            v = _num(r[j]) if j < len(r) else None
            if v is not None:
                out[k].append((d, v))
    return out


def parse_monthly(b: bytes) -> dict:
    """월간 전국 지수 → 분기(3·6·9·12월 끝 3개월 평균) {열 이름: [(분기말 date, value)]}"""
    rd = list(csv.DictReader(io.StringIO(b.decode("utf-8-sig"))))
    cols = [c for c in rd[0].keys() if c not in ("ACTUAL_DATE", "ANNUAL_CHANGE")]
    q: dict = {c: {} for c in cols}
    for r in rd:
        d = _d(r["ACTUAL_DATE"])
        qe = dt.date(d.year, ((d.month - 1) // 3 + 1) * 3, 1)
        for c in cols:
            v = _num(r[c])
            if v is not None:
                q[c].setdefault(qe, []).append(v)
    return {c: sorted((k, sum(v) / len(v)) for k, v in m.items() if len(v) == 3) for c, m in q.items()}


def parse_growth(b: bytes) -> dict:
    """{(dim, code, region): {"y1":..,"y3":..,"y10":..}}, 기준 분기"""
    rd = list(csv.DictReader(io.StringIO(b.decode("utf-8-sig"))))
    key = {"Annual change": "y1", "Three year change": "y3", "Ten year change": "y10"}
    out, qtr = {}, None
    for r in rd:
        if r["grp1"] not in ("occ", "ind", "sk", "reg") or r["grp3"] not in key:
            continue
        v = _num(r["growth"])
        if v is None:
            continue
        qtr = r["qtr"]
        if r["grp1"] == "reg":
            k = ("reg", r["grp2"], "nz")
        else:
            k = (r["grp1"], r["grp2"], r["grp4"])
        out.setdefault(k, {})[key[r["grp3"]]] = round(v, 4)
    return {"cells": out, "qtr": _d(qtr).isoformat()[:7] if qtr else None}


def parse_detail(b: bytes) -> dict:
    rd = list(csv.DictReader(io.StringIO(b.decode("utf-8-sig"))))
    by: dict = {}
    for r in rd:
        v = _num(r["ANNUAL_PERCENTAGE_CHANGE"])
        if v is None:
            continue
        by.setdefault(r["ANZSCO_CODE"], {"title": r["ANZSCO_TITLE"].strip(), "s": []})["s"].append((_d(r["ACTUAL_DATE"]), v))
    last = max(d for x in by.values() for d, _ in x["s"])
    out = []
    for code, x in by.items():
        s = sorted(x["s"])
        if s[-1][0] != last:
            continue
        out.append({"code": code, "title": x["title"], "y1": round(s[-1][1] / 100, 4),
                    "hist": [round(v / 100, 4) for _, v in s[-8:]]})
    out.sort(key=lambda r: r["code"])
    return {"qtr": last.isoformat()[:7], "items": out}


def parse_seek(files: list[bytes]) -> dict:
    import openpyxl
    res = {}
    for b in files:
        wb = openpyxl.load_workbook(io.BytesIO(b), data_only=True)
        names = [ws.title for ws in wb.worksheets]
        if "SEEK Applications per Ad Index" in names:
            for sheet, pre in (("SEEK Applications per Ad Index", "apps"), ("SEEK Job Ad Index", "ads")):
                rows = list(wb[sheet].iter_rows(values_only=True))
                h = list(rows[0])
                ix = {c: h.index(c) for c in h if c}
                tcol = [c for c in h if c and c.endswith("_TREND_INDEX")][0]
                pcp = [c for c in h if c and c.endswith("_TREND_GROWTH_PCP")][0]
                for r in rows[1:]:
                    reg = SEEK_REG.get(r[ix["STATE"]])
                    v = _num(r[ix[tcol]])
                    if not reg or v is None or not isinstance(r[0], (dt.date, dt.datetime)):
                        continue
                    res.setdefault(pre, {}).setdefault(reg, []).append((r[0].date().isoformat()[:7], round(v, 1), _num(r[ix[pcp]])))
        else:
            ws = wb.worksheets[0]
            rows = list(ws.iter_rows(values_only=True))
            h = [str(c or "") for c in rows[0]]
            if "CLASSIFICATION" not in h:
                continue
            ix = {c: i for i, c in enumerate(h)}
            for r in rows[1:]:
                if r[ix["STATE"]] != "Total" or not isinstance(r[0], (dt.date, dt.datetime)):
                    continue
                res.setdefault("salary", {}).setdefault(r[ix["CLASSIFICATION"]], []).append(
                    (r[0].date().isoformat()[:7], _num(r[ix["SALARY_TREND_GROWTH_PCP"]])))
    return res


# ---------- 계산 ----------
def heat(series: list) -> float | None:
    """최근 4분기 평균 ÷ 2017~2019 평균"""
    s = [(d, v) for d, v in series if v is not None]
    if len(s) < 8:
        return None
    base = [v for d, v in s if d.year in BASE_YEARS]
    if len(base) < 8:
        return None
    recent = [v for _, v in s[-4:]]
    b = sum(base) / len(base)
    return round(sum(recent) / len(recent) / b, 3) if b > 0 else None


def raw_z(h: float | None, y1: float | None) -> float | None:
    """평소 대비 수준(70%) + 1년 변화(30%), 로그 척도"""
    if h is None:
        return None
    return 0.7 * math.log(max(h, 0.05)) + 0.3 * math.log(max(1 + (y1 or 0), 0.05))


def to_score(z: float | None, mid: float) -> int | None:
    """0~100: 50 = 지금 시장(같은 기준의 모든 칸) 중간. 평소보다 공고가 적어도 상대적으로 나은 곳을 가려내려는 값."""
    if z is None:
        return None
    return int(max(3, min(97, round(50 + 100 * (z - mid)))))


def rebased(series: list, n: int = 40) -> list:
    base = [v for d, v in series if d.year in BASE_YEARS]
    if not base:
        return []
    b = sum(base) / len(base)
    return [[d.isoformat()[:7], round(v / b * 100, 1)] for d, v in series[-n:]]


STOP = {"and", "or", "the", "of", "nec", "general", "&"}


def _norm(w: str) -> str:
    for suf in ("ing", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _words(s: str) -> set:
    return {_norm(w) for w in re.findall(r"[a-z][a-z-]*", s.lower()) if w not in STOP and len(w) > 2}


def gl_match(items: list, roles: list) -> None:
    """Green List 직종 이름의 핵심 단어가 모두 ANZSCO 세부 직종 이름에 있으면 연결(보수적: 누락은 있어도 엉뚱한 연결은 줄임).
    기술자·제도사 직종에는 'technician' 이 들어간 Green List 직종만, 기능직(trades)에는 엔지니어를 연결하지 않음."""
    for it in items:
        t = _words(it["title"])
        tl = it["title"].lower()
        hits = []
        for r in roles:
            rw = _words(r)
            if not rw or not rw <= t:
                continue
            rl = r.lower()
            if ("technician" in tl or "draftsperson" in tl) and "technician" not in rl:
                continue
            if "trades" in tl and "engineer" in rl:
                continue
            hits.append(r)
        if hits:
            it["gl"] = hits[:6]


def build(raw: Path | None = None, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    f = fetch_all(raw)
    missing = [k for k in FILES if k not in f]
    if missing:
        raise SystemExit(f"market: MBIE file(s) not found: {missing}")
    gr = parse_growth(f["growth"])
    mon = parse_monthly(f["monthly"])
    xl = {d: parse_xlsx_series(f[d]) for d in ("occ", "ind", "sk")}
    det = parse_detail(f["detail"])
    seek = parse_seek(f.get("seek_files", []))
    dims = {}
    for dim, groups in GROUPS.items():
        rows = []
        for code, xname, mcol, ko, en in groups:
            cells, trend = {}, {}
            for reg, _ in REG:
                s = mon.get(mcol, []) if reg == "nz" else xl[dim].get((xname, reg), [])
                h = heat(s)
                g = gr["cells"].get((dim, code, reg), {})
                if h is None and not g:
                    continue
                cells[reg] = {"heat": h, "z": raw_z(h, g.get("y1")), **g}
                if reg in ("nz", "akl"):
                    trend[reg] = rebased(s)
            rows.append({"id": code, "ko": ko, "en": en, "cells": cells, "trend": trend})
        zs = sorted(c["z"] for r in rows for c in r["cells"].values() if c.get("z") is not None)
        mid = zs[len(zs) // 2] if zs else 0.0
        for r in rows:
            for c in r["cells"].values():
                c["score"] = to_score(c.pop("z"), mid)
        dims[dim] = {"ko": DIM_KO[dim], "rows": rows}
    # 산업별 광고 연봉 1년 변화(SEEK, 전국)
    sal = seek.get("salary", {})
    for r in dims["ind"]["rows"]:
        vals = [(sal[c][-1][0], sal[c][-1][1]) for c in SEEK_IND.get(r["id"], []) if sal.get(c) and sal[c][-1][1] is not None]
        if vals:
            r["salary"] = {"y1": round(sum(v for _, v in vals) / len(vals), 4), "asof": max(d for d, _ in vals), "seek": SEEK_IND[r["id"]]}
    market = {}
    for reg, col in (("nz", "TOTALS"), ("akl", "Auckland"), ("wlg", "Wellington"), ("can", "Canterbury")):
        s_ = mon.get(col, [])
        g = gr["cells"].get(("reg", reg, "nz"), {}) if reg != "nz" else {}
        if s_:
            market[reg] = {"heat": heat(s_), "trend": rebased(s_), **g}
    comp = {}
    for reg in ("nz", "akl", "wlg", "can"):
        a = [x for x in seek.get("apps", {}).get(reg, []) if x[1] is not None]
        ads = [x for x in seek.get("ads", {}).get(reg, []) if x[1] is not None]
        if a:
            comp[reg] = {"apps": a[-1][1], "apps_y1": a[-1][2], "apps_asof": a[-1][0],
                         "apps_hist": [[d, v] for d, v, _ in a[-36:]],
                         "ads": ads[-1][1] if ads else None, "ads_y1": ads[-1][2] if ads else None, "ads_asof": ads[-1][0] if ads else None,
                         "ads_hist": [[d, v] for d, v, _ in ads[-36:]]}
    roles = []
    if GL.exists():
        try:
            roles = json.loads(GL.read_text()).get("roles") or []
        except Exception:
            roles = []
    gl_match(det["items"], roles)
    return {
        "updated": today.isoformat(),
        "quarter": gr["qtr"],
        "regions": [{"id": k, "ko": v} for k, v in REG],
        "dims": dims,
        "detail": det,
        "market": market,
        "competition": comp,
        "notes": {
            "heat": "구인 온도 = 최근 4분기 평균 공고 지수 ÷ 2017~2019년 평균(같은 직군·지역). 1.00이 평소 수준, 0.70이면 평소보다 공고가 30% 적음.",
            "score": "칸 색(0~100)은 지금 시장 안에서의 상대 위치: 50 = 같은 기준(직군·산업·숙련도) 모든 칸의 중간. 평소 대비 수준 70% + 1년 변화 30%. 지원자 수(경쟁)는 직군별 공식 자료가 없어 넣지 않음.",
            "skill": SKILL_NOTE,
            "index": "Jobs Online은 SEEK·Trade Me Jobs·Education Gazette·Kiwi Health Jobs 공고로 만든 지수이며 실제 공고 수가 아님. 원본은 조정 전(unadjusted) 분기 값.",
            "seek": "SEEK 지원자 수/공고 지수는 2016년 평균 = 100, 추세값. 직군·산업별 경쟁 자료는 공개되지 않아 지역별만 표시.",
            "gl": "Green List 연결은 직종 이름이 겹치는 것만 자동으로 묶은 것(누락 있을 수 있음). 실제 해당 여부는 INZ 원문 확인 필요.",
        },
        "sources": [
            {"label": "MBIE Jobs Online", "url": PAGE},
            {"label": "SEEK NZ Employment & Salary data", "url": SEEK_PAGE},
            {"label": "INZ Green List (Daily Brief pathways.json)", "url": "https://www.immigration.govt.nz/work/requirements-for-work-visas/green-list-occupations-qualifications-and-skills/"},
        ],
        "files": f.get("mbie_links", {}),
        "warnings": ([f"SEEK: {f['seek_error']}"] if f.get("seek_error") else []) + ([] if comp else ["SEEK 경쟁 자료 없음"]),
    }


def validate(d: dict) -> list[str]:
    errs = []
    for dim in ("occ", "ind", "sk"):
        rows = d["dims"][dim]["rows"]
        if len(rows) != len(GROUPS[dim]):
            errs.append(f"{dim}: rows {len(rows)}")
        if sum(1 for r in rows if r["cells"].get("akl", {}).get("score") is not None) < len(rows) - 1:
            errs.append(f"{dim}: Auckland scores missing")
    if len(d["detail"]["items"]) < 150:
        errs.append(f"detail: only {len(d['detail']['items'])} occupations")
    return errs


def main(argv: list[str]) -> int:
    raw = Path(argv[argv.index("--raw") + 1]) if "--raw" in argv else None
    d = build(raw)
    errs = validate(d)
    if errs:
        print("market: validation failed:", errs, file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(OUT.read_text()) if OUT.exists() else None
    if old and {k: v for k, v in old.items() if k != "updated"} == {k: v for k, v in d.items() if k != "updated"}:
        print("market: no change")
        return 0
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
    print(f"market: {d['quarter']} · {OUT.stat().st_size // 1024} KB · detail {len(d['detail']['items'])} · warnings {d['warnings']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
