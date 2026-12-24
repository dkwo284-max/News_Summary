from datetime import datetime, timezone

import httpx

from fetch import _split_google_title, fetch_all, fetch_feed, parse_feed
from make_fixtures import FIXTURE_NOW

FEED = {"id": "t", "name": "Test", "section": "nz_national", "google_news": False, "fallbacks": []}

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Fresh &amp; new</title><link>https://a.example/1</link><description>&lt;p&gt;Hello &lt;b&gt;world&lt;/b&gt;&lt;/p&gt;</description>
<pubDate>Thu, 15 Oct 2026 20:00:00 GMT</pubDate></item>
<item><title>Too old</title><link>https://a.example/2</link><pubDate>Mon, 12 Oct 2026 20:00:00 GMT</pubDate></item>
<item><title>No date</title><link>https://a.example/3</link></item>
</channel></rss>"""


def test_parse_filters_by_age_and_cleans_html():
    items = parse_feed(RSS, FEED, FIXTURE_NOW, 24, 30)
    assert [a.title for a in items] == ["Fresh & new"]
    assert items[0].description == "Hello world"
    assert items[0].published == datetime(2026, 10, 15, 20, tzinfo=timezone.utc)


def test_max_items_per_feed():
    many = "".join(
        f"<item><title>T{i}</title><link>https://a.example/{i}</link><pubDate>Thu, 15 Oct 2026 20:00:00 GMT</pubDate></item>"
        for i in range(50)
    )
    items = parse_feed(f"<rss><channel>{many}</channel></rss>", FEED, FIXTURE_NOW, 24, 30)
    assert len(items) == 30


def test_google_news_title_split():
    title, pub = _split_google_title("금리 동결 결정 - 매일경제", {"source": {"title": "매일경제"}})
    assert (title, pub) == ("금리 동결 결정", "매일경제")
    title, pub = _split_google_title("Heavy rain warning - MetService", {})
    assert (title, pub) == ("Heavy rain warning", "MetService")


def _client(routes):
    def handler(request):
        status, body = routes.get(str(request.url), (404, ""))
        return httpx.Response(status, content=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fallback_used_when_primary_dead():
    feed = {**FEED, "url": "https://dead.example/rss", "fallbacks": ["https://alt.example/rss"]}
    client = _client({"https://dead.example/rss": (500, ""), "https://alt.example/rss": (200, RSS)})
    items, used, err = fetch_feed(client, feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30})
    assert used == "https://alt.example/rss" and err is None and len(items) == 1


def test_all_urls_dead_reports_error():
    feed = {**FEED, "url": "https://dead.example/rss", "fallbacks": []}
    items, used, err = fetch_feed(_client({}), feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30})
    assert items == [] and used is None and "404" in err


def test_one_broken_feed_does_not_stop_others(cfg, fixtures_dir):
    articles, failures, stats = fetch_all(cfg, FIXTURE_NOW, fixtures_dir)
    failed = {f["id"] for f in failures}
    assert "hani_society" in failed  # 망가진 XML
    assert articles, "다른 피드의 기사는 수집되어야 함"
    assert all("오래된" not in a.title for a in articles)


def test_yonhap_byline_stripped():
    rss = """<rss><channel><item><title>제목</title><link>https://y.example/1</link>
<description>(서울=연합뉴스) 한지은 이민영 기자 = 15일 국정감사에서 공방이 오갔다.</description>
<pubDate>Thu, 15 Oct 2026 20:00:00 GMT</pubDate></item></channel></rss>"""
    items = parse_feed(rss, FEED, FIXTURE_NOW, 24, 30)
    assert items[0].description == "15일 국정감사에서 공방이 오갔다."


def test_google_news_detected_from_fallback_url():
    rss = """<rss><channel><item><title>Rents rise again - Stuff</title><link>https://news.google.com/rss/articles/x</link>
<description>&lt;a href="x"&gt;Rents rise again&lt;/a&gt; Stuff</description><pubDate>Thu, 15 Oct 2026 20:00:00 GMT</pubDate></item></channel></rss>"""
    items = parse_feed(rss, FEED, FIXTURE_NOW, 24, 30, url="https://news.google.com/rss/search?q=site:stuff.co.nz")
    assert items[0].title == "Rents rise again" and items[0].source == "Stuff" and items[0].description == ""


def test_publisher_domain_from_google_source_and_link():
    rss = """<rss><channel><item><title>Visa news - Vietnam.vn</title><link>https://news.google.com/rss/articles/x</link>
