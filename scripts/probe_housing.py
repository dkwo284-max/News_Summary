"""임시: 부동산 탭 원본 자료 후보를 받아 raw/ 에 저장 (확인 후 삭제)."""
import re, sys, pathlib
from urllib.parse import urljoin
import httpx

OUT = pathlib.Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (compatible; DailyBriefBot/1.0; +https://github.com/dkwo284-max/News_Summary)"}
GET = {
    "bis_spp.csv": "https://stats.bis.org/api/v1/data/WS_SPP/Q.NZ+AU.N+R.628+771/all?startPeriod=2000&format=csv",
    "bis_spp_all.csv": "https://stats.bis.org/api/v1/data/WS_SPP/Q.NZ+AU/all?startPeriod=2015&format=csv",
    "bis_cbpol.csv": "https://stats.bis.org/api/v1/data/WS_CBPOL/M.NZ+AU/all?startPeriod=2005&format=csv",
    "oecd_hp.csv": "https://sdmx.oecd.org/public/rest/data/OECD.ECO.MPD,DSD_AN_HOUSE_PRICES@DF_HOUSE_PRICES,1.0/all?startPeriod=2000-Q1&format=csvfilewithlabels&dimensionAtObservation=AllDimensions",
    "bond_page.html": "https://www.tenancy.govt.nz/about-tenancy-services/data-and-statistics/rental-bond-data/",
    "qv.html": "https://www.qv.co.nz/price-index/",
    "reinz_home.html": "https://www.reinz.co.nz/",
    "reinz_news.html": "https://www.reinz.co.nz/Web/News/Web/News/News.aspx",
    "cot_nz.html": "https://www.cotality.com/nz/our-data/indices/house-price-index",
    "cot_nz_news.html": "https://www.cotality.com/nz/news-research",
    "cot_au.html": "https://www.cotality.com/au/our-data/indices/home-value-index",
    "cot_au_news.html": "https://www.cotality.com/au/news-research",
    "statsnz_mig.html": "https://www.stats.govt.nz/topics/migration",
    "statsnz_bc.html": "https://www.stats.govt.nz/topics/building",
    "tm_property.html": "https://www.trademe.co.nz/c/property/news",
    "abs_rppi.html": "https://www.abs.gov.au/statistics/economy/price-indexes-and-inflation/total-value-dwellings/latest-release",
    "gn_reinz.xml": "https://news.google.com/rss/search?q=REINZ+house+price+index+when:45d&hl=en-NZ&gl=NZ&ceid=NZ:en",
    "gn_qv.xml": "https://news.google.com/rss/search?q=QV+house+price+index+when:45d&hl=en-NZ&gl=NZ&ceid=NZ:en",
    "gn_cotality_au.xml": "https://news.google.com/rss/search?q=Cotality+home+value+index+Australia+when:45d&hl=en-AU&gl=AU&ceid=AU:en",
    "gn_forecast.xml": "https://news.google.com/rss/search?q=New+Zealand+house+price+forecast+2027+when:60d&hl=en-NZ&gl=NZ&ceid=NZ:en",
}
with httpx.Client(timeout=60, headers=UA, follow_redirects=True) as c:
    for name, url in GET.items():
        try:
            r = c.get(url)
            (OUT / name).write_bytes(r.content)
            print(f"{name}: {r.status_code} {len(r.content)}B final={r.url}")
        except Exception as e:  # noqa
            print(f"{name}: ERR {type(e).__name__} {e}")
    # 렌트 보증금: 지역(region)·TLA 월간 CSV 링크 전부
    try:
        page = (OUT / "bond_page.html").read_text(errors="ignore")
        for href in sorted(set(re.findall(r'href="([^"]+\.csv[^"]*)"', page, re.I))):
            print("bond csv:", href)
            if re.search(r"region|tla", href, re.I) and "detailed" in href.lower():
                u = urljoin("https://www.tenancy.govt.nz", href)
                n = re.sub(r"[^A-Za-z0-9_.-]", "_", href.split("/")[-1].split("?")[0])
                (OUT / ("bond_" + n)).write_bytes(c.get(u).content)
    except Exception as e:  # noqa
        print("bond ERR", e)
    for f in ["reinz_home.html", "statsnz_mig.html", "statsnz_bc.html", "cot_nz_news.html", "cot_au_news.html"]:
        p = OUT / f
        if p.exists():
            links = sorted(set(re.findall(r'href="([^"]+)"', p.read_text(errors="ignore"))))
            keep = [l for l in links if re.search(r"market|month|price|index|migration|consent|hpi|hvi|release", l, re.I)]
            print(f"LINKS {f}:", keep[:40])
