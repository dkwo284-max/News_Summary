"""뉴질랜드 새 모기지 통계 (중앙은행 RBNZ 표 C31: 대출자 종류·대출 비율별 새 대출, 달마다) — '사는 사람들' 카드용.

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
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "data" / "nz-lending.json"
INDEX = "https://www.rbnz.govt.nz/statistics/series/data-file-index-page"
UA = {"User-Agent": "RBNZ-Automated-Agent/open-data-reader/monthly-lending"}   # 정해진 꼴. 바깥 사이트에는 앱 이름을 보내지 않음
MONTHS = 25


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


def main() -> int:
    import httpx
    with httpx.Client(timeout=90, headers=UA, follow_redirects=True) as c:
        try:
            r = c.get(INDEX)
        except httpx.HTTPError as e:
            print(f"warn: 자료 목록을 열지 못함 ({type(e).__name__}) — 지난 파일 유지", file=sys.stderr)
            return 0
        link = find_link(r.text) if r.status_code == 200 else None
        if not link:
            print(f"warn: C31 엑셀 주소를 찾지 못함 (HTTP {r.status_code}, 화면 {len(r.text)}자, 엑셀 {len(re.findall(r'[.]xlsx', r.text))}개) — 지난 파일 유지", file=sys.stderr)
            return 0
        time.sleep(10)
        x = c.get(link)
        if x.status_code != 200 or not x.content.startswith(b"PK"):
            print(f"warn: 엑셀을 받지 못함 (HTTP {x.status_code}) — 지난 파일 유지", file=sys.stderr)
            return 0
    rows = sheet(x.content)
    cols, start = heads(rows)
    last = next((r for r in reversed(rows) if r and isinstance(r[0], (datetime, date))), None)
    print(f"C31: {len(rows)}줄 · {len(cols)}칸 · 마지막 {last and last[0]} · {link.rsplit('/', 1)[-1]}")
    for i, g, n, u in cols:
        print(f"  {i:3d} | {g} | {n} | {u} | {last[i] if last and i < len(last) else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
