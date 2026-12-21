"""한국 탭 '📈 한국 주식' 칩 자료 → web/public/data/kr-stocks.json

    python scripts/kr_stocks.py            # 종목 목록: scripts/kr_stocks.yaml

- 시세·배당: Yahoo Finance 차트 API(v8, 키 불필요, GitHub Actions 에서 됨). 1년 치 일봉 + 배당(배당락일 기준 1주당 현금).
- 계산: 1년 가격 수익률(종가), 1년 총수익(배당 재투자 = adjclose), 6개월·3개월·1개월·올해 수익률,
  최근 12개월 배당 합 ÷ 마지막 종가(배당수익률), 그 앞 12개월 배당 합(배당 급증·특별배당 의심 표시용).
- 일반 주식(k=s)과 ETF(k=e)를 함께 계산한다. ETF 의 세금 구분·순자산·보수는 손으로 확인하는 kr-etf.json 에 있고,
  화면은 여기 값이 있으면 수익률·분배율만 이 값으로 바꿔 보여 준다.
- AI 는 쓰지 않는다. 받은 종목이 min_rows 보다 적으면 지난 파일을 그대로 둔다(실패로 끝남).
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "public" / "data" / "kr-stocks.json"
CFG = Path(__file__).with_name("kr_stocks.yaml")
HOSTS = ["https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"]
UA = "Mozilla/5.0 (compatible; DailyBrief/1.0; +https://github.com/dkwo284-max/News_Summary)"
log = logging.getLogger("kr_stocks")


def fetch_chart(client, sym: str) -> dict | None:
    for attempt in range(4):
        host = HOSTS[attempt % len(HOSTS)]
        url = f"{host}/v8/finance/chart/{sym}?range=2y&interval=1d&events=div%7Csplit&includeAdjustedClose=true"
        try:
            r = client.get(url)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            log.warning("chart %s: HTTP %s", sym, r.status_code)
        except Exception as e:  # noqa: BLE001
            log.warning("chart %s: %s", sym, e)
        time.sleep(2 * (attempt + 1))
    return None


def parse(js: dict | None) -> dict | None:
    """날짜(서울)·종가·수정종가·배당 목록. 값이 빈 날은 뺀다."""
    try:
        res = js["chart"]["result"][0]
    except (KeyError, IndexError, TypeError):
        return None
    ts = res.get("timestamp") or []
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    adj = (res.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or []
    close = q.get("close") or []
    kst = timezone(timedelta(hours=9))
    rows = []
    for i, t in enumerate(ts):
        c = close[i] if i < len(close) else None
        a = adj[i] if i < len(adj) else None
        if c is None or c <= 0:
            continue
        rows.append((datetime.fromtimestamp(t, kst).date().isoformat(), float(c), float(a) if a else float(c)))
    divs = []
    for v in (res.get("events", {}).get("dividends") or {}).values():
        try:
            divs.append((datetime.fromtimestamp(int(v["date"]), kst).date().isoformat(), float(v["amount"])))
        except (KeyError, TypeError, ValueError):
            continue
    splits = [datetime.fromtimestamp(int(v["date"]), kst).date().isoformat() for v in (res.get("events", {}).get("splits") or {}).values() if "date" in v]
    meta = res.get("meta") or {}
    return {"rows": rows, "divs": sorted(divs), "splits": sorted(splits), "name": meta.get("longName") or meta.get("shortName") or ""}


def pct(a: float | None, b: float | None) -> float | None:
    return None if not a or not b else round((b / a - 1) * 100, 1)


def at_or_before(rows: list[tuple], day: str):
    """day 또는 그 앞 가장 가까운 거래일의 행. 자료가 그보다 늦게 시작하면 None."""
    best = None
    for r in rows:
        if r[0] <= day:
            best = r
        else:
            break
    return best


def metrics(p: dict) -> dict | None:
    rows = p["rows"]
    if len(rows) < 30:
        return None
    last = rows[-1]
    d = date.fromisoformat(last[0])
    def back(days: int):
        return at_or_before(rows, (d - timedelta(days=days)).isoformat())
    y1, m6, m3, m1 = back(365), back(182), back(91), back(30)
    ytd = at_or_before(rows, date(d.year - 1, 12, 31).isoformat())
    cut1, cut2 = (d - timedelta(days=365)).isoformat(), (d - timedelta(days=730)).isoformat()
    d12 = sum(a for dt, a in p["divs"] if cut1 < dt <= last[0])
    d24 = sum(a for dt, a in p["divs"] if cut2 < dt <= cut1)
    n12 = sum(1 for dt, _ in p["divs"] if cut1 < dt <= last[0])
    out = {
        "d": last[0], "p": round(last[1], 2),
        "r1y": pct(y1[1], last[1]) if y1 else None,
        "tr1y": pct(y1[2], last[2]) if y1 else None,
        "r6m": pct(m6[1], last[1]) if m6 else None,
        "r3m": pct(m3[1], last[1]) if m3 else None,
        "r1m": pct(m1[1], last[1]) if m1 else None,
        "ytd": pct(ytd[1], last[1]) if ytd and ytd[0].startswith(str(d.year - 1)) else None,
        "dy": round(d12 / last[1] * 100, 2) if d12 else 0.0,
        "dps": round(d12, 2), "dn": n12,
        "since": rows[0][0],
    }
    if d24:
        out["dchg"] = round((d12 / d24 - 1) * 100, 1)
    if p["splits"] and p["splits"][-1] > cut1:
        out["split"] = p["splits"][-1]
    return out


def main() -> int:
    import httpx  # 계산 함수(테스트)는 네트워크 라이브러리 없이 불러올 수 있게
    import yaml

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = yaml.safe_load(CFG.read_text(encoding="utf-8"))
    items = [(x, "s") for x in cfg["stocks"]] + [(x, "e") for x in cfg.get("etfs", [])]
    rows, warnings, idx = [], [], {}
    with httpx.Client(timeout=30, headers={"User-Agent": UA, "Accept": "application/json"}, follow_redirects=True) as client:
        for key, sym in (cfg.get("index") or {}).items():
            p = parse(fetch_chart(client, sym))
            m = metrics(p) if p else None
            if m:
                idx[key] = {k: m[k] for k in ("d", "p", "r1y", "tr1y", "r6m", "r3m", "r1m", "ytd")}
            else:
                warnings.append(f"{key}: 지수 시세를 받지 못함")
            time.sleep(0.4)
        for it, kind in items:
            mk = it.get("m", "KS")
            sym = f"{it['t']}.{mk}"
            p = parse(fetch_chart(client, sym))
            if not p:
                warnings.append(f"{it['t']} {it['n']}: 시세를 받지 못함")
                continue
            m = metrics(p)
            if not m:
                warnings.append(f"{it['t']} {it['n']}: 거래 기록이 짧음")
                continue
            log.info("%s %s ← %s", sym, it["n"], p["name"])  # 코드가 맞는 회사인지 실행 기록에서 확인용
            row = {"t": it["t"], "n": it["n"], "m": mk, "k": kind, "yn": p["name"], **m}
            if it.get("s"):
                row["s"] = it["s"]
            rows.append(row)
            time.sleep(0.4)
    ok_s = sum(1 for r in rows if r["k"] == "s")
    if ok_s < int(cfg.get("min_rows", 40)):
        log.error("stocks received %s < min_rows; keeping the old file", ok_s)
        for w in warnings:
            log.warning(w)
        return 1
    as_of = max(r["d"] for r in rows)
    stale = [r for r in rows if r["d"] < (date.fromisoformat(as_of) - timedelta(days=7)).isoformat()]
    for r in stale:
        warnings.append(f"{r['t']} {r['n']}: 마지막 거래 {r['d']} (거래 정지?)")
        r["stale"] = True
    doc = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "as_of": as_of,
        "src": "Yahoo Finance (KRX 종가·배당락일 기준 현금배당)",
        "index": idx,
        "rows": rows,
        "warnings": warnings,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    log.info("wrote %s rows (%s stocks), as_of %s, %s warnings", len(rows), ok_s, as_of, len(warnings))
    for w in warnings:
        log.warning(w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
