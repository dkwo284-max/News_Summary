"""뉴질랜드 새 모기지 통계 (중앙은행 RBNZ 표 C31: 대출자 종류·대출 비율별 새 대출, 달마다) — '사는 사람들' 카드(web/src/buyers.ts)용.

- 중앙은행 이용 약관의 자동 접속 조건을 따른다: User-Agent 는 RBNZ-Automated-Agent/<조직>/<앱> 꼴, 한 시간 120번 이하.
  여기서는 한 번 돌 때 두 번만(자료 목록 → 엑셀) 부르고, 사이에 10초를 쉰다.
- 접속을 막으면(403·확인 화면) 돌아가지 않고 지난 파일을 그대로 둔다. 파일이 없거나 오래되면 화면은 buyers.json 의 손으로 적은 값을 쓴다.

출력: web/public/data/nz-lending.json
"""
from __future__ import annotations

import io
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "data" / "nz-lending.json"
INDEX = "https://www.rbnz.govt.nz/statistics/series/data-file-index-page"
PAUSE = 10
UA = {"User-Agent": "RBNZ-Automated-Agent/open-data-reader/monthly-lending"}   # 정해진 꼴. 바깥 사이트에는 앱 이름을 보내지 않음
SRC = {"t": "새 모기지 통계 (중앙은행 표 C31)", "en": "New mortgage lending (RBNZ table C31)", "u": INDEX}
NEXT_DAYS = 80      # 다음 달 치는 보통 그다음 달 하순에 나온다. 마지막 달이 끝나고 이만큼 지나도 새 숫자가 없으면 화면이 '지난 자료'로 바꿈
# 쓸 칸: (묶음에 든 말, 이름에 든 말). 칸 번호(A1, B2…)는 바뀔 수 있어 뜻으로 찾는다. 단위는 백만 달러(NZDm)
WANT = {"total": ("total lending", "all borrower"), "fhb": ("total lending", "first home"), "inv": ("total lending", "investor"), "high": ("higher than 80", "first home")}


def find_link(html: str) -> str | None:
    """자료 목록 화면에서 C31 엑셀 주소 (파일 이름 hc31….xlsx)."""
    links = re.findall(r'href="([^"]+?\.xlsx[^"]*)"', html, re.I)
    best = [x for x in links if re.search(r"/h?c31\b[^/]*\.xlsx", x, re.I)]
    return urljoin(INDEX, best[0].replace("&amp;", "&")) if best else None


def sheet(data: bytes) -> list[tuple]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)   # 이 파일은 칸 범위가 A1 로 적혀 있어 read_only 로 열면 한 줄만 읽힘
    ws = wb["Data"] if "Data" in wb.sheetnames else wb.worksheets[0]
    return [tuple(r) for r in ws.iter_rows(values_only=True)]


def heads(rows: list[tuple]) -> tuple[list[tuple[int, str, str, str]], int]:
    """머리글 → [(칸 자리, 묶음, 이름, 단위)], 자료가 시작되는 줄. 첫 두 줄이 묶음·이름이고 'Unit'·'Series Id' 줄이 뒤따른다."""
    clean = lambda v: " ".join(str(v or "").split())   # noqa: E731
    at = {clean(r[0]).lower(): i for i, r in enumerate(rows[:12]) if r and clean(r[0])}
    if "series id" not in at:
        return [], 0
    unit, out, group = rows[at["unit"]] if "unit" in at else (), [], ""
    for i in range(1, len(rows[0])):
        group = clean(rows[0][i]) or group
        name = clean(rows[1][i]) if i < len(rows[1]) else ""
        if name or clean(rows[0][i]):
            out.append((i, group, name, clean(unit[i]) if i < len(unit) else ""))
    return out, at["series id"] + 1


def table(rows: list[tuple]) -> dict[str, dict[str, float]]:
    """줄 → {달(YYYYMM): {total, fhb, inv, high}}. 네 칸을 모두 찾지 못하면 빈 것."""
    cols, start = heads(rows)
    at = {}
    for k, (g, n) in WANT.items():
        hit = [i for i, grp, name, unit in cols if grp.lower().startswith(g) and n in name.lower() and unit.lower() == "nzdm"]
        if len(hit) != 1:
            return {}
        at[k] = hit[0]
    out = {}
    for r in rows[start:]:
        if r and isinstance(r[0], (datetime, date)):
            v = {k: r[i] if i < len(r) else None for k, i in at.items()}
            if all(isinstance(x, (int, float)) and x > 0 for x in v.values()):
                out[f"{r[0].year}{r[0].month:02d}"] = v
    return out


def build(t: dict[str, dict[str, float]], today: str) -> dict | None:
    """마지막 달과 1년 전 같은 달. 1년 전이 없거나 값이 말이 안 되면 None."""
    if not t:
        return None
    m = max(t)
    a, b = t[m], t.get(f"{int(m[:4]) - 1}{m[4:]}")
    if not b or not (1000 < a["total"] < 40000 and a["high"] < a["fhb"] < a["total"] and a["inv"] < a["total"]):
        return None
    pct = lambda k: round((a[k] / b[k] - 1) * 100)   # noqa: E731
    end = date(int(m[:4]) + (m[4:] == "12"), int(m[4:]) % 12 + 1, 1)
    return {"updated": today, "m": m, "total": round(a["total"]), "totalYoy": pct("total"), "invYoy": pct("inv"), "high": round(a["high"] / a["fhb"] * 100),
            "until": (end + timedelta(days=NEXT_DAYS)).isoformat(), "src": [SRC]}


def main() -> int:
    import httpx
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    with httpx.Client(timeout=90, headers=UA, follow_redirects=True) as c:
        try:
            r = c.get(INDEX)
            link = find_link(r.text) if r.status_code == 200 else None
            if not link:
                print(f"warn: C31 엑셀 주소를 찾지 못함 (HTTP {r.status_code}, 화면 {len(r.text)}자) — 지난 파일 유지", file=sys.stderr)
                return 0
            time.sleep(PAUSE)
            x = c.get(link)
        except httpx.HTTPError as e:
            print(f"warn: 중앙은행 자료를 열지 못함 ({type(e).__name__}) — 지난 파일 유지", file=sys.stderr)
            return 0
    if x.status_code != 200 or not x.content.startswith(b"PK"):
        print(f"warn: 엑셀을 받지 못함 (HTTP {x.status_code}) — 지난 파일 유지", file=sys.stderr)
        return 0
    rows = sheet(x.content)
    d = build(table(rows), datetime.now(timezone.utc).date().isoformat())
    if not d or d["m"] < old.get("m", ""):
        print(f"invalid: 표 모양이 바뀌었거나 지난 자료({old.get('m')})보다 옛 자료 — 칸 이름: {[c[1:] for c in heads(rows)[0]][:12]}", file=sys.stderr)
        return 1
    if {**d, "updated": ""} == {**old, "updated": ""}:
        print(f"새 자료 없음 ({d['m']})")
        return 0
    OUT.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"nz-lending.json: {d['m']} · 새 모기지 {d['total']}백만 달러 ({d['totalYoy']:+d}%) · 투자자 {d['invYoy']:+d}% · 첫 집 대출 중 80% 넘는 대출 {d['high']}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
