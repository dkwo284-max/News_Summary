"""채용 레이더 '시장 지형' 1회성 탐색: MBIE Jobs Online 페이지의 데이터 파일 목록·구조와 SEEK 리포트의 산업별 표를 확인해 data/market-raw/probe.json 에 저장 (AI 없음)."""
import io, json, re, sys
from pathlib import Path
import httpx

UA = {"User-Agent": "DailyBrief-MarketProbe/1.0 (personal research; +https://github.com/dkwo284-max)"}
PAGE = "https://www.mbie.govt.nz/business-and-employment/employment-and-skills/labour-market-reports-data-and-analysis/jobs-online"
SEEK = ["https://nz.seek.com/about/news/article/seek-nz-employment-report-april26",
        "https://nz.seek.com/about/news/article/seek-nz-employment-report-december25"]
OUT = Path("data/market-raw"); OUT.mkdir(parents=True, exist_ok=True)

def text(html): return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", html)))

def main():
    c = httpx.Client(timeout=60, follow_redirects=True, headers=UA)
    res = {"page": PAGE, "links": [], "files": [], "seek": []}
    r = c.get(PAGE); res["page_status"] = r.status_code
    html = r.text
    lic = re.findall(r"(?i)(creative commons[^<]{0,120}|crown copyright[^<]{0,120})", html)
    res["licence"] = list(dict.fromkeys(lic))[:5]
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        href, label = m.group(1), text(m.group(2)).strip()
        if re.search(r"(?i)\.csv|\.xlsx|dmsdocument|data|download", href + label):
            res["links"].append({"href": httpx.URL(PAGE).join(href).__str__(), "label": label[:160]})
    seen = set()
    for l in res["links"]:
        u = l["href"]
        if u in seen or not re.search(r"(?i)dmsdocument|\.csv|\.xlsx", u) or re.search(r"(?i)pdf", u + l["label"]):
            continue
        seen.add(u)
        if len(seen) > 8 or "--seek-only" in sys.argv: break
        try:
            f = c.get(u); ct = f.headers.get("content-type", ""); b = f.content
            info = {"url": u, "label": l["label"], "status": f.status_code, "type": ct, "bytes": len(b)}
            name = re.sub(r"[^A-Za-z0-9._-]", "_", u.rsplit("/", 1)[-1])[:80]
            if b[:2] == b"PK":
                import openpyxl
                wb = openpyxl.load_workbook(io.BytesIO(b), read_only=True, data_only=True)
                info["sheets"] = {}
                for ws in wb.worksheets[:12]:
                    rows = []
                    for i, row in enumerate(ws.iter_rows(values_only=True)):
                        if i >= 25: break
                        rows.append([str(x)[:40] if x is not None else "" for x in row[:16]])
                    info["sheets"][ws.title] = {"dims": ws.max_row and f"{ws.max_row}x{ws.max_column}", "head": rows}
                (OUT / (name + ".xlsx")).write_bytes(b)
            elif "csv" in ct or b[:200].count(b",") > 3:
                t = b.decode("utf-8-sig", "replace"); lines = t.splitlines()
                info["lines"] = len(lines); info["head"] = lines[:15]
                cols = lines[0].split(",") if lines else []
                info["distinct"] = {}
                import csv
                rd = list(csv.DictReader(io.StringIO(t)))
                for col in cols:
                    col = col.strip('"')
                    vals = list(dict.fromkeys(r.get(col, "") for r in rd))
                    info["distinct"][col] = {"n": len(vals), "sample": vals[:60]}
                (OUT / (name + ".csv")).write_bytes(b)
            else:
                info["head"] = b[:300].decode("utf-8", "replace")
            res["files"].append(info)
        except Exception as e:
            res["files"].append({"url": u, "error": str(e)[:200]})
    if "--seek-data" in sys.argv:
        pg = "https://nz.seek.com/about/news/article/employment-and-salary-data"
        raw = c.get(pg).text
        links = list(dict.fromkeys(m.group(1) for m in re.finditer(r'href="(https://[^"]*graphassets\.com/[^"]+)"', raw) if "resize=" not in m.group(1)))
        txt = text(raw)
        allh = [m.group(1) for m in re.finditer(r'href="([^"]+)"', raw)]
        res["seek_data"] = {"page": pg, "links": links, "files": [], "status": c.get(pg).status_code,
                            "text": txt[txt.find("Employment"):][:3000], "hrefs": [h for h in allh if re.search(r"(?i)ctfassets|download|xls|csv|asset|data", h)][:40],
                            "rawhints": [raw[max(0, m.start()-150): m.end()+150] for m in re.finditer(r"(?i)xlsx|\.csv|ctfassets", raw)][:8]}
        for d in links[:4]:
            try:
                f = c.get(d); b = f.content; info = {"url": d, "status": f.status_code, "bytes": len(b)}
                if b[:2] == b"PK":
                    import openpyxl
                    wb = openpyxl.load_workbook(io.BytesIO(b), data_only=True)
                    info["sheets"] = {ws.title: {"dims": f"{ws.max_row}x{ws.max_column}", "head": [[str(x)[:30] if x is not None else "" for x in row[:16]] for row in list(ws.iter_rows(values_only=True))[:12]]} for ws in wb.worksheets[:12]}
                    (OUT / ("seek-" + re.sub(r"[^A-Za-z0-9._-]", "_", d.rsplit("/", 1)[-1].split("?")[0])[:60])).write_bytes(b)
                else:
                    info["head"] = b[:600].decode("utf-8", "replace")
                res["seek_data"]["files"].append(info)
            except Exception as e:
                res["seek_data"]["files"].append({"url": d, "error": str(e)[:200]})
        (OUT / "probe-seek.json").write_text(json.dumps(res["seek_data"], ensure_ascii=False, indent=1))
        return
    for u in SEEK:
        try:
            t = text(c.get(u).text)
            hits = [t[max(0, m.start() - 300): m.end() + 500] for m in re.finditer(r"(?i)applications per", t)][:6]
            raw = c.get(u).text
            dl = [httpx.URL(u).join(m.group(1)).__str__() for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>[^<]*(?:here|download)[^<]*</a>', raw, re.I)]
            files = []
            for d in dl[:3]:
                try:
                    f = c.get(d); b = f.content; info = {"url": d, "status": f.status_code, "type": f.headers.get("content-type", ""), "bytes": len(b), "final": str(f.url)}
                    if b[:2] == b"PK":
                        import openpyxl
                        wb = openpyxl.load_workbook(io.BytesIO(b), data_only=True)
                        info["sheets"] = {ws.title: [[str(x)[:30] if x is not None else "" for x in row[:14]] for row in list(ws.iter_rows(values_only=True))[:14]] for ws in wb.worksheets[:10]}
                        (OUT / ("seek-" + re.sub(r"[^A-Za-z0-9._-]", "_", d.rsplit("/", 1)[-1])[:60] + ".xlsx")).write_bytes(b)
                    else:
                        info["head"] = b[:400].decode("utf-8", "replace")
                    files.append(info)
                except Exception as e:
                    files.append({"url": d, "error": str(e)[:200]})
            res["seek"].append({"url": u, "chars": len(t), "hits": hits[:1], "downloads": files})
        except Exception as e:
            res["seek"].append({"url": u, "error": str(e)[:200]})
    (OUT / "probe.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in res.items()}))

if __name__ == "__main__":
    sys.exit(main())
