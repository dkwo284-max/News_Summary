"""논조 균형: 좋은 소식 칸 보장·날씨 특보는 날씨 카드로·해외 기사 거르기·지난 브리핑과 겹치는 기사·같은 동네 사건 묶기"""
import json
import re
from datetime import datetime, timezone

import rank
from common import Article
from dedupe import normalize_title
from main import pop_hidden
from rank import (ensure_good_news, foreign_news, heuristic_kind, heuristic_tone, load_recent, merge_same_story,
                  not_auckland, recent_repeat, same_place_incident, select)

T = datetime(2026, 12, 9, 2, tzinfo=timezone.utc)


def art(i, title, section="nz_national", score=6, kind="other", tone="neutral", desc="", url=None, source=None):
    a = Article(id=str(i), section=section, title=title, url=url or f"https://ex.nz/{i}", source=source or f"S{i}",
                published=T, description=desc, publisher_domain="rnz.co.nz")
    a.score, a.kind, a.tone = score, kind, tone
    return a


# ── 논조 휴리스틱 (AI 실패 때만 씀) ──────────────────────────

def test_heuristic_tone():
    assert heuristic_tone(art(1, "New Northcote library opens with free holiday programme")) == "positive"
    assert heuristic_tone(art(2, "Man dies after crash on Southern Motorway")) == "negative"
    assert heuristic_tone(art(3, "Council to consult on Long-term Plan")) == "neutral"
    # 좋은·나쁜 낱말이 함께면 neutral (확신이 없으면 neutral)
    assert heuristic_tone(art(4, "Rescued hikers recovering after flooding")) == "neutral"


def test_apply_row_uses_ai_tone_and_falls_back(cfg):
    a = art(1, "Man dies after crash")
    row = {"score": 6, "immigration": False, "auckland": False, "same_as": "", "junk": False, "radar": 0,
           "category": "society", "nz_related": True, "akl_topic": "", "kind": "incident", "tone": "negative"}
    rank._apply_row(a, row, cfg, "nz", {})
    assert a.tone == "negative"
    rank._apply_row(a, {**row, "tone": "mixed"}, cfg, "nz", {})   # 모르는 값 → 휴리스틱
    assert a.tone == "negative"
    assert "o" in rank._rank_schema("nz")["properties"]["r"]["items"]["required"]   # 압축 응답의 tone
    rank._apply_row(a, {**row, "tone": "positive"}, cfg, "nz", {})
    assert a.tone == "positive"


def test_weather_kind_is_narrow():
    """날씨 기사는 뉴스 목록에서 빠지므로 'weather the storm'·경제 전망(forecast) 같은 비유는 날씨가 아니다."""
    assert heuristic_kind(art(1, "Weather: Orange wind and rain warnings for South Island")) == "weather"
    assert heuristic_kind(art(2, "MetService issues 52-hour strong wind watch for Canterbury")) == "weather"
    assert heuristic_kind(art(3, "Small businesses weather the storm as spending slows")) != "weather"
    assert heuristic_kind(art(4, "Economists forecast another OCR cut in February")) != "weather"


# ── 미담 규칙 ─────────────────────────────────────────────

def test_prompt_allows_community_good_news(cfg):
    p = rank._system_prompt(cfg, "nz")
    assert "미담" not in rank.JUNK_RULE                 # 미담은 더 이상 junk 가 아님
    assert "모금 호소" in rank.JUNK_RULE and "광고" in rank.JUNK_RULE
    assert "독자가 반길 지역 소식도 false" in rank.JUNK_RULE
    assert "- tone:" in p and "4~6점" in p


# ── 좋은 소식 칸 ──────────────────────────────────────────

def _good_cfg(cfg):
    cfg = dict(cfg)
    cfg["good_news"] = {"min_per_tab": 2, "min_score": 4,
                        "tabs": [["akl_local", "akl_life"]]}
    cfg["slots"] = {"min_per_section": 2, "groups": [{"sections": ["akl_safety", "akl_local", "akl_life"], "total": 7}]}
    return cfg


