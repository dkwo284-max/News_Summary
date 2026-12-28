"""'매수 확인판'에 쓰는 중앙은행 자료: 2·3년 스왑금리(표 B2 월간)와 주택 평균 매도 기간(표 M10).

표 안에 해당 칸이 있는지는 칸 이름으로 찾는다. 없으면 그 항목만 비워 두고(화면에 '자료 없음') 칸 이름을 로그에 남긴다.
접속 규칙은 nz_lending.py 와 같다(RBNZ-Automated-Agent, 부를 때마다 10초 쉼, 막히면 지난 파일 유지).

출력: data/nz-market-rbnz.json {series: {swap2|swap3|days: {YYYYMM: 값}}}
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nz_lending import INDEX, PAUSE, UA, heads, sheet  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "nz-market-rbnz.json"
# 파일 이름 → {우리 이름: (칸의 묶음+이름에 모두 들어 있어야 하는 말, 값의 범위)}
FILES = {
    "b2": {"swap2": ((r"swap", r"\b2[\s-]*year"), (-1, 25)), "swap3": ((r"swap", r"\b3[\s-]*year"), (-1, 25))},
    "m10": {"days": ((r"days to sell",), (10, 200))},
}


def find_link(html: str, table: str) -> str | None:
    links = re.findall(r'href="([^"]+?\.xlsx[^"]*)"', html, re.I)
    best = [x for x in links if re.search(rf"/h{table}(-monthly)?\.xlsx", x, re.I)]
    best.sort(key=lambda x: "monthly" not in x.lower())
    return urljoin(INDEX, best[0].replace("&amp;", "&")) if best else None


def pick(rows: list[tuple], want: dict) -> tuple[dict[str, dict[str, float]], list[str]]:
    """줄 → ({이름: {달: 값}}, 칸 이름 목록). 같은 말이 든 칸이 여럿이면 첫 칸. 날짜가 달 안에 여럿이면 마지막 값."""
    cols, start = heads(rows)
    names = [f"{g} | {n}" for _, g, n, _ in cols]
    out: dict[str, dict[str, float]] = {}
    for key, (words, (lo, hi)) in want.items():
        hit = next((i for i, g, n, _ in cols if all(re.search(w, f"{g} {n}", re.I) for w in words)), None)
        if hit is None:
            continue
        s = {}
        for r in rows[start:]:
            if r and isinstance(r[0], (datetime, date)) and hit < len(r) and isinstance(r[hit], (int, float)) and lo <= r[hit] <= hi:
                s[f"{r[0].year}{r[0].month:02d}"] = round(float(r[hit]), 2)
        if s:
            out[key] = dict(sorted(s.items()))
    return out, names


def main() -> int:
    import httpx
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"series": {}}
    series = dict(old.get("series", {}))
    with httpx.Client(timeout=90, headers=UA, follow_redirects=True) as c:
        try:
            page = c.get(INDEX)
            if page.status_code != 200:
                print(f"warn: 자료 목록을 열지 못함 (HTTP {page.status_code}) — 지난 파일 유지", file=sys.stderr)
                return 0
            for table, want in FILES.items():
                link = find_link(page.text, table)
                if not link:
                    print(f"warn: {table} 엑셀 주소를 찾지 못함. 있는 파일: {sorted(set(re.findall(r'/(h[a-z]\d+[\w-]*)\.xlsx', page.text)))[:60]}", file=sys.stderr)
                    continue
                time.sleep(PAUSE)
                x = c.get(link)
                if x.status_code != 200 or not x.content.startswith(b"PK"):
                    print(f"warn: {table} 엑셀을 받지 못함 (HTTP {x.status_code})", file=sys.stderr)
                    continue
                got, names = pick(sheet(x.content), want)
                for k in want:
                    if k in got:
                        series[k] = got[k]
                        print(f"{table} {k}: {min(got[k])}~{max(got[k])} 마지막 {got[k][max(got[k])]}")
                    else:
                        print(f"warn: {table} 에 {k} 칸이 없음. 칸 이름: {names}", file=sys.stderr)
        except httpx.HTTPError as e:
            print(f"warn: 중앙은행 자료를 열지 못함 ({type(e).__name__}) — 지난 파일 유지", file=sys.stderr)
            return 0
    if series != old.get("series"):
        OUT.write_text(json.dumps({"series": series}, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
