"""오클랜드 은행 지점·ATM 위치 → web/public/data/banks.json

- 출처: OpenStreetMap(Overpass API, 무료·키 없음). amenity=bank(지점)·amenity=atm(ATM)을 오클랜드 광역 범위에서 받아
  brand/operator/name 으로 은행을 가른다. 수동 실행(.github/workflows/banks.yml)만, AI 없음.
- OSM 은 자원봉사 지도라 실제보다 빠진 곳이 있을 수 있다(특히 상가 안 ATM). 은행끼리 '상대적인' 접근성 비교용.
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "web" / "public" / "data" / "banks.json"
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
             "https://overpass.kumi.systems/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
BBOX = "-37.45,174.20,-36.15,175.30"  # 오클랜드 광역시 + 와이헤케 (stores.py 와 같은 범위)
QUERIES = [
    f'[out:json][timeout:60];nwr["amenity"="bank"]({BBOX});out center tags;',
    f'[out:json][timeout:60];nwr["amenity"="atm"]({BBOX});out center tags;',
]
# 순서가 중요: 'bank of new zealand' 가 'new zealand' 를 품은 다른 이름보다 먼저 잡히게
BRANDS = [
    ("ANZ", r"\banz\b"),
    ("ASB", r"\basb\b"),
    ("BNZ", r"\bbnz\b|bank of new zealand"),
    ("Westpac", r"westpac"),
    ("Kiwibank", r"kiwi ?bank"),
    ("TSB", r"\btsb\b"),
    ("Heartland", r"heartland"),
    ("SBS Bank", r"\bsbs\b|southland building"),
    ("Co-operative Bank", r"co-?operative bank|\bco-op\b"),
    ("Rabobank", r"rabobank"),
    ("HSBC", r"\bhsbc\b"),
    ("Bank of China", r"bank of china"),
    ("ICBC", r"\bicbc\b|industrial and commercial bank"),
    ("China Construction Bank", r"china construction|\bccb\b"),
]


def classify(tags: dict) -> str:
    text = " ".join(str(tags.get(k, "")) for k in ("brand", "operator", "name", "network")).lower()
    for label, pat in BRANDS:
        if re.search(pat, text):
            return label
    return "기타"


def convert(osm: dict) -> list[dict]:
    """Overpass 응답 → [{b, k, n, a, ll}]. 같은 은행·종류가 약 50m 안에 또 있으면(건물·출입구 중복) 하나로."""
    out: list[dict] = []
    for el in osm.get("elements", []):
        tags = el.get("tags") or {}
        kind = {"bank": "branch", "atm": "atm"}.get(tags.get("amenity", ""))
        c = el if "lat" in el else el.get("center")
        if not kind or not c or "lat" not in c:
            continue
        b = classify(tags)
        lat, lon = round(c["lat"], 5), round(c["lon"], 5)
        if any(x["b"] == b and x["k"] == kind and abs(x["ll"][0] - lat) < 0.0005 and abs(x["ll"][1] - lon) < 0.0005 for x in out):
            continue
        where = (tags.get("addr:suburb") or tags.get("addr:street") or tags.get("addr:city") or "").strip()
        item = {"b": b, "k": kind, "n": (tags.get("name") or "").strip(), "a": where, "ll": [lat, lon]}
        if kind == "branch" and tags.get("atm") == "yes":
            item["atm"] = True
        out.append(item)
    return sorted(out, key=lambda x: (x["b"], x["k"], x["ll"]))


def fetch() -> dict:
    elements: list[dict] = []
    with httpx.Client(timeout=75, headers={"User-Agent": "DailyBriefBot/1.0 (+https://github.com/dkwo284-max/News_Summary)"}) as client:
        for q in QUERIES:
            last = None
            for attempt in range(2):
                got = None
                for url in ENDPOINTS:
                    try:
                        r = client.post(url, data={"data": q})
                        if r.status_code == 200:
                            got = r.json()
                            break
                        last = f"{url}: HTTP {r.status_code}"
                    except (httpx.HTTPError, ValueError) as e:
                        last = f"{url}: {type(e).__name__} {e}"
                    print("banks:", last, file=sys.stderr)
                if got is not None:
                    elements += got.get("elements", [])
                    break
                time.sleep(20 * (attempt + 1))
            else:
                raise RuntimeError(last or "overpass failed")
    return {"elements": elements}


def main() -> int:
    items = convert(fetch())
    kinds = {k: sum(1 for x in items if x["k"] == k) for k in ("branch", "atm")}
    if not all(kinds.values()):
        print("banks: branches or ATMs came back empty — not writing", kinds, file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"updated_at": date.today().isoformat(), "source": "OpenStreetMap (Overpass)", "bbox": BBOX,
                               "items": items}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    counts: dict[str, list[int]] = {}
    for x in items:
        counts.setdefault(x["b"], [0, 0])[0 if x["k"] == "branch" else 1] += 1
    print(kinds, json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
