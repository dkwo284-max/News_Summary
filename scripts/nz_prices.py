"""뉴질랜드 시·구별 집값 지수 (정부 주택가격지수 HPI — MCERT, 옛 주택도시개발부 HUD 자료).

뉴질랜드 탭 '집값·호주' 칩의 집값 지도와 가격대별 표용. 같은 자료의 공개 엑셀(Property and Sales data download)을 받아
전국·지역·시군(Territorial Authority)·오클랜드 로컬보드의 3개월 묶음 지수로 고점 대비·1년·3개월 변화와 '언제 가격'을 낸다.

- 엑셀에는 'Monthly' 와 '3-Month rolling' 두 계열이 섞여 있다. 3개월 묶음만 쓴다(작은 시군은 한 달 값이 거의 비어 있음).
- 발표할 때마다 1980년부터 전체를 다시 계산하므로 지난 파일과 이어 붙이거나 빼지 않고 새 파일로 통째로 바꾼다.
- 중간 매매가는 최근 12개월 묶음(작은 시군도 나옴).
- 사이트가 자동 접속을 막거나 새 파일이 없으면 지난 파일을 그대로 둔다(화면에 자료 달이 나옴). 막힌 것을 돌아가지 않는다.
- 발표 기관 안내: 일반 정보용이며 투자·감정 등 결정의 근거로 쓰지 말 것. 이용 조건 CC BY 4.0 (기관 저작권 안내 기준).

출력: web/public/data/nz-prices.json
"""
from __future__ import annotations

import io
import json
import re
import sys
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urljoin

from price_when import when

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "data" / "nz-prices.json"
PAGE = "https://www.hud.govt.nz/stats-and-insights/property-and-sales-statistics/about-the-dashboard"
UA = {"User-Agent": "open-data-reader/1.0"}   # 바깥 사이트에는 앱 이름을 보내지 않음
ROLL, YEAR = "3-month rolling", "12-month rolling"
TYPES = {"national": "nz", "region": "rg", "territorial authority": "ta", "auckland local board": "lb"}
FIRST = "201501"       # 그래프에 싣는 첫 달 ('언제 가격'은 1980년부터 전부 봄)
N_TIERS = 8            # 가격대별 표에 보이는 달 수
TIER_AREAS = [("nz", "전국"), ("rg:auckland", "오클랜드"), ("rg:wellington", "웰링턴"), ("ta:christchurchcity", "크라이스트처치"), ("rg:waikato", "와이카토")]


def nk(s: str) -> str:
    """이름 맞추기용 열쇠: 긴소리 표시·띄어쓰기·기호를 없앤 영문 소문자. 지도 모양 파일(nz-shapes.json)도 같은 열쇠를 쓴다."""
    k = re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower())
    return {"wanganuidistrict": "whanganuidistrict", "auckland": "aucklandcity"}.get(k, k)


def area_key(kind: str, name: str) -> str | None:
    t = TYPES.get(" ".join((kind or "").lower().split()))
    if t == "nz":
        return "nz"
    if t is None or not name:
        return None
    k = nk(name)
    return f"{t}:{'auckland' if t == 'rg' and k == 'aucklandcity' else k}"


def period(v) -> str | None:
    """2026-05-01(날짜) · '2026-05' · 'May 2026' · 202605 → '202605'."""
    if isinstance(v, (datetime, date)):
        return f"{v.year}{v.month:02d}"
    s = str(v or "").strip()
    if m := re.match(r"^(19|20)(\d\d)[-/]?(0[1-9]|1[0-2])\b", s) or re.match(r"^(19|20)(\d\d)(0[1-9]|1[0-2])$", s):
        return f"{m[1]}{m[2]}{m[3]}"
    for f in ("%b %Y", "%B %Y", "%b-%y", "%d/%m/%Y"):
        try:
            d = datetime.strptime(s, f)
            return f"{d.year}{d.month:02d}"
        except ValueError:
            pass
    return None


def num(v) -> float | None:
    try:
        x = float(str(v).replace(",", "").replace("$", ""))
        return x if x == x and x > 0 else None
    except (TypeError, ValueError):
        return None


# ── 엑셀 읽기 ─────────────────────────────────────────────

WANT = {   # 칸 이름 → 머리글이 이 낱말을 모두 담고, 뒤 낱말은 담지 않음
    "stat": (("stat",), ()), "type": (("area", "type"), ()), "area": (("area",), ("type", "code", "id")), "period": (("period",), ()),
    "q": (("quartile",), ("lower", "upper", "price")), "hpi": (("hpi",), ("change", "annual", "used")), "index": (("index",), ("change", "annual")),
    "sales": (("sales",), ("used", "median")), "used": (("used",), ()), "med": (("median",), ("change",)), "lq": (("lower",), ()), "uq": (("upper",), ()),
}


