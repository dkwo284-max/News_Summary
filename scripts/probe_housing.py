"""임시: 부동산 3단계 자료(전망·모기지 금리) 원본을 받아 housing-raw 브랜치로 올린다. 확인 뒤 지운다."""
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import httpx

UA = "Mozilla/5.0 (compatible; DailyBriefBot/1.0; +https://github.com/dkwo284-max/News_Summary)"
GN = "https://news.google.com/rss/search?hl=en-NZ&gl=NZ&ceid=NZ:en&q="
URLS = {
    "gn_nz_forecast.xml": GN + "%22house+prices%22+forecast+(ANZ+OR+ASB+OR+Westpac+OR+BNZ+OR+Kiwibank+OR+Treasury+OR+RBNZ)+when:60d",
    "gn_au_forecast.xml": GN + "Australia+%22house+prices%22+forecast+(CBA+OR+Westpac+OR+NAB+OR+ANZ+OR+Cotality+OR+KPMG)+when:60d",
    "gn_mortgage_rates.xml": GN + "NZ+mortgage+rates+%221-year%22+OR+%22one-year%22+fixed+when:30d",
    "interest_borrowing.html": "https://www.interest.co.nz/borrowing",
    "interest_mortgage.html": "https://www.interest.co.nz/borrowing/home-loan-rates",
    "interest_charts.html": "https://www.interest.co.nz/charts/interest-rates/mortgage-rates",
    "treasury_befu26.html": "https://www.treasury.govt.nz/publications/efu/budget-economic-and-fiscal-update-2026",
    "treasury_hyefu25.html": "https://www.treasury.govt.nz/publications/efu/half-year-economic-and-fiscal-update-2025",
    "treasury_hyefu26.html": "https://www.treasury.govt.nz/publications/efu/half-year-economic-and-fiscal-update-2026",
    "rbnz_b20.html": "https://www.rbnz.govt.nz/statistics/series/exchange-and-interest-rates/new-residential-mortgage-standard-interest-rates",
    "canstar_nz.html": "https://www.canstar.co.nz/home-loans/home-loan-rates/",
    "mortgagesonline.html": "https://www.mortgagesonline.co.nz/mortgage-rates/",
}


def main(out: str) -> None:
    d = Path(out); d.mkdir(parents=True, exist_ok=True)
    log = []
    with httpx.Client(timeout=40, follow_redirects=True, headers={"User-Agent": UA}) as c:
        for name, url in URLS.items():
            try:
                r = c.get(url)
                (d / name).write_bytes(r.content)
                log.append(f"{name}\t{r.status_code}\t{len(r.content)}\t{r.url}")
                if name.startswith("treasury") and r.status_code == 200:
                    links = sorted(set(re.findall(r'href="([^"]+\.(?:xlsx|xls|csv))"', r.text)))
                    log.append(f"  links: {links[:20]}")
                    for i, l in enumerate(links[:6]):
                        u = urljoin(str(r.url), l)
                        try:
                            x = c.get(u)
                            fn = f"{name[:-5]}_{i}{Path(l).suffix}"
                            (d / fn).write_bytes(x.content)
                            log.append(f"  {fn}\t{x.status_code}\t{len(x.content)}\t{u}")
                        except Exception as e:  # noqa: BLE001
                            log.append(f"  ERR {u} {e}")
            except Exception as e:  # noqa: BLE001
                log.append(f"{name}\tERR\t{e}")
    (d / "_log.txt").write_text("\n".join(log))
    print("\n".join(log))


if __name__ == "__main__":
    main(sys.argv[1])
