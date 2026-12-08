"""임시: 뉴질랜드 이민 자문사·이민 변호사 소식 피드 후보 확인 (확인 후 삭제)."""
import re, sys
from datetime import datetime, timezone
from urllib.parse import urljoin, quote_plus
import feedparser, httpx

SITES = [
    "https://www.iaa.govt.nz/about-us/news/", "https://www.nzami.co.nz/", "https://www.immagine.co.nz/blog/",
    "https://www.immagine.co.nz/", "https://www.malcolmpacific.com/", "https://www.visamatters.co.nz/",
    "https://www.laneneave.co.nz/insights/", "https://www.turnerhopkins.co.nz/", "https://www.duncancotterill.com/",
    "https://www.new-zealand-immigration.com/news", "https://www.eiglaw.com/", "https://www.aimsglobal.co.nz/",
    "https://www.immigrationplacementservices.co.nz/", "https://www.pathwaysnz.co.nz/", "https://www.mcveagh.co.nz/",
    "https://www.immigrationlawyers.co.nz/", "https://www.nzimmigrationlaw.co.nz/", "https://www.kiwimigration.co.nz/",
    "https://www.immigrationexperts.co.nz/", "https://www.nzimmigrationnews.com/", "https://www.immigration-adviser.co.nz/",
    "https://www.dlapiper.com/", "https://www.enz.govt.nz/news-and-research/ed-news/", "https://www.zealandimmigration.co.nz/",
    "https://www.sameerimmigration.co.nz/", "https://www.immigrationnz.co.nz/", "https://www.workinnewzealand.co.nz/",
    "https://www.nzimmigration.info/", "https://www.immigrationplus.co.nz/", "https://www.mymigration.co.nz/",
]
GUESS = ["feed/", "rss/", "rss.xml", "feed.xml", "blog/feed/", "news/feed/", "news/rss/"]
GN = {
    "site_iaa": "site:iaa.govt.nz",
    "site_nzami": "site:nzami.co.nz",
    "site_immagine": "site:immagine.co.nz",
    "site_malcolm": "site:malcolmpacific.com",
    "site_enz_inz": 'site:enz.govt.nz "Immigration New Zealand"',
    "site_fragomen_nz": 'site:fragomen.com "New Zealand"',
    "adviser_terms": '"New Zealand" ("immigration adviser" OR "immigration advisers" OR "immigration lawyer" OR "immigration consultant")',
    "ko_adviser": "뉴질랜드 (이민 법무사 OR 이민 자문 OR 이민 컨설턴트 OR 이민 칼럼)",
}
UA = {"User-Agent": "DailyBrief/1.0 (personal news reader; feed check)"}


def summarize(name, url, content):
    p = feedparser.parse(content)
    if not p.entries:
        return False
    dates = [datetime(*e[k][:6], tzinfo=timezone.utc) for e in p.entries for k in ("published_parsed", "updated_parsed") if e.get(k)]
    newest = max(dates).strftime("%Y-%m-%d") if dates else "no-date"
    n30 = sum(1 for d in dates if (datetime.now(timezone.utc) - d).days <= 30)
    print(f"FEED {name} | {url} | {len(p.entries)} entries | newest {newest} | 30d {n30}")
    for e in p.entries[:6]:
        d = next((datetime(*e[k][:6]).strftime('%m-%d') for k in ("published_parsed", "updated_parsed") if e.get(k)), "--")
        src = e.get("source", {}).get("title", "") if isinstance(e.get("source"), dict) else ""
        print(f"    {d} {e.get('title','')[:110]} {('['+src+']') if src else ''}")
    return True


with httpx.Client(timeout=20, headers=UA, follow_redirects=True) as c:
    for s in SITES:
        try:
            r = c.get(s)
            print(f"SITE {s} -> {r.status_code}")
            cands = re.findall(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', r.text)
            hrefs = [urljoin(s, m) for t in cands for m in re.findall(r'href=["\']([^"\']+)', t)]
        except Exception as e:  # noqa
            print(f"SITE {s} -> ERR {type(e).__name__}")
            hrefs = []
        tried = set()
        for u in hrefs + [urljoin(s, g) for g in GUESS]:
            if u in tried or "comments" in u:
                continue
            tried.add(u)
            try:
                r = c.get(u)
                if r.status_code < 400 and summarize(s, u, r.content) and u not in hrefs[:0]:
                    if len(tried) > 2:
                        break
            except Exception:  # noqa
                pass
    for k, q in GN.items():
        for when in ("when:30d",):
            hl = "&hl=ko&gl=KR&ceid=KR:ko" if k.startswith("ko") else "&hl=en-NZ&gl=NZ&ceid=NZ:en"
            u = f"https://news.google.com/rss/search?q={quote_plus(q + ' ' + when)}{hl}"
            try:
                r = c.get(u)
                if not summarize("GN:" + k, u, r.content):
                    print(f"FEED GN:{k} | empty")
            except Exception as e:  # noqa
                print(f"FEED GN:{k} ERR {e}")
