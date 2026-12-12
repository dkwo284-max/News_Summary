"""각국 비상 대비 권고 뉴스 수집 (prep_news.py) — 거르기·나라 표시·합치기"""
import json
from datetime import datetime, timezone

import prep_news

NOW = datetime(2026, 12, 12, 20, tzinfo=timezone.utc)


def rss(*titles):
    items = "".join(f"<item><title>{t}</title><link>https://news.google.com/x/{i}</link><pubDate>Sat, 12 Dec 2026 0{i}:00:00 +0000</pubDate></item>"
                    for i, t in enumerate(titles))
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>{items}</channel></rss>'


def test_relevant_and_countries():
    assert prep_news.relevant("Sweden tells households to stockpile food for a week - BBC")
    assert prep_news.relevant("영국 정부, 3일치 식량·물 비축 권고")
    assert not prep_news.relevant("Government prepares new budget")          # 대비 단어 없음
    assert not prep_news.relevant("Best emergency kit deals on Amazon")       # 홍보
    assert prep_news.countries_of("Dutch central bank DNB urges €70 cash") == ["nl"]
    assert "uk" in prep_news.countries_of("Britons urged to keep three days of supplies")


def test_main_merges_and_keeps(tmp_path, monkeypatch):
    out = tmp_path / "prep-news.json"
    monkeypatch.setattr(prep_news, "OUT", out)
    out.write_text(json.dumps({"items": [{"id": "old", "title": "Old item", "url": "u", "source": "s", "lang": "en", "date": "2026-09-01", "c": []},
                                          {"id": "keep", "title": "Norway raises self-sufficiency advice to one week, government says", "url": "u2", "source": "s",
                                           "lang": "en", "date": "2026-12-01", "c": ["no"], "title_ko": "노르웨이, 자급 권고 1주일로"}]}))
    raw = rss("UK government advises households to stockpile water and food - The National",
              "UK government advises households to stockpile water and food - Yahoo",   # 같은 제목(언론사만 다름) → 하나로
              "Stock market rallies")
    prep_news.main(NOW, fetcher=lambda url: raw, llm=None)
    d = json.loads(out.read_text())
    ids = [x["id"] for x in d["items"]]
    assert "old" not in ids and "keep" in ids                                     # 45일 지난 기사는 버리고, 최근 기사는 유지
    uk = [x for x in d["items"] if "uk" in x["c"]]
    assert len(uk) == 1 and not d["stale"]
    assert next(x for x in d["items"] if x["id"] == "keep")["title_ko"].startswith("노르웨이")
