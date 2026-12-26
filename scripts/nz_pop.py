"""뉴질랜드 시·군과 오클랜드 지역위원회 인구: 집값 화면의 지역 목록을 인구 많은 순서로 놓는 데만 씀.

census_detail.py 와 같은 표(CEN23_ECI_018)의 '총인구'(777777) 칸을 지역을 비워 두고(=전부) 받는다.
STATSNZ_API_KEY 필요. 인구총조사는 5년마다라 수동 실행(.github/workflows/nz-pop.yml).
결과: web/src/nz-pop.json  {"areas": {"ta:…"|"lb:…": 인구}, "regions": {"northland": 인구}}
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

import httpx

from census_detail import API

OUT = Path(__file__).resolve().parent.parent / "web" / "src" / "nz-pop.json"
FLOW, KEY = "CEN23_ECI_018", "2023..777777.99.99"


def slug(name: str) -> str:
    """'Maungakiekie-Tāmaki Local Board Area' → 'maungakiekietamaki' (nz-shapes.json 의 키와 같은 꼴)."""
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    n = re.sub(r"local board( area)?| region$", "", n)
    return re.sub(r"[^a-z0-9]", "", n)


def build(text: str) -> dict:
    """SDMX CSV(labels=both: 칸 값이 '코드: 이름') → 지역별 인구."""
    areas: dict[str, int] = {}
    regions: dict[str, int] = {}
    rows = csv.reader(io.StringIO(text))
    next(rows, None)
    for r in rows:
        if len(r) < 7:
            continue
        code, _, name = r[2].partition(": ")
        try:
            v = int(float(r[6].split(":")[0]))
        except ValueError:
            continue
        if v <= 0 or not slug(name):
            continue
        if len(code) == 5 and code.startswith("076"):
            areas["lb:" + slug(name)] = v
        elif code == "076":
            areas["ta:aucklandcity"] = v
        elif len(code) == 3 and code.isdigit() and re.search(r"(district|city|territory)$", slug(name)):   # 같은 코드표의 옛 보건구역은 빼기
            areas["ta:" + slug(name)] = v
        elif len(code) == 2 and code.isdigit():
            regions[slug(name)] = v
    return {"year": 2023, "source": f"Stats NZ 2023 Census ({FLOW}), usually resident population", "areas": areas, "regions": regions}


def main() -> int:
    key = os.environ.get("STATSNZ_API_KEY", "").strip()
    if not key:
        print("STATSNZ_API_KEY 가 없습니다", file=sys.stderr)
        return 1
    headers = {"Ocp-Apim-Subscription-Key": key, "User-Agent": "DailyBriefBot/1.0 (personal project)",
               "Accept": "application/vnd.sdmx.data+csv;version=1.0.0;labels=both"}
    with httpx.Client(timeout=120, headers=headers) as c:
        r = c.get(API.format(flow=FLOW, key=KEY))
        r.raise_for_status()
    out = build(r.text)
    tas = [k for k in out["areas"] if k.startswith("ta:")]
    print(f"councils {len(tas)}, local boards {len(out['areas']) - len(tas)}, regions {len(out['regions'])}", file=sys.stderr)
    if len(tas) < 60:
        print("시·군이 모자라 저장하지 않음. 첫 줄:", r.text.splitlines()[:3], file=sys.stderr)
        return 1
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