def test_good_news_swaps_in_positive_and_keeps_safety(cfg):
    cfg = _good_cfg(cfg)
    safety = [art(f"s{i}", f"Ram raid {i}", score=7, kind="incident", tone="negative") for i in range(3)]
    local = [art("l1", "Council delays bus lane", score=9, tone="negative"),
             art("l2", "Road works on Dominion Rd", score=5, tone="neutral")]
    life = [art("f1", "Petrol prices rise again", score=6, tone="negative"),
            art("f2", "Supermarket queues grow", score=4, tone="negative")]
    good1 = art("g1", "Takapuna beach market returns", score=5, tone="positive")
    good2 = art("g2", "New playground opens in Mt Roskill", score=4, tone="positive")
    weak = art("g3", "Volunteers plant trees", score=3, tone="positive")       # min_score 미만 → 끌어오지 않음
    chosen = {"akl_safety": list(safety), "akl_local": list(local), "akl_life": list(life)}
    pools = {"akl_safety": safety, "akl_local": local + [good2], "akl_life": life + [good1, weak]}
    ensure_good_news(chosen, pools, cfg)
    ids = {k: [a.id for a in v] for k, v in chosen.items()}
    assert ids["akl_safety"] == ["s0", "s1", "s2"]                              # 치안은 그대로
    assert "g1" in ids["akl_life"] and "g2" in ids["akl_local"] and "g3" not in ids["akl_life"]
    assert sum(len(v) for v in chosen.values()) == 7                             # 칸 수는 그대로 (바꿔 넣기)
    assert "l1" in ids["akl_local"]                                              # 중요도 8 이상은 빼지 않음
    assert all(len(v) >= 2 for v in chosen.values())                             # 섹션 최소 칸 유지


def test_good_news_noop_when_enough(cfg):
    cfg = _good_cfg(cfg)
    chosen = {"akl_safety": [], "akl_local": [art("a", "Festival opens", tone="positive"), art("b", "Library opens", tone="positive")],
              "akl_life": [art("c", "Prices rise", tone="negative")]}
    before = {k: list(v) for k, v in chosen.items()}
    ensure_good_news(chosen, {"akl_life": [art("d", "Park opens", score=8, tone="positive")]}, cfg)
    assert chosen == before


# ── 해외 기사 ─────────────────────────────────────────────

def test_foreign_news(cfg):
    assert foreign_news(art(1, "Sydney man charged with gathering information for Chinese spy agency"), cfg)
    assert foreign_news(art(2, "Melbourne school bus driver dies after rock smashes windscreen"), cfg)
    assert foreign_news(art(3, "Explosion at chemical plant", url="https://www.nzherald.co.nz/world/explosion-at-plant/"), cfg)
    # 뉴질랜드 소식은 남긴다 (국적 낱말·뉴질랜드 지명·설명 속 뉴질랜드 단서)
    assert not foreign_news(art(4, "Australian charged after 220,000 illicit cigarettes seized in Auckland"), cfg)
    assert not foreign_news(art(5, "British backpacker missing in Tongariro National Park"), cfg)
    assert not foreign_news(art(6, "Sydney flights cancelled", desc="Air New Zealand passengers face delays"), cfg)
    assert not foreign_news(art(7, "Kiwi family stranded in Bali after volcano eruption"), cfg)
    # 12/10·12/11 규칙 선별 때 섞여 들어온 해외 기사
    assert foreign_news(art(8, "Congo schools run Ebola checks and awareness programmes to protect children"), cfg)
    assert foreign_news(art(9, "Canadian Communities Prepare Rallies To Defend Rainbow School Resources"), cfg)
    assert foreign_news(art(10, "Nvidia cuts Jensen Huang's salary to $1 a year"), cfg)
    assert foreign_news(art(11, "Tonga declares state of emergency as drought worsens"), cfg)
    assert foreign_news(art(12, "Cyclone to bring damaging winds", url="https://www.rnz.co.nz/news/pacific/1/cyclone"), cfg)
    # 뉴질랜드 단서가 있으면 유지
    assert not foreign_news(art(13, "Chinese migrant worker in Auckland denied job over English skills"), cfg)
    assert not foreign_news(art(14, "NZ commits more than $20 million as Pacific nations battle drought", url="https://www.rnz.co.nz/news/pacific/2/nz-commits"), cfg)
    assert not foreign_news(art(15, "Major banks move to lift mortgage rates after OCR hike"), cfg)
    assert not foreign_news(art(16, "Turkey prices soar ahead of Christmas"), cfg)
    assert not foreign_news(art(17, "Samoan church leaders call for calm", desc="Members of the Pasifika community gathered on Sunday"), cfg)


