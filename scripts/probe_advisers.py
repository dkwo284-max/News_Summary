"""임시: 새 이민 자문사 피드를 실제 수집 코드로 받아 레이더 관문까지 통과 여부 확인 (확인 후 삭제)."""
from datetime import datetime, timezone
import httpx
from common import load_config
from fetch import fetch_feed
from rank import is_nz_source, radar_gate, foreign_story, heuristic_radar

cfg = load_config()
now = datetime.now(timezone.utc)
fc = dict(cfg["fetch"])
with httpx.Client(timeout=20, headers={"User-Agent": fc["user_agent"]}, follow_redirects=True) as c:
    for f in cfg["feeds"]:
        if not (f["id"].startswith("adv_") or f["id"] == "gn_imm_advisers"):
            continue
        for lb in (f.get("lookback_hours", 72), 24 * 30):
            g = dict(f, lookback_hours=lb)
            try:
                res = fetch_feed(c, g, now, fc)
                items = res[0] if isinstance(res, tuple) else res
                if isinstance(res, tuple) and res[2]:
                    print(f"   error: {res[2]}")
                if f["id"] == "adv_nzimmigration_info" and lb > 100:
                    import feedparser
                    r = c.get(f["url"]); p = feedparser.parse(r.content)
                    print("   raw", r.status_code, len(p.entries), [(e.get("title", "")[:60], e.get("published", "")) for e in p.entries[:4]])
            except Exception as e:  # noqa
                print(f"FEED {f['id']} lb={lb} ERR {e}"); continue
            print(f"FEED {f['id']} lb={lb}h -> {len(items)}")
            if lb > 100:
                for a in items[:12]:
                    a.is_immigration = True
                    ok = is_nz_source(a, cfg)
                    print(f"   nz={int(ok)} gate={int(radar_gate(a, cfg))} foreign={int(foreign_story(a, cfg))} h={heuristic_radar(a, cfg)} "
                          f"{a.published:%m-%d} [{a.source}] {a.title[:95]}")
