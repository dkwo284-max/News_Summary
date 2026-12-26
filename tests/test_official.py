"""이민성 공식 발표가 아침 브리핑에서 빠지지 않는지, 옛 규정 개정문이 새 글처럼 오르지 않는지"""
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import imm_live as L
import rank
from common import Article
from dedupe import dedupe

NOW = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)      # NZ 12-19 03:00
HOME = """<main><a href="/about-us/news-centre/issue-with-privacy-act-requests/"><span>18 Dec 2026</span><h3>Issue with Privacy Act requests</h3><p>Some individuals received incomplete information.</p></a>
<a href="/about-us/news-centre/vac-service-fee-increases-in-january-2027/"><span>15 Dec 2026</span><h3>VAC service fee increases in January 2027</h3><p>From 1 January 2027 the service fee is changing.</p></a>
<a href="/about-us/news-centre/an-older-post/"><span>2 Dec 2026</span><h3>An older post</h3><p>Old.</p></a></main>"""


def _art(title, url, hours=10, **k):
    return Article(id=url[-12:], section=k.pop("section", "nz_immigration"), title=title, url=url, source=k.pop("source", "Google"), published=NOW - timedelta(hours=hours),
                   feed_id=k.pop("feed_id", "inz_news"), publisher_domain=k.pop("domain", "immigration.govt.nz"), **k)


def _client(home=HOME, circ=None):
    asked = []

    def h(r):
        u = str(r.url)
        asked.append(u)
        if u == "https://www.immigration.govt.nz/":
            return httpx.Response(200, text=home, headers={"content-type": "text/html"}) if home else httpx.Response(403)
        for no in circ or {}:
            if no in u:
                return httpx.Response(200, content=b"%PDF-" + no.encode())
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(h)), asked


def test_official_posts_are_added_and_old_circulars_dropped(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(L, "pdf_text", lambda raw, pages=4: "25 May 2026\nAmendment Circular No. 2026-12\nDescription of changes\nOld.")
    (tmp_path / L.LIVE_FILE).write_text(json.dumps({"items": [
        {"id": "c2026-43", "kind": "official", "src": "circ", "no": "2026-43", "title_en": "Skilled migrant wage threshold updated", "line_en": "The median wage changes.", "url": "https://www.immigration.govt.nz/x/Amendment-Circular-2026-43.pdf",
         "date": "2026-12-18", "when": "2026-12-18T01:00:00Z", "tm": True},
        {"id": "e1", "kind": "expert", "src": "eiglaw", "title_en": "Law firm post", "url": "https://eiglaw.com/a", "date": "2026-12-18", "when": "2026-12-18T01:00:00Z", "tm": True}]}), encoding="utf-8")
    client, asked = _client(circ={"2026-12"})
    google = [_art("Amendment Circular No. 2026-12", "https://news.google.com/a1", 17), _art("Amendment Circular No. 2026-43", "https://news.google.com/a2", 3),
              _art("VAC service fee increases in January 2027", "https://news.google.com/a3", 60), _art("Other news", "https://x.nz/b", domain="x.nz")]
    out = L.add_official(google, cfg, tmp_path, NOW, client)
    pins = [a for a in out if a.pinned]
    assert [a.title for a in pins] == ["Skilled migrant wage threshold updated", "Issue with Privacy Act requests"]      # 72시간이 지난 글은 보장하지 않음
    assert all(a.url.startswith("https://www.immigration.govt.nz/") and a.source == "Immigration New Zealand" for a in pins)
    assert [a.title for a in out if not a.pinned] == ["VAC service fee increases in January 2027", "Other news"]
    assert sum("2026-12.pdf" in u.lower() or "2026-12" in u for u in asked) == 1 and not any("2026-43" in u for u in asked)     # 날짜를 이미 아는 개정문은 다시 받지 않음


def test_official_posts_without_live_file_or_home(cfg, tmp_path):
    client, _ = _client(home=None)
    keep = [_art("Something", "https://x.nz/b", domain="x.nz")]
    assert L.add_official(keep, cfg, tmp_path, NOW, client) == keep
    client, _ = _client(home=None)
    assert L.add_official([_art("Amendment Circular 2026-12", "https://news.google.com/a1")], cfg, tmp_path, NOW, client) == []     # 날짜를 확인 못 하면 싣지 않음


def test_pinned_survives_merge_and_low_scores(cfg):
    pin = replace(_art("VAC service fee increases in January 2027", "https://www.immigration.govt.nz/a/"), pinned=True, source="Immigration New Zealand")
    law = _art("New Zealand VAC Service Fee Increases in January 2027", "https://eiglaw.com/vac", source="EIG Law", domain="eiglaw.com", description="long " * 40, feed_id="eig")
    one = dedupe([law, pin], cfg["dedupe"]["title_similarity"])
    assert len(one) == 1 and one[0].pinned and one[0].url.startswith("https://www.immigration.govt.nz/") and "EIG Law" in [s.name for s in one[0].sources]
    rank._configure(cfg)
    others = [replace(_art(f"Visa rule story number {i}", f"https://s{i}.nz/x", source=f"S{i}", domain=f"s{i}.nz"), score=8, radar_score=9) for i in range(8)]
    pin.score, pin.radar_score = 2, 0            # AI 채점이 실패한 날의 낮은 규칙 점수
    top = rank._top_radar([*others, pin], 6, 5)
    assert len(top) == 6 and pin in top and top[-1] is pin
    many = [replace(pin, id=f"p{i}", url=f"https://www.immigration.govt.nz/{i}/") for i in range(5)]
    assert sum(a.pinned for a in rank._top_radar([*others, *many], 6, 5)) == rank.PIN_MAX
    # 스냅샷에도 남아 재선별 때도 보장된다
    assert rank.from_snap(rank.snap_row(pin)).pinned and not rank.from_snap(rank.snap_row(law)).pinned


def test_pinned_only_until_it_has_been_in_a_brief(cfg):
    pin = replace(_art("VAC service fee increases in January 2027", "https://www.immigration.govt.nz/a/"), pinned=True, source="Immigration New Zealand")
    seen = {"urls": {"https://immigration.govt.nz/a"}, "titles": []}
    by, _ = rank.prepare([replace(pin)], cfg, NOW, seen)
    assert by["nz_immigration"] and not by["nz_immigration"][0].pinned
    by, _ = rank.prepare([replace(pin)], cfg, NOW, None)
    assert by["nz_immigration"][0].pinned


@pytest.mark.parametrize("title,no", [("Amendment Circular No. 2026-12", "2026-12"), ("Immigration Instructions: Amendment Circular 2026/7", "2026-07"), ("Circular economy visa", None)])
def test_circular_title(title, no):
    m = L.CIRC_TITLE.search(title)
    assert (f"{m.group(1)}-{int(m.group(2)):02d}" if m else None) == no