def test_curly_apostrophe_region_is_not_auckland(cfg):
    """'Hawke’s Bay’s biggest schools…'(둥근 따옴표)가 오클랜드 교육으로 들어가던 문제."""
    assert not_auckland(art(1, "Hawke’s Bay’s biggest and smallest schools revealed"), cfg)


# ── 지난 브리핑과 겹치는 기사 ─────────────────────────────

def _brief(items, alerts=None):
    return {"sections": {"akl_property": {"label": "부동산", "briefing": "", "items": items}},
            "extras": {"weather_alerts": alerts or []}}


def _it(title, url):
    return {"id": url[-6:], "title_ko": title, "summary_ko": ["x"], "tags": [], "importance": 6,
            "sources": [{"name": "Stuff", "url": url}], "original_title": title}


def test_recent_repeat_rules(cfg, tmp_path):
    (tmp_path / "2026-12-08.json").write_text(json.dumps(_brief([
        _it("‘Jeepers!’ The Auckland area topping the property investor list", "https://www.stuff.co.nz/home-property/361066939/jeepers"),
        _it("Covid outbreak at West Auckland rest home: One resident hospitalised, 10 test positive", "https://www.nzherald.co.nz/nz/covid-rest-home/"),
        _it("One critically injured in Waikato crash", "https://www.rnz.co.nz/news/national/1/crash"),
    ])), encoding="utf-8")
    (tmp_path / "2026-12-05.json").write_text(json.dumps(_brief([_it("Old story from long ago", "https://ex.nz/old-story")])), encoding="utf-8")
    recent = load_recent(tmp_path, "2026-12-09", cfg)
    # 같은 URL (추적 꼬리표·www 차이는 무시)
    assert recent_repeat(art(1, "Totally different title", url="https://stuff.co.nz/home-property/361066939/jeepers?utm_source=rss"), recent)
    # 거의 같은 제목 (다른 주소: Google 뉴스 링크 등)
    assert recent_repeat(art(2, "‘Jeepers!’ The Auckland area topping New Zealand’s property investor list"), recent)
    # 핵심어 4개 이상이 겹치고 짧은 쪽의 80% 이상
    assert recent_repeat(art(3, "One hospitalised amid Covid outbreak at West Auckland rest home"), recent)
    # 다른 사고(지역·도로만 다른 제목)는 남긴다
    assert not recent_repeat(art(4, "One person critically injured in three-car crash on Southern Motorway"), recent)
    # recent_days(3일) 밖의 브리핑은 보지 않는다
    assert not recent_repeat(art(5, "Old story from long ago"), recent)


def test_select_drops_repeats_and_foreign(cfg):
    items = [art("r1", "Council report examines Auckland's future energy needs as it grows", section="nz_auckland"),
             art("f1", "Sydney man charged with gathering information for Chinese spy agency"),
             art("n1", "Government announces new apprenticeship fund for trades")]
    t = "Council report examines Auckland's future energy needs as it grows"
    recent = {"urls": set(), "titles": [(normalize_title(t), rank._keys(t))]}
    chosen = select(items, cfg, None, T, recent=recent)
    ids = {a.id for k, v in chosen.items() for a in v}
    assert "n1" in ids and "r1" not in ids and "f1" not in ids


# ── 같은 동네 사건 ────────────────────────────────────────