def columns(row) -> dict[str, int]:
    """머리글 줄 → {칸: 자리}. 필요한 칸이 없으면 빈 것."""
    names = [re.sub(r"[^a-z0-9]+", " ", str(c or "").lower()).strip() for c in row]
    out = {}
    for k, (inc, exc) in WANT.items():
        for i, n in enumerate(names):
            if n and all(w in n for w in inc) and not any(w in n for w in exc):
                out[k] = i
                break
    if "hpi" not in out and "index" in out:
        out["hpi"] = out["index"]
    out.pop("index", None)
    return out if {"stat", "type", "area", "period"} <= set(out) and ("hpi" in out or "med" in out) else {}


def read_rows(sheets) -> dict:
    """sheets: [(시트 이름, 줄 반복자)] → {"hpi": {(열쇠, 가격대): {달: 지수}}, "used": {열쇠: {달: 건수}}, "sales": {(묶음, 열쇠): {달: (하위 25%, 중간, 상위 25%)}}}."""
    out: dict = {"hpi": {}, "used": {}, "sales": {}}
    for _, rows in sheets:
        c: dict[str, int] = {}
        for i, r in enumerate(rows):
            if not c:
                c = columns(r)
                if not c and i > 30:
                    break
                continue
            g = lambda k: r[c[k]] if k in c and c[k] < len(r) else None   # noqa: B023, E731
            stat = " ".join(str(g("stat") or "").lower().split())
            if stat not in (ROLL, YEAR):
                continue
            k, p = area_key(str(g("type") or ""), str(g("area") or "")), period(g("period"))
            if not k or not p:
                continue
            if "hpi" in c and stat == ROLL and (h := num(g("hpi"))):
                q = str(g("q") if "q" in c else "All").strip().lower()
                q = "all" if q in ("all", "", "none", "total") else (re.search(r"[1-4]", q) or [q])[0]
                out["hpi"].setdefault((k, q), {})[p] = h
                if q == "all" and (n := num(g("used"))):
                    out["used"].setdefault(k, {})[p] = int(n)
            if "med" in c and (m := num(g("med"))):
                out["sales"].setdefault((stat, k), {})[p] = (num(g("lq")), m, num(g("uq")))
    return out


def workbook(data: bytes):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    for ws in wb.worksheets:
        yield ws.title, ws.iter_rows(values_only=True)


# ── 계산 ─────────────────────────────────────────────────

def month_range(a: str, b: str) -> list[str]:
    i, j = int(a[:4]) * 12 + int(a[4:]) - 1, int(b[:4]) * 12 + int(b[4:]) - 1
    return [f"{k // 12}{k % 12 + 1:02d}" for k in range(i, j + 1)]


def area(series: dict[str, float], last: str) -> dict | None:
    """3개월 묶음 지수 → 고점 대비·1년·3개월·언제 가격. 마지막 달 값이 없으면(거래가 적어 발표 안 함) None."""
    if last not in series:
        return None
    ms = month_range(min(series), last)
    now = series[last]
    pct = lambda m: round((now / series[m] - 1) * 100, 1) + 0.0 if m in series else None   # noqa: E731
    pk = max(series, key=lambda m: (series[m], m))
    m3, y1 = pct(ms[-4]) if len(ms) > 3 else None, pct(ms[-13]) if len(ms) > 12 else None
    w = when([round(series[m] / now * 100, 2) if m in series else None for m in ms], ms, None, None if m3 is None else [m3, m3])
    return {"ix": [round(series[m] / now * 100, 1) if m in series else None for m in month_range(FIRST, last)],
            "peak": {"m": pk, "v": pct(pk)}, "m3": m3, "y1": y1, "when": w}


