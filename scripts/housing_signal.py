"""집값 흐름 신호 (뉴질랜드 시군·오클랜드 로컬보드, 한국 37곳) — 뉴질랜드·한국 집값 화면의 '흐름 신호' 카드용.

자료: 정부 주택가격지수 공개 엑셀(1980년부터, 3개월 묶음 지수와 거래 건수 — nz_prices.py 가 받음) + BIS 정책금리.
"""
from __future__ import annotations

import csv
import io
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HIST = ROOT / "data" / "nz-hpi-history.json"
RATES_URL = "https://stats.bis.org/api/v1/data/WS_CBPOL/M.NZ/all?startPeriod=1980&format=csv"
# 기준금리(OCR)는 1999년 3월에 시작 → 그 전은 3개월 은행간 금리로 본다 (OECD 월간 금융시장 통계)
IR3_URL = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/"
           "NZL+KOR.M.IR3TIB.PA.....?startPeriod=1980-01&format=csvfilewithlabels")
PTI_URL = ("https://sdmx.oecd.org/public/rest/data/OECD.ECO.MPD,DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES,1.0/"
           "NZL.Q.HPI_YDH_AVG.?startPeriod=1980-Q1&format=csvfilewithlabels")


def month_range(a: str, b: str) -> list[str]:
    i, j = int(a[:4]) * 12 + int(a[4:]) - 1, int(b[:4]) * 12 + int(b[4:]) - 1
    return [f"{k // 12}{k % 12 + 1:02d}" for k in range(i, j + 1)]


def parse_rates(text: str, area: str = "") -> dict[str, float]:
    """BIS·OECD CSV → {'198501': 9.5}"""
    out = {}
    for r in csv.DictReader(io.StringIO(text)):
        if area and r.get("REF_AREA") != area:
            continue
        t, v = r.get("TIME_PERIOD") or "", r.get("OBS_VALUE") or ""
        try:
            out[t[:4] + t[5:7]] = float(v)
        except ValueError:
            continue
    return dict(sorted(out.items()))


def get_text(url: str, tries: int = 4) -> str:
    import httpx
    for k in range(tries):
        try:
            r = httpx.get(url, timeout=60, follow_redirects=True, headers={"User-Agent": "open-data-reader/1.0"})
            r.raise_for_status()
            return r.text
        except httpx.HTTPError:
            if k == tries - 1:
                raise
            time.sleep(20 * (k + 1))
    return ""


def rate_history(out: dict) -> None:
    """정책금리·3개월 금리·소득 대비 집값을 out 에 넣는다. 못 받은 것은 그대로 둔다."""
    for name, url in (("rates", RATES_URL), ("ir3", IR3_URL), ("pti", PTI_URL)):
        try:
            t = get_text(url)
            out[name] = {r["TIME_PERIOD"]: float(r["OBS_VALUE"]) for r in csv.DictReader(io.StringIO(t)) if r.get("OBS_VALUE")} if name == "pti" else parse_rates(t, "NZL" if name == "ir3" else "")
            if name == "ir3":
                out["ir3_kr"] = parse_rates(t, "KOR")
            print(f"{name}: {len(out[name])} rows, {min(out[name])}~{max(out[name])}")
        except Exception as e:  # noqa: BLE001
            print(f"warn: {name} not read ({type(e).__name__}: {str(e)[:160]})")


def save_history(raw: dict, file: str) -> None:
    """시험용 원자료 한 번 저장: 지수(all)·거래 건수·금리·소득 대비 집값"""
    hp = {k: s for (k, q), s in raw["hpi"].items() if q == "all"}
    first, last = min(min(s) for s in hp.values()), max(hp["nz"])
    ms = month_range(first, last)
    out = {"file": file, "first": first, "last": last,
           "ix": {k: [round(s[m], 1) if m in s else None for m in ms] for k, s in hp.items()},
           "used": {k: [raw["used"].get(k, {}).get(m) for m in ms] for k in hp}}
    rate_history(out)
    HIST.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{HIST.name}: {HIST.stat().st_size // 1024}KB · {first}~{last} · {len(hp)} areas")


if __name__ == "__main__":
    if "--rates" in sys.argv:   # 금리만 다시 받기
        d = json.loads(HIST.read_text(encoding="utf-8"))
        rate_history(d)
        HIST.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
