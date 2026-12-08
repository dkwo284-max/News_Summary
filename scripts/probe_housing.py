"""임시: 부동산 탭 원본 자료 후보 2차 (확인 후 삭제)."""
import re, sys, pathlib
from urllib.parse import urljoin
import httpx

OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (compatible; DailyBriefBot/1.0; +https://github.com/dkwo284-max/News_Summary)"}
with httpx.Client(timeout=60, headers=UA, follow_redirects=True) as c:
    def save(name, url):
        try:
            r = c.get(url); (OUT / name).write_bytes(r.content)
            print(f"{name}: {r.status_code} {len(r.content)}B {r.url}")
            return r
        except Exception as e:  # noqa
            print(f"{name}: ERR {e}")
    qv = save("qv.html", "https://www.qv.co.nz/price-index/")
    m = re.search(r'href="(https://www\.qv\.co\.nz/news/qv-house-price-index[^"]+)"', qv.text)
    if m: save("qv_article.html", m.group(1))
    js = re.search(r'src="([^"]+scripts-[^"]+\.js)"', qv.text)
    if js:
        t = save("qv_scripts.js", js.group(1)).text
        for u in sorted(set(re.findall(r'["\'](/?[a-zA-Z0-9_/.-]*(?:api|hpi|price-index|priceindex)[a-zA-Z0-9_/.?=&-]*)["\']', t)))[:40]:
            print("QVJS:", u)
    home = save("reinz_home.html", "https://www.reinz.co.nz/")
    links = [l for l in dict.fromkeys(re.findall(r'href="([^"]*Market-updates/[^"]+)"', home.text)) if not re.search(r"rural|in_the_news", l, re.I)]
    for i, l in enumerate(links[:2]):
        save(f"reinz_article{i}.html", urljoin("https://www.reinz.co.nz/", l.replace("&amp;", "&")))
    save("reinz_media.html", "https://www.reinz.co.nz/Web/News/Media-releases.aspx")
    base = "https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/total-value-dwellings/"
    p = save("abs_latest.html", base + "latest-release")
    for x in re.findall(r'href="([^"]+64320[12]\.xlsx)"', p.text)[:2]:
        save("abs_" + x.split("/")[-1], urljoin("https://www.abs.gov.au", x))
    save("statsnz_releases.html", "https://www.stats.govt.nz/information-releases/?filters=International%20migration")