def build(raw: dict, file: str, updated: str) -> dict:
    last = max(raw["hpi"]["nz", "all"])
    areas = {}
    for (k, q), s in raw["hpi"].items():
        if q != "all" or (k[:2] == "rg" and k != "rg:auckland"):
            continue
        a = area(s, last)
        if a:
            a["n"] = raw["used"].get(k, {}).get(last)
            p = raw["sales"].get((YEAR, k), {}).get(last)
            a["med"] = int(p[1]) if p else None
        areas[k] = a
    ms = month_range(FIRST, last)[-N_TIERS - 1:]
    tiers = []
    for k, ko in TIER_AREAS:
        rows = []
        for q in ("all", "1", "2", "3", "4"):
            s = raw["hpi"].get((k, q), {})
            ch = lambda a, b: round((s[b] / s[a] - 1) * 100, 2) + 0.0 if a in s and b in s else None   # noqa: B023, E731
            y = month_range(FIRST, last)[-13]
            rows.append({"d": [ch(a, b) for a, b in zip(ms[:-1], ms[1:])], "y": ch(y, last)})
        p = raw["sales"].get((ROLL, k), {}).get(last)
        tiers.append({"k": k, "ko": ko, "rows": rows, "price": [int(x) if x else None for x in p] if p else None})
    return {"updated": updated, "file": file, "period": last, "first": FIRST, "areas": areas, "tiers": {"months": ms[1:], "reg": tiers},
            "sources": [{"label": "MCERT(옛 HUD) 주택가격지수·매매 통계", "url": PAGE}]}


def validate(d: dict) -> list[str]:
    a = d["areas"]
    ta, lb = ([k for k, v in a.items() if k.startswith(p) and v] for p in ("ta:", "lb:"))
    errs = []
    if not a.get("nz") or not a.get("rg:auckland"):
        errs.append("전국이나 오클랜드 지수가 없음")
    if len(ta) < 45:
        errs.append(f"시군이 {len(ta)}곳뿐")
    if len(lb) < 18:
        errs.append(f"오클랜드 로컬보드가 {len(lb)}곳뿐")
    if any(None in r["d"] for t in d["tiers"]["reg"][:2] for r in t["rows"]):
        errs.append("가격대별 표에 빈칸")
    return errs


# ── 받기 ─────────────────────────────────────────────────

def find_link(html: str) -> str | None:
    """자료 안내 화면에서 엑셀 주소. 파일 이름에 달이 들어 있어 달마다 바뀐다."""
    links = [m for m in re.findall(r'href="([^"]+?\.xlsx[^"]*)"', html, re.I)]
    best = [x for x in links if "sales" in x.lower() and "propert" in x.lower()] or links
    return urljoin(PAGE, best[0].replace("&amp;", "&")) if best else None


def main() -> int:
    import httpx
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    with httpx.Client(timeout=120, headers=UA, follow_redirects=True) as c:
        try:
            r = c.get(PAGE)
        except httpx.HTTPError as e:
            print(f"warn: 안내 화면을 열지 못함 ({type(e).__name__}) — 지난 파일 유지", file=sys.stderr)
            return 0
        link = find_link(r.text) if r.status_code == 200 else None
        if not link:
            blocked = "incapsula" in r.text.lower() or r.status_code == 403
            print(f"warn: 엑셀 주소를 찾지 못함 (HTTP {r.status_code}{', 자동 접속 차단' if blocked else ''}) — 지난 파일 유지", file=sys.stderr)
            return 0
        file = unquote(link.split("?")[0].rsplit("/", 1)[-1])
        if file == old.get("file") and "--force" not in sys.argv:
            print(f"새 자료 없음: {file} ({old.get('period')})")
            return 0
        x = c.get(link)
        if x.status_code != 200 or not x.content.startswith(b"PK"):
            print(f"warn: 엑셀을 받지 못함 (HTTP {x.status_code}) — 지난 파일 유지", file=sys.stderr)
            return 0
    raw = read_rows(workbook(x.content))
    if ("nz", "all") not in raw["hpi"]:
        print(f"invalid: {file} 에서 지수를 찾지 못함 — 엑셀 모양:", file=sys.stderr)
        for name, rows in workbook(x.content):
            print(" ", name, [list(r)[:12] for _, r in zip(range(4), rows)], file=sys.stderr)
        return 1
    d = build(raw, file, datetime.now(timezone.utc).date().isoformat())
    errs = validate(d)
    if errs or (old and d["period"] < old["period"]):
        print("invalid:", "; ".join(errs) or f"지난 자료({old['period']})보다 옛 자료({d['period']})", file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    a = d["areas"]
    print(f"nz-prices.json: {OUT.stat().st_size // 1024}KB · {file} · {d['period']}까지 · 전국 고점 대비 {a['nz']['peak']['v']}% ({a['nz']['peak']['m']}) · "
          f"오클랜드 {a['rg:auckland']['peak']['v']}% · 시군 {sum(1 for k, v in a.items() if k[:2] == 'ta' and v)} · 로컬보드 {sum(1 for k, v in a.items() if k[:2] == 'lb' and v)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
