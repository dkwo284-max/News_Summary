"""트렌드 탭 수집: Google Trends RSS·Netflix TSV 파싱, 며칠째 계산, AI 검증"""
from datetime import date, datetime, timezone

import httpx

import trends

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:atom="http://www.w3.org/2005/Atom" xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
<channel><title>Daily Search Trends</title>
<item>
  <title>올블랙스</title>
  <ht:approx_traffic>2000+</ht:approx_traffic>
  <ht:picture>https://encrypted-tbn0.gstatic.com/images?q=x</ht:picture>
  <pubDate>Wed, 9 Dec 2026 05:00:00 -0800</pubDate>
  <ht:news_item>
    <ht:news_item_title>All Blacks name 33-player squad &amp; new captain</ht:news_item_title>
    <ht:news_item_url>https://example.com/a</ht:news_item_url>
    <ht:news_item_source>RNZ</ht:news_item_source>
  </ht:news_item>
</item>
<item><title>Lorde</title><ht:approx_traffic>500+</ht:approx_traffic></item>
</channel></rss>"""

TSV_HEAD = "country_name\tcountry_iso2\tweek\tcategory\tweekly_rank\tshow_title\tseason_title\tcumulative_weeks_in_top_10\n"
TSV_ROWS = [
    "New Zealand\tNZ\t2026-12-06\tTV\t1\tShow A\tShow A: Season 2\t3",
    "New Zealand\tNZ\t2026-12-06\tTV\t2\tShow B\tN/A\t1",
    "New Zealand\tNZ\t2026-11-29\tTV\t1\tShow B\tN/A\t1",
    "New Zealand\tNZ\t2026-11-29\tTV\t4\tShow A\tShow A: Season 2\t2",
    "New Zealand\tNZ\t2026-12-06\tFilms\t1\tFilm X\tN/A\t1",
    "South Korea\tKR\t2026-12-06\tTV\t1\t오징어 게임\tSquid Game: Season 3\t5",
    "Japan\tJP\t2026-12-06\tTV\t1\tOther\tN/A\t1",
    "New Zealand\tNZ\t2025-01-05\tTV\t1\tOld\tN/A\t1",
]


def test_parse_google_rss():
    items = trends.parse_google_rss(RSS)
    assert [x["q"] for x in items] == ["올블랙스", "Lorde"]
    a = items[0]
    assert a["traffic"] == "2000+" and a["pic"].startswith("https://")
    assert a["news"] == [{"title": "All Blacks name 33-player squad & new captain", "url": "https://example.com/a", "source": "RNZ"}]
    assert items[1]["news"] == []


def test_parse_netflix_latest_week_and_prev_rank():
    out = trends.parse_netflix(iter([TSV_HEAD.strip(), *TSV_ROWS]), date(2026, 12, 9))
    assert set(out) == {"NZ", "KR"}
    nz = out["NZ"]
    assert nz["week"] == "2026-12-06"
    assert [(x["title"], x["rank"], x["prev"], x["weeks"]) for x in nz["tv"]] == [("Show A", 1, 4, 3), ("Show B", 2, 1, 1)]
    assert nz["tv"][0]["season"] == "Show A: Season 2" and nz["tv"][1]["season"] == ""
    assert nz["films"][0]["title"] == "Film X" and nz["films"][0]["prev"] is None
    assert out["KR"]["tv"][0]["title"] == "오징어 게임"


def test_history_streak_and_prune():
    hist: dict = {}
    g = {"NZ": [{"q": "Lorde", "news": []}]}
    for d in ("2026-12-07", "2026-12-08", "2026-12-09"):
        trends.update_history(hist, g, d)
    trends.decorate(g, hist, "2026-12-09")
    assert g["NZ"][0]["streak"] == 3 and g["NZ"][0]["first"] == "2026-12-07"
    hist["google"]["NZ"]["old"] = {"first": "2026-10-01", "last": "2026-10-01", "days": ["2026-10-01"]}
    trends.update_history(hist, {"NZ": []}, "2026-12-09")
    assert "old" not in hist["google"]["NZ"]
    assert trends.streak(["2026-12-07", "2026-12-09"], "2026-12-09") == 1


def test_check_ai_drops_unsupported_numbers():
    x = {"q": "올블랙스", "news": [{"title": "All Blacks name 33-player squad", "url": "u", "source": "RNZ"}]}
    targets = [{"id": "NZ0", "geo": "NZ", "x": x}]
    got = trends.check_ai({"items": [{"id": "NZ0", "why": "올블랙스가 33명 명단을 발표해서", "cat": "스포츠"}]}, targets)
    assert got["NZ0"] == {"why": "올블랙스가 33명 명단을 발표해서", "cat": "스포츠"}
    got = trends.check_ai({"items": [{"id": "NZ0", "why": "2027년 월드컵 대비 명단 발표", "cat": "스포츠"}]}, targets)
    assert got["NZ0"]["why"] == ""


def test_build_with_mock_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(trends, "OUT", tmp_path / "trends.json")
    monkeypatch.setattr(trends, "HIST", tmp_path / "trends-history.json")
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("KOBIS_API_KEY", raising=False)

    def handler(req: httpx.Request) -> httpx.Response:
        if "trends.google.com" in str(req.url):
            return httpx.Response(200, text=RSS)
        if "netflix.com" in str(req.url):
            return httpx.Response(200, text=TSV_HEAD + "\n".join(TSV_ROWS) + "\n")
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        d = trends.build(datetime(2026, 12, 9, 5, tzinfo=timezone.utc), c, no_ai=True)
    assert len(d["google"]["KR"]) == 2 and d["google"]["NZ"][0]["streak"] == 1
    assert d["netflix"]["NZ"]["tv"][0]["title"] == "Show A"
    assert "youtube" not in d and "boxoffice" not in d


def test_foreign_language_searches_are_dropped_and_sorted_by_volume():
    n = lambda *t: [{"title": x, "url": "https://e.com", "source": "s"} for x in t]  # noqa: E731
    g = {"KR": [{"q": "สภาพอากาศ", "traffic": "1000+", "news": n("สภาพอากาศวันนี้")}, {"q": "평촌신도시", "traffic": "100+", "news": n("안양시, 평촌")},
                {"q": "ob-havo", "traffic": "200+", "news": n("Uzbekistan weather")}, {"q": "южная корея", "traffic": "100+", "news": n("네이버 두나무")},
                {"q": "thời tiết ngày mai", "traffic": "100+", "news": []}, {"q": "明天的天氣", "traffic": "100+", "news": []},
                {"q": "gta", "traffic": "500+", "news": n("GTA 6 출시일 발표", "GTA 6 date")}, {"q": "박병은", "traffic": "1000+", "news": n("배우 박병은 결혼")}],
         "NZ": [{"q": "kāinga ora", "traffic": "200+", "news": n("Kāinga Ora homes")}, {"q": "天气", "traffic": "500+", "news": []},
                {"q": "aston villa vs liverpool", "traffic": "2K+", "news": n("Villa v Liverpool")}, {"q": "k-pop", "traffic": "100+", "news": n("케이팝 소식")}]}
    assert trends.pick_local(g) == {"KR": 5, "NZ": 2}
    assert [x["q"] for x in g["KR"]] == ["박병은", "gta", "평촌신도시"]
    assert [x["q"] for x in g["NZ"]] == ["aston villa vs liverpool", "kāinga ora"]