def test_same_place_incident_merges_avondale_pair():
    places = re.compile(r"(?<![A-Za-z])(Avondale|Rosedale|Henderson)(?![A-Za-z])")
    a = art(1, "Police helicopter tracks woman after alleged assault and property damage in Avondale", section="nz_auckland",
            kind="incident", score=6)
    b = art(2, "Woman charged with threats to kill over Auckland property damage", section="nz_auckland", kind="incident", score=5,
            desc="A 27-year-old woman will appear in court after an incident in Avondale on Monday.")
    c = art(3, "Man charged over property damage in Henderson", section="nz_auckland", kind="incident", score=5,
            desc="Police were called to a Henderson address.")
    assert same_place_incident(a, b, places)
    assert not same_place_incident(a, c, places)          # 다른 동네
    merged = merge_same_story([a, b, c], 85, 0, places)
    assert len(merged) == 2 and {x.id for x in merged} == {"1", "3"}
    assert b.title in next(x for x in merged if x.id == "1").related


def test_akl_places_reads_census_names(cfg):
    rx = rank.akl_places(cfg)
    assert rx is not None
    found = set(rx.findall("Fire at RV repairs business in Auckland's Rosedale; earlier, police in Avondale"))
    assert {"Rosedale", "Avondale"} <= found and "Auckland" not in found


# ── 날씨 특보 → 날씨 카드 ──────────────────────────────────

def test_weather_goes_to_hidden_section(cfg):
    items = [art("w1", "Weather: Orange wind and rain warnings for South Island", kind="weather", score=6),
             art("w2", "Heavy rain watch for Auckland this weekend", section="nz_auckland", kind="weather", score=6),
             art("n1", "Government announces new apprenticeship fund for trades")]
    chosen = select(items, cfg, None, T)
    news = {a.id for k, v in chosen.items() if k != "nz_weather" for a in v}
    assert {"w1", "w2"} <= {a.id for a in chosen["nz_weather"]} and not news & {"w1", "w2"} and "n1" in news


def test_pop_hidden_moves_weather_to_alerts(cfg):
    a = art("w2", "Heavy rain watch for Auckland", section="nz_auckland", kind="weather")
    a.is_auckland = True
    b = art("w1", "Orange wind warnings for South Island", kind="weather")
    item = lambda x, t: {"id": x.id, "title_ko": t, "summary_ko": ["요약"], "tags": [], "importance": 6,
                         "sources": [{"name": "RNZ", "url": f"https://rnz.co.nz/{x.id}"}], "original_title": x.title}
    sections = {"nz_society": {"label": "사회", "briefing": "", "items": []},
                "nz_weather": {"label": "기상 특보", "briefing": "", "items": [item(a, "오클랜드 호우 주의보"), item(b, "남섬 강풍 경보")]}}
    alerts = pop_hidden(sections, cfg, {"nz_weather": [a, b]})
    assert "nz_weather" not in sections and [x["title_ko"] for x in alerts] == ["오클랜드 호우 주의보", "남섬 강풍 경보"]
    assert [x["auckland"] for x in alerts] == [True, False] and alerts[0]["sources"][0]["url"].startswith("https://")


def test_pop_hidden_translates_english_alert_and_puts_auckland_first(cfg):
    """AI 요약이 실패해 영어로 남은 특보: 규칙으로 만든 한국어 제목 + 원문 보존, 오클랜드가 맨 앞."""
    a = art("w1", "Orange wind warnings for South Island", kind="weather")
    b = art("w2", "Heavy rain watch for Auckland", section="nz_auckland", kind="weather")
    b.is_auckland = True
    item = lambda x: {"id": x.id, "title_ko": x.title, "summary_ko": ["-"], "tags": [], "importance": 6,
                      "sources": [{"name": "RNZ", "url": f"https://rnz.co.nz/{x.id}"}], "original_title": x.title}
    alerts = pop_hidden({"nz_weather": {"label": "기상 특보", "briefing": "", "items": [item(a), item(b)]}}, cfg, {"nz_weather": [a, b]})
    assert [x["title_ko"] for x in alerts] == ["오클랜드: 폭우 주의보", "남섬: 바람 경보"]
    assert all(x["rule"] and x["original_title"] for x in alerts) and alerts[0]["auckland"] is True