<source url="https://www.vietnam.vn">Vietnam.vn</source><pubDate>Thu, 15 Oct 2026 20:00:00 GMT</pubDate></item></channel></rss>"""
    g = parse_feed(rss, {**FEED, "google_news": True}, FIXTURE_NOW, 24, 30)
    assert g[0].publisher_domain == "vietnam.vn" and g[0].source == "Vietnam.vn"
    d = parse_feed(RSS, FEED, FIXTURE_NOW, 24, 30)
    assert d[0].publisher_domain == "a.example"


# ── 구글 뉴스 줄 세우기·재시도·캐시 ──
from fetch import GoogleGate  # noqa: E402

G1 = "https://news.google.com/rss/search?q=a"


def _seq_client(seq):
    """같은 주소에 차례로 다른 응답(seq: [(status, body), ...])."""
    calls = []

    def handler(request):
        calls.append(str(request.url))
        st, body = seq[min(len(calls) - 1, len(seq) - 1)]
        return httpx.Response(st, content=body)
    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_google_gate_retries_after_429():
    client, calls = _seq_client([(429, ""), (200, RSS)])
    waits = []
    gate = GoogleGate(gap=0, retries=2, backoff=(5.0,), sleep=waits.append)
    feed = {**FEED, "url": G1}
    items, used, err = fetch_feed(client, feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30}, gate)
    assert err is None and len(items) == 1 and len(calls) == 2
    assert 5.0 in waits and gate.hits_429 == 1


def test_google_gate_respects_wait_budget():
    client, calls = _seq_client([(429, "")])
    gate = GoogleGate(gap=0, retries=5, backoff=(30.0,), wait_budget=40, sleep=lambda s: None)
    feed = {**FEED, "url": G1}
    items, used, err = fetch_feed(client, feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30}, gate)
    assert items == [] and "429" in err
    assert len(calls) == 2   # 첫 시도 + 30초 기다린 재시도 1번, 다음 30초는 한도(40초) 초과라 포기


def test_non_google_url_tried_before_google_fallback():
    feed = {**FEED, "url": G1, "fallbacks": ["https://direct.example/rss"]}
    client, calls = _seq_client([(200, RSS)])
    items, used, err = fetch_feed(client, feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30})
    assert used == "https://direct.example/rss" and calls == ["https://direct.example/rss"]


def test_blocked_feed_uses_recent_cache(tmp_path):
    feed = {**FEED, "url": "https://a.example/rss"}
    ok = _client({"https://a.example/rss": (200, RSS)})
    fetch_feed(ok, feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30}, cache_dir=tmp_path)
    items, used, err = fetch_feed(_client({}), feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30}, cache_dir=tmp_path)
    assert err is None and used.startswith("cache:") and len(items) == 1


def test_stale_cache_ignored(tmp_path):
    from datetime import timedelta
    feed = {**FEED, "url": "https://a.example/rss"}
    ok = _client({"https://a.example/rss": (200, RSS)})
    fetch_feed(ok, feed, FIXTURE_NOW - timedelta(hours=60), {"lookback_hours": 24, "max_items_per_feed": 30}, cache_dir=tmp_path)
    items, used, err = fetch_feed(_client({}), feed, FIXTURE_NOW, {"lookback_hours": 24, "max_items_per_feed": 30}, cache_dir=tmp_path)
    assert items == [] and used is None and err


def test_outlet_name_cleans_urls_but_keeps_real_names():
    from common import outlet_name
    assert outlet_name("https://awaaz.co.nz/") == "awaaz.co.nz" and outlet_name("www.howickpost.co.nz") == "howickpost.co.nz"
    assert outlet_name("https://franklintimes.co.nz/") == "Franklin Times" and outlet_name("m.news.sbs.co.kr") == "SBS 뉴스"
    assert outlet_name("www.dt.co.kr") == "디지털타임스" and outlet_name("futurefive.co.nz") == "FutureFive"
    for real in ("Interest.co.nz", "Vietnam.vn", "Times.co.nz", "awaaz.co.nz", "한국무역협회-KITA.NET", "NZ Herald", "Investing.com 한국어"):
        assert outlet_name(real) == real


def test_parse_feed_uses_clean_outlet_name():
    rss = """<rss><channel><item><title>Work visa change - https://awaaz.co.nz/</title><link>https://news.google.com/rss/articles/x</link>
<source url="https://awaaz.co.nz">https://awaaz.co.nz/</source><pubDate>Thu, 15 Oct 2026 20:00:00 GMT</pubDate></item></channel></rss>"""
    g = parse_feed(rss, {**FEED, "google_news": True}, FIXTURE_NOW, 24, 30)
    assert g[0].source == "awaaz.co.nz" and g[0].title == "Work visa change"
