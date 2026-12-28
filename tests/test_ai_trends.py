"""AI 트렌드 수집: Google 뉴스 RSS 파싱, LMArena 행 해석·순위 변화, AI 응답 검증, 전체 조립(네트워크 없이)"""
import json
import re
from datetime import datetime, timezone

import httpx
import pytest

import ai_trends as at

NOW = datetime(2026, 12, 17, 1, 0, tzinfo=timezone.utc)  # NZ 12-17 14:00


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """검색 간격·재시도 대기를 실제로 기다리지 않고 기록만"""
    waits: list[float] = []
    monkeypatch.setattr(at, "SLEEP", waits.append)
    return waits


def rss(*items: tuple[str, str, str, str]) -> str:
    """(제목, 출처, 날짜 RFC822, 링크 꼬리) → Google 뉴스 RSS 비슷한 XML"""
    body = "".join(
        f"<item><title>{t} - {s}</title><link>https://news.google.com/rss/articles/{k}?oc=5</link>"
        f"<pubDate>{d}</pubDate><description>&lt;a href=\"https://news.google.com/rss/articles/{k}\"&gt;{t}&lt;/a&gt;"
        f"&amp;nbsp;&amp;nbsp;&lt;font color=\"#6f6f6f\"&gt;{s}&lt;/font&gt;</description>"
        f"<source url=\"https://example.com\">{s}</source></item>"
        for t, s, d, k in items)
    return f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'


ANTH = rss(
    ("Anthropic launches Claude Opus 5 with 80.9% on SWE-bench Verified", "Reuters", "Tue, 15 Dec 2026 10:00:00 GMT", "a1"),
    ("Anthropic raises $13 billion at $183 billion valuation", "CNBC", "Mon, 14 Dec 2026 09:00:00 GMT", "a2"),
    ("Stocks to watch this week", "Yahoo", "Mon, 14 Dec 2026 08:00:00 GMT", "a3"),            # 회사 이름 없음 → 제외
    ("Anthropic old news", "Old", "Mon, 30 Nov 2026 08:00:00 GMT", "a4"),                      # 7일 지남 → 제외
)


def arena_json(rows: list[dict], total: int | None = None) -> dict:
    return {"features": [], "rows": [{"row_idx": i, "row": r, "truncated_cells": []} for i, r in enumerate(rows)],
            "num_rows_total": total if total is not None else len(rows), "num_rows_per_page": 100, "partial": False}


def row(model, org, rank, rating, cat="overall", d="2026-12-12", votes=1000):
    return {"model_name": model, "organization": org, "license": "Proprietary", "rating": rating, "rank": rank,
            "category": cat, "vote_count": votes, "leaderboard_publish_date": d}


def test_parse_feed_filters_name_window_and_source():
    out = at.parse_feed(ANTH, "anthropic", r"anthropic|claude", NOW)
    assert [x["title"] for x in out] == ["Anthropic launches Claude Opus 5 with 80.9% on SWE-bench Verified",
                                       "Anthropic raises $13 billion at $183 billion valuation"]
    a = out[0]
    assert a["source"] == "Reuters" and a["desc"] == "" and a["co"] == "anthropic"
    assert a["date"] == "2026-12-15" and a["url"].startswith("https://news.google.com/")
    assert len(a["id"]) == 12


def test_parse_arena_picks_category_sorts_and_dedupes():
    data = arena_json([row("b", "OpenAI", 2, 1480.4), row("a", "Google", 1, 1501.2), row("a", "Google", 1, 1501.2),
                       row("c", "xAI", 1, 1490, cat="coding"), row("bad", "X", None, 1400), row("d", "DeepSeek", 3, "1470.6")])
    rows, asof = at.parse_arena(data, "overall", 10)
    assert [(x["model"], x["rank"], x["score"]) for x in rows] == [("a", 1, 1501), ("b", 2, 1480), ("d", 3, 1471)]
    assert rows[0]["org"] == "Google" and rows[0]["votes"] == 1000 and asof == "2026-12-12"
    rows2, _ = at.parse_arena(data, "coding", 10)
    assert [x["model"] for x in rows2] == ["c"]


def test_change_against_older_snapshot():
    snaps = [{"asof": "2026-11-28", "ranks": {"a": 3}}, {"asof": "2026-12-05", "ranks": {"a": 2, "b": 1}},
             {"asof": "2026-12-10", "ranks": {"a": 1}}]  # 12-10 은 5일이 안 지나 비교 대상 아님
    rows = [{"model": "a", "rank": 1}, {"model": "b", "rank": 2}, {"model": "c", "rank": 3}]
    out, prev = at.with_change(rows, snaps, "2026-12-12")
    assert prev == "2026-12-05"
    assert [(x["model"], x["d"], x["new"]) for x in out] == [("a", 1, False), ("b", -1, False), ("c", None, True)]
    first, p0 = at.with_change(rows, [], "2026-12-12")
    assert p0 == "" and all(x["d"] is None and not x["new"] for x in first)
    snaps2 = at.remember_snapshot(snaps, "2026-12-12", rows, keep=3)
    assert [s["asof"] for s in snaps2] == ["2026-12-05", "2026-12-10", "2026-12-12"] and snaps2[-1]["ranks"]["c"] == 3


def test_parse_feed_until_drops_later_days():
    out = at.parse_feed(ANTH, "anthropic", r"anthropic|claude", NOW, days=7, until=at.date(2026, 12, 14))
    assert [x["date"] for x in out] == ["2026-12-14"]


def test_spread_takes_each_day_in_turn():
    items = [{"id": f"{d}-{n}", "date": f"2026-12-{d}"} for n, d in enumerate((16, 16, 16, 16, 12, 12, 10))]
    out = at.spread(items, 5)
    assert [x["id"] for x in out] == ["16-0", "12-4", "10-6", "16-1", "12-5"]  # 날짜마다 RSS 순서대로 한 건씩


def test_company_of_maps_topic_titles():
    assert at.company_of("Google adds agent mode to Chrome") == "google"
    assert at.company_of("OpenAI's Skydive agent can use your Mac") == "openai"
    assert at.company_of("Salesforce unveils new AI agents") == "etc"
    assert at.company_of("Moonshot AI") == "moonshot" and at.company_of("Meta") == "meta"


def test_check_triage_validates_fields():
    items = at.parse_feed(ANTH, "anthropic", r"anthropic|claude", NOW)
    a, b = items
    r = {"items": [
        {"id": a["id"], "relevant": True, "type": "weird", "imp": 9, "event": "Anthropic Opus 5 Launch!!", "new_info": True,
         "tags": ["coding_agent", "nope", "coding_agent", "reasoning", "compute", "funding"], "new_tag": "에이전트 2배 경쟁", "org": "Anthropic <b>"},
        {"id": b["id"], "relevant": False, "type": "business", "imp": 2, "event": "", "new_info": False, "tags": [], "new_tag": "", "org": ""},
        {"id": "nope", "relevant": True}]}
    got = at.check_triage(r, items)
    g = got[a["id"]]
    assert g["type"] == "other" and g["imp"] == 3 and g["event"] == "anthropic-opus-5-launch" and g["new_info"] is True
    assert g["tags"] == ["coding_agent", "reasoning", "compute"]
    assert "new_tag" not in g                         # 기사에 없는 숫자(2) → 버림(빈 값은 저장 안 함)
    assert g["org"] == "Anthropic b"
    assert got[b["id"]] == {"relevant": False, "event": f"anthropic-{b['id']}"} and "nope" not in got


class FakeLLM:
    """task 별 응답 함수: {"rank": f(user), "summary": f(user)}"""
    def __init__(self, **replies):
        self.replies, self.calls, self.requests, self.users = replies, [], 0, {}

    def json_call(self, **kw):
        self.calls.append(kw["task"])
        self.requests += 1
        self.last = kw
        self.users[kw["task"]] = kw["user"]
        return self.replies[kw["task"]](kw["user"])


ITEM_RX = re.compile(r"^\[(\w+)\] \((?:co=(\w+) )?[^)]*\)(?: \[요약 필요\])? (.*)$", re.M)


def prompt_items(user: str) -> list[tuple[str, str, str]]:
    """프롬프트의 [id] (회사, ...) 제목 줄 → [(id, co 또는 '', 제목)]"""
    return [(m.group(1), m.group(2) or "", m.group(3)) for m in ITEM_RX.finditer(user)]


def triage_by_title(rules: dict[str, dict]):
    """제목에 rules 의 열쇠말이 있으면 그 필드로, 없으면 관련 없음"""
    def reply(user):
        out = []
        for i, _co, title in prompt_items(user):
            f = next((v for k, v in rules.items() if k.lower() in title.lower()), None)
            base = {"id": i, "relevant": False, "type": "other", "imp": 1, "event": "", "new_info": False, "tags": [], "new_tag": "", "org": ""}
            out.append({**base, "relevant": True, **f} if f else base)
        return {"items": out}
    return reply


def detail_all(user):
    its = prompt_items(user)
    need = [i for i, _c, _t in its if f"[{i}]" in user and re.search(rf"^\[{i}\][^\n]*\[요약 필요\]", user, re.M)]
    cos = sorted({c for _i, c, _t in its if c})
    return {"week_ko": "이번 주는 에이전트 경쟁이 뜨거웠다.",
            "items": [{"id": i, "title_ko": "한국어 제목", "summary_ko": "요약", "why_ko": "이유", "claims": []} for i in need],
            "co_lines": [{"co": c, "line": f"{c} 한 줄"} for c in cos] + [{"co": "nope", "line": "x"}],
            "trends": [{"title": "에이전트 경쟁", "text": "여러 회사가 컴퓨터 조작 에이전트를 냈다.", "ids": [its[0][0], "zzz"]},
                       {"title": "근거 없음", "text": "x", "ids": ["zzz"]}]}


def test_apply_triage_caches_and_keeps_korean():
    items = at.parse_feed(ANTH, "anthropic", r"anthropic|claude", NOW)
    a, b = items
    hist = {"seen": {a["id"]: {"date": a["date"], "relevant": True, "title_ko": "예전 제목", "type": "model", "imp": 2, "retried": True}}}
    llm = FakeLLM(rank=triage_by_title({"Opus 5": {"type": "model", "imp": 3, "event": "anthropic-opus-5", "new_info": True,
                                                   "tags": ["coding_agent"]},
                                        "raises": {"type": "business", "imp": 2, "event": "anthropic-funding", "new_info": True}}))
    assert at.apply_triage(items, hist, llm, at.date(2026, 12, 17)) == 2
    g = hist["seen"][a["id"]]
    assert g["title_ko"] == "예전 제목" and g["event"] == "anthropic-opus-5" and g["imp"] == 3 and g["ko_tries"] == 1
    assert "[지난 사건]" in llm.last["user"] and llm.last["task"] == "rank"
    assert at.apply_triage(items, hist, llm, at.date(2026, 12, 17)) == 0 and llm.calls == ["rank"]  # 분류한 기사는 다시 묻지 않음


def _it(i, co, d, title=None, src="S"):
    return {"id": i, "co": co, "date": d, "title": title or i, "source": src, "url": "https://x/" + i, "desc": ""}


def test_cluster_novelty_and_scores():
    today = at.date(2026, 12, 17)
    items = [_it("n1", "openai", "2026-12-14", src="Verge"), _it("n2", "openai", "2026-12-15", src="CNBC"),
             _it("r1", "anthropic", "2026-12-16"), _it("f1", "anthropic", "2026-12-15"), _it("s1", "google", "2026-12-16"),
             _it("e1", "etc", "2026-12-16"), _it("e2", "etc", "2026-12-15"), _it("u1", "etc", "2026-12-15")]
    seen = {"n1": {"relevant": True, "event": "openai-skydive", "imp": 2, "new_info": True, "type": "agent", "tags": ["computer_use"]},
            "n2": {"relevant": True, "event": "openai-skydive", "imp": 2, "new_info": True, "type": "agent", "tags": ["computer_use"]},
            "r1": {"relevant": True, "event": "anthropic-funding", "imp": 3, "new_info": False, "type": "business"},
            "f1": {"relevant": True, "event": "anthropic-court", "imp": 2, "new_info": True, "type": "policy"},
            "s1": {"relevant": True, "event": "google-same-week", "imp": 2, "new_info": False, "type": "model"},
            "e1": {"relevant": True, "event": "msft-agents", "imp": 2, "new_info": True, "type": "agent", "org": "Microsoft"},
            "e2": {"relevant": True, "event": "gemini-in-chrome", "imp": 2, "new_info": True, "type": "product", "org": "Google"}}
    hist = {"events": {"anthropic-funding": {"co": "anthropic", "first": "2026-12-03", "last": "2026-12-05", "shown": ["2026-12-06"]},
                       "anthropic-court": {"co": "anthropic", "first": "2026-12-02", "last": "2026-12-04", "shown": []},
                       "google-same-week": {"co": "google", "first": "2026-12-12", "last": "2026-12-16", "shown": ["2026-12-16"]}}}
    cl = {c["key"]: c for c in at.cluster_events(items, seen, hist, today, 7)}
    assert set(cl) == {"openai-skydive", "anthropic-funding", "anthropic-court", "google-same-week", "msft-agents", "gemini-in-chrome"}
    sky = cl["openai-skydive"]
    assert sky["novel"] == "new" and sky["related"] == 2 and sky["rep"]["id"] == "n1" and sky["srcs"] == ["CNBC"]
    assert cl["anthropic-funding"]["novel"] == "repeat" and cl["anthropic-court"]["novel"] == "follow"
    assert cl["google-same-week"]["novel"] == "new"       # 어제 같은 판에서 보여 준 것은 반복 아님
    assert cl["msft-agents"]["co"] == "etc" and cl["msft-agents"]["org"] == "Microsoft"
    assert cl["gemini-in-chrome"]["co"] == "google"       # 기타 기업 기사라도 주인공이 추적 회사면 그 회사
    # 새 사건(중요도 2, 2건) > 후속(2) > 반복(중요도 3)
    assert sky["score"] > cl["anthropic-court"]["score"] > cl["anthropic-funding"]["score"]
    assert cl["anthropic-funding"]["score"] < cl["google-same-week"]["score"]


def test_select_clusters_caps_and_limits_repeats():
    def c(key, co, score, novel="new"):
        return {"key": key, "co": co, "score": score, "novel": novel}
    cls = [c("r1", "openai", 9, "repeat"), c("r2", "openai", 8, "repeat"), c("o1", "openai", 7), c("o2", "openai", 6), c("o3", "openai", 5)]
    cls += [c(f"e{i}", "etc", 4 - i * 0.1) for i in range(8)]
    sel, rest = at.select_clusters(cls)
    assert [x["key"] for x in sel if x["co"] == "openai"] == ["r1", "o1", "o2"]  # 반복은 1건까지, 회사당 3건
    assert len([x for x in sel if x["co"] == "etc"]) == at.KEEP_ETC and {x["key"] for x in rest} >= {"r2", "o3", "e6", "e7"}


def test_check_detail_validates_text_lines_and_trends():
    a = _it("a1", "anthropic", "2026-12-15", "Anthropic buys $17 billion of chips")
    b = _it("b1", "openai", "2026-12-14", "OpenAI launches Skydive agent")
    sel = [{"key": "k1", "co": "anthropic", "rep": a, "items": [a]}, {"key": "k2", "co": "openai", "rep": b, "items": [b]}]
    r = {"week_ko": "칩 구매가 2배 늘었다.", "items": [
        {"id": "a1", "title_ko": "앤트로픽, 170억 달러 칩 구매", "summary_ko": "180억 달러", "why_ko": "이유", "claims": []},
        {"id": "b1", "title_ko": "오픈AI 스카이다이브", "summary_ko": "s", "why_ko": "w", "claims": []}],
        "co_lines": [{"co": "anthropic", "line": "170억 달러어치 칩 확보"}, {"co": "openai", "line": "3개 에이전트"}, {"co": "x", "line": "y"}],
        "trends": [{"title": "에이전트", "text": "오픈AI가 에이전트를 냈다.", "ids": ["b1", "b1", "zz"]}, {"title": "t", "text": "x", "ids": ["zz"]}]}
    items, lines, trends, week = at.check_detail(r, sel, {"a1"})
    assert items == {"a1": {"title_ko": "앤트로픽, 170억 달러 칩 구매", "summary_ko": "", "why_ko": "이유", "claims": []}}  # b1 은 요약 대상 아님
    assert lines == {"anthropic": "170억 달러어치 칩 확보"}       # 기사에 없는 숫자(3)·모르는 회사 → 버림
    assert trends == [{"title": "에이전트", "text": "오픈AI가 에이전트를 냈다.", "ids": ["b1"]}] and week == ""


def test_flow_and_tags_from_event_history():
    today = at.date(2026, 12, 17)
    ev = {"k1": {"co": "anthropic", "type": "model", "imp": 3, "fresh": ["2026-12-15"], "title": "A", "tags": ["computer_use", "funding"]},
          "k2": {"co": "anthropic", "type": "business", "imp": 1, "fresh": ["2026-12-02", "2026-12-12"], "title": "B", "tags": ["funding"]},
          "k3": {"co": "openai", "type": "agent", "imp": 2, "fresh": ["2026-11-22"], "title": "C", "tags": ["funding"], "shown": ["x"]},
          "k4": {"co": "openai", "type": "safety", "imp": 1, "fresh": ["2026-12-16"], "title": "D", "tags": ["funding"]},
          "k5": {"co": "google", "type": "safety", "imp": 1, "fresh": ["2026-11-29", "2026-12-05"], "title": "E", "tags": ["safety"]},
          "k6": {"co": "google", "type": "safety", "imp": 1, "fresh": ["2026-11-15", "2026-11-22"], "title": "F", "tags": ["safety"]}}
    hist = {"events": ev, "coverage": [["2026-11-01", "2026-12-17"]]}
    f = at.flow_of(hist, today)
    assert len(f["bins"]) == 12 and f["bins"][-1] == {"from": "2026-12-11", "to": "2026-12-17", "ok": True, "days": 7}
    an = f["co"]["anthropic"]
    assert an[11] == {"n": 2, "m": {"mr": 1, "ib": 1}, "h": 1, "t": ["A", "B"]} and an[9]["n"] == 1 and an[10] is None
    assert f["co"]["openai"][11]["t"] == ["D"] and f["co"]["openai"][8]["t"] == ["C"]
    assert f["bins"][0]["ok"] is False   # 9월 칸은 모은 자료 밖
    tags = {t["id"]: t for t in at.tag_summary(hist, today, [{"new_tag": "로봇 택시", "novel": "new"}, {"new_tag": "x", "novel": "repeat"}])}
    assert tags["computer_use"]["status"] == "new" and tags["funding"]["status"] == "up" and tags["funding"]["n"] == 3
    assert tags["safety"]["status"] == "down" and tags["safety"]["n"] == 0
    assert tags["x:로봇 택시"]["free"] is True and "x:x" not in tags
    base = at.tag_summary({"events": ev, "coverage": [["2026-12-11", "2026-12-17"]]}, today, [])
    assert {t["status"] for t in base} == {"base"}  # 비교할 지난 주 자료가 없으면 기준선만


def transport(arena_ok=True):
    def handler(req: httpx.Request):
        if req.url.host == "news.google.com":
            q = req.url.params.get("q", "")
            return httpx.Response(200, text=ANTH if q.startswith("Anthropic") else rss())
        if req.url.host == "datasets-server.huggingface.co":
            if not arena_ok:
                return httpx.Response(500, text="down")
            p = req.url.params
            cat = "coding" if "coding" in p["where"] else "overall"
            if p["config"] == "webdev":
                return httpx.Response(404, json={"error": "config not found"})
            return httpx.Response(200, json=arena_json([row("m1", "Google", 1, 1500, cat=cat), row("m2", "Anthropic", 2, 1490, cat=cat)]))
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def test_build_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with httpx.Client(transport=transport()) as c:
        d = at.build(now=NOW, client=c)
    hist = d.pop("_hist")
    assert d["week"] == {"from": "2026-12-11", "to": "2026-12-17"} and d["ai"] is False and d["headline_ko"] == ""
    assert [y["co"] for y in d["news"]] == ["anthropic", "anthropic"] and all(not y["ai"] for y in d["news"])
    assert all(y["novel"] == "new" and y["related"] == 1 for y in d["news"]) and d["co_lines"] == {} and d["trends"] == []
    assert d["board"]["anthropic"]["n"] == 2 and d["others"] == [] and "events" not in hist  # AI 분류 없으면 사건 기록 안 함
    assert len(d["flow"]["bins"]) == 12 and d["tags"] == [] and d["tag_labels"]["computer_use"] == "컴퓨터 조작 에이전트"
    assert [b["id"] for b in d["arena"]["boards"]] == ["text", "coding"]  # webdev 는 없음 → 경고
    assert d["arena"]["boards"][0]["config"] == "text_style_control" and d["arena"]["asof"] == "2026-12-12"
    assert any(w.startswith("lmarena webdev") for w in d["warnings"])
    assert hist["arena"]["text"][-1] == {"asof": "2026-12-12", "ranks": {"m1": 1, "m2": 2}, "w": 1500}
    assert {c["grp"] for c in d["companies"]} == {"us", "eu", "cn", "etc"} and len(d["companies"]) == 15
    assert d["companies"][-1]["id"] == "etc" and d["groups"]["etc"] == "기타"
    json.dumps(d, ensure_ascii=False)


def test_build_keeps_previous_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    prev = {"news": [{"id": "x"}], "arena": {"asof": "2026-12-05", "boards": [{"id": "text", "rows": []}]}}
    (tmp_path / "ai-trends.json").write_text(json.dumps(prev), encoding="utf-8")

    def down(req):
        return httpx.Response(503)
    with httpx.Client(transport=httpx.MockTransport(down)) as c:
        d = at.build(now=NOW, client=c)
    assert d["news"] == prev["news"] and d["arena"] == prev["arena"]
    assert "news: 새 기사를 받지 못해 이전 값 사용" in d["warnings"] and "lmarena: 받지 못해 이전 값 사용" in d["warnings"]


def test_news_waits_between_queries_and_retries_429(no_sleep):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "12"})
        q = req.url.params.get("q", "")
        return httpx.Response(200, text=ANTH if q.startswith("Anthropic") else rss())
    stats: dict = {}
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        out = at.collect_news(c, NOW, stats)
    assert [y["co"] for y in out] == ["anthropic", "anthropic"] and not stats.get("failed")
    assert no_sleep[0] == 12 and stats["retries"] == 1  # Retry-After 가 기본 10초보다 길면 그 값
    assert no_sleep.count(at.PAUSE) == len(at.COMPANIES) + len(at.TOPICS) - 1  # 검색 사이마다 쉼


def test_news_retry_budget_caps_total_wait(no_sleep):
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(429))) as c:
        stats: dict = {}
        out = at.collect_news(c, NOW, stats)
    assert out == [] and stats["failed"] == len(at.COMPANIES) + len(at.TOPICS)
    assert sum(w for w in no_sleep if w != at.PAUSE) == stats["waited"] <= at.RETRY_BUDGET


def test_korean_units_count_as_same_number():
    src = "Anthropic in talks to buy $17 billion in Nvidia chips. France guarantees 50% of Mistral's €230 Million loan"
    assert at._ok_text("앤트로픽, 170억 달러 규모 엔비디아 칩 구매 협상", src, 60)
    assert at._ok_text("프랑스, 미스트랄 2억 3000만 유로 대출 50% 보증", src, 60)
    assert at._ok_text("프랑스, 미스트랄 2억 3천만 유로 대출 보증", src, 60)
    assert at._ok_text("앤트로픽, 17 billion 달러 칩 구매", src, 60)
    assert not at._ok_text("앤트로픽, 180억 달러 칩 구매", src, 60)   # 값이 다르면 버림
    assert not at._ok_text("앤트로픽, 약 20조 원 투자", src, 60)


def test_arena_org_names_cn_flag_and_extra_rows():
    rows = [row(f"m{i}", "openai" if i % 2 else "google", i, 1600 - i) for i in range(1, 21)]
    rows += [{**row("deepseek-v4.1", "deepseek", 21, 1570), "license": "MIT"}, row("qwen4-max", "alibaba", 23, 1560),
             {**row("llama-5", "meta", 25, 1550), "license": "Llama 5 Community"}, row("kimi-k3.1", "moonshot", 30, 1540),
             {**row("glm-5.5", "zhipu", 31, 1530), "license": "MIT"}]
    out, _ = at.parse_arena(arena_json(rows), "overall", None)
    assert out[0]["org"] == "OpenAI" and out[1]["org"] == "Google" and len(out) == 25
    assert {x["model"] for x in out if x["cn"]} == {"deepseek-v4.1", "qwen4-max", "kimi-k3.1", "glm-5.5"}
    ex = at.pick_extra(out[15:])
    # 중국 최상위 2개(21·23위) + 오픈 웨이트 최상위 2개(21위 deepseek 은 겹침 → 25위 llama), 순위순
    assert [(x["model"], x["rank"]) for x in ex] == [("deepseek-v4.1", 21), ("qwen4-max", 23), ("llama-5", 25)]

    def handler(req):
        if req.url.host == "datasets-server.huggingface.co":
            return httpx.Response(200, json=arena_json(rows)) if req.url.params["config"] != "webdev" else httpx.Response(404)
        return httpx.Response(404)
    hist: dict = {"arena": {"text": [{"asof": "2026-12-05", "ranks": {"m1": 2, "m2": 1, "deepseek-v4.1": 30}}]}}
    warnings: list[str] = []
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        arena = at.collect_arena(c, hist, warnings)
    text = arena["boards"][0]
    assert len(text["rows"]) == 15 and text["prev"] == "2026-12-05"
    assert [(x["model"], x["d"], x["new"]) for x in text["rows"][:3]] == [("m1", 1, False), ("m2", -1, False), ("m3", None, True)]
    assert [(x["model"], x["d"], x["new"]) for x in text["extra"]] == [("deepseek-v4.1", 9, False), ("qwen4-max", None, False), ("llama-5", None, False)]
    assert len(hist["arena"]["text"][-1]["ranks"]) == 25  # 보여 주는 15개보다 깊게 기록


def test_apply_detail_retries_missing_korean_title_once():
    x = _it("z1", "anthropic", "2026-12-16", "Anthropic buys $17 billion of chips")
    sel = [{"key": "k", "co": "anthropic", "rep": x, "items": [x], "novel": "new", "related": 1, "org": ""}]
    hist = {"seen": {"z1": {"date": "2026-12-16", "relevant": True, "event": "k"}}}
    llm = FakeLLM(summary=lambda user: {"week_ko": "", "co_lines": [], "trends": [], "items": [
        {"id": "z1", "title_ko": "앤트로픽, 180억 달러 칩 구매", "summary_ko": "", "why_ko": "", "claims": []}]})  # 값이 달라 버려짐
    at.apply_detail(sel, hist, llm, {})
    assert hist["seen"]["z1"].get("title_ko") is None and hist["seen"]["z1"]["ko_tries"] == 1 and "[요약 필요]" in llm.last["user"]
    at.apply_detail(sel, hist, llm, {})
    at.apply_detail(sel, hist, llm, {})  # 두 번 물어도 안 되면 더 요약을 청하지 않음(회사 한 줄·흐름만)
    assert hist["seen"]["z1"]["ko_tries"] == 2 and "[요약 필요]" not in llm.last["user"] and llm.calls == ["summary"] * 3


OPENAI = rss(("OpenAI launches Skydive, a computer-use agent for Mac", "Verge", "Sun, 13 Dec 2026 20:00:00 GMT", "o1"),
             ("OpenAI's Skydive agent can take over your Mac", "Wired", "Mon, 14 Dec 2026 20:00:00 GMT", "o2"))
AGENT = rss(("Salesforce unveils new AI agents for sales teams", "Reuters", "Tue, 15 Dec 2026 02:00:00 GMT", "t1"),
            ("Google adds agent mode to Chrome", "Verge", "Tue, 15 Dec 2026 03:00:00 GMT", "t2"),
            ("OpenAI launches Skydive, a computer-use agent for Mac", "Verge", "Sun, 13 Dec 2026 20:00:00 GMT", "o1"),  # 회사 검색과 중복
            ("Stocks rally on chips", "Yahoo", "Tue, 15 Dec 2026 03:00:00 GMT", "t3"))                               # 에이전트 말 없음


def news_transport(feeds: dict[str, str], seen_q: list | None = None):
    def handler(req: httpx.Request):
        if req.url.host == "news.google.com":
            q = req.url.params.get("q", "")
            if seen_q is not None:
                seen_q.append(q)
            return httpx.Response(200, text=next((v for k, v in feeds.items() if q.startswith(k)), rss()))
        if req.url.host == "datasets-server.huggingface.co":
            return httpx.Response(200, json=arena_json([row("m1", "Google", 1, 1500), row("m2", "Anthropic", 2, 1490)]))
        return httpx.Response(404)
    return httpx.MockTransport(handler)


RULES = {"Opus 5": {"type": "model", "imp": 3, "event": "anthropic-opus-5", "new_info": True, "tags": ["coding_agent", "reasoning"]},
         "raises": {"type": "business", "imp": 2, "event": "anthropic-funding", "new_info": False, "tags": ["funding"]},
         "Skydive": {"type": "agent", "imp": 3, "event": "openai-skydive", "new_info": True, "tags": ["computer_use"], "new_tag": "맥 에이전트"},
         "Salesforce": {"type": "agent", "imp": 2, "event": "salesforce-agents", "new_info": True, "tags": ["work_agent"], "org": "Salesforce"},
         "Chrome": {"type": "product", "imp": 2, "event": "google-chrome-agent", "new_info": True, "tags": ["computer_use"], "org": "Google"}}


def test_build_with_ai_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    hist0 = {"events": {"anthropic-funding": {"co": "anthropic", "first": "2026-12-01", "last": "2026-12-05", "shown": ["2026-12-06"],
                                              "fresh": ["2026-12-01"], "type": "business", "imp": 2, "tags": ["funding"], "title": "앤트로픽 투자"}},
             "coverage": [["2026-11-20", "2026-12-10"]]}
    (tmp_path / "ai-trends-history.json").write_text(json.dumps(hist0), encoding="utf-8")
    llm = FakeLLM(rank=triage_by_title(RULES), summary=detail_all)
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    feeds = {"Anthropic": ANTH, "OpenAI": OPENAI, '"AI agent"': AGENT}
    with httpx.Client(transport=news_transport(feeds)) as c:
        d = at.build(now=NOW, client=c)
    hist = d.pop("_hist")
    assert llm.calls == ["rank", "summary"]
    assert "- anthropic-funding | Anthropic | 2026-12-01 | 앤트로픽 투자" in llm.users["rank"]  # 지난 사건을 보여 주고 같은 키를 쓰게 함
    by = {y["event"]: y for y in d["news"]}
    assert set(by) == {"anthropic-opus-5", "anthropic-funding", "openai-skydive", "salesforce-agents", "google-chrome-agent"}
    sky = by["openai-skydive"]
    assert sky["co"] == "openai" and sky["novel"] == "new" and sky["related"] == 2 and sky["srcs"] == ["Wired"]
    assert sky["title_ko"].startswith("한국어") and sky["tags"] == ["computer_use"] and sky["new_tag"] == "맥 에이전트"
    assert by["anthropic-funding"]["novel"] == "repeat" and d["news"][-1]["event"] == "anthropic-funding"  # 지난 판에 나온 내용 → 맨 뒤
    assert by["google-chrome-agent"]["co"] == "google" and by["salesforce-agents"]["co"] == "etc" and by["salesforce-agents"]["org"] == "Salesforce"
    assert d["news"][0]["event"] in ("openai-skydive", "anthropic-opus-5")
    assert d["co_lines"]["openai"] == "openai 한 줄" and "nope" not in d["co_lines"]
    assert [t["title"] for t in d["trends"]] == ["에이전트 경쟁"] and d["headline_ko"].startswith("이번 주")
    assert d["board"]["openai"] == {"n": 1, "new": 1, "follow": 0, "repeat": 0, "types": {"agent": 1}, "hot": ["agent"]}
    ev = hist["events"]
    assert ev["openai-skydive"]["shown"] == ["2026-12-17"] and ev["openai-skydive"]["fresh"] == ["2026-12-14"]
    assert ev["anthropic-funding"]["fresh"] == ["2026-12-01"]  # 반복 보도는 흐름에 다시 세지 않음
    assert hist["coverage"] == [["2026-11-20", "2026-12-17"]]
    tags = {t["id"]: t["status"] for t in d["tags"]}
    assert tags["computer_use"] == "new" and tags["x:맥 에이전트"] == "new"
    assert d["flow"]["co"]["openai"][11]["n"] == 1 and d["flow"]["bins"][11]["ok"] is True
    assert "t3" not in json.dumps(d)  # 에이전트 말이 없는 주제 검색 기사는 뺌
    # 같은 날 다시: 분류·요약 캐시 → 고른 기사가 같으면 AI 를 다시 부르지 않고, 오늘 보여 준 사건은 반복이 아님
    (tmp_path / "ai-trends.json").write_text(json.dumps(d), encoding="utf-8")
    (tmp_path / "ai-trends-history.json").write_text(json.dumps(hist), encoding="utf-8")
    with httpx.Client(transport=news_transport(feeds)) as c:
        d2 = at.build(now=NOW, client=c)
    assert llm.calls == ["rank", "summary"] and d2["co_lines"] == d["co_lines"]
    assert {y["event"]: y["novel"] for y in d2["news"]} == {y["event"]: y["novel"] for y in d["news"]}
    # 일주일 뒤: 같은 스카이다이브 기사가 다시 나오면(새 사실 없음) 반복
    later = datetime(2026, 12, 20, 1, 0, tzinfo=timezone.utc)
    hist2 = d2.pop("_hist")
    (tmp_path / "ai-trends.json").write_text(json.dumps(d2), encoding="utf-8")
    (tmp_path / "ai-trends-history.json").write_text(json.dumps(hist2), encoding="utf-8")
    again = rss(("OpenAI Skydive review: what it can and can't do", "Engadget", "Fri, 18 Dec 2026 20:00:00 GMT", "o9"))
    llm.replies["rank"] = triage_by_title({"Skydive": {"type": "agent", "imp": 2, "event": "openai-skydive", "new_info": False}})
    with httpx.Client(transport=news_transport({"OpenAI": again})) as c:
        d3 = at.build(now=later, client=c)
    assert [(y["event"], y["novel"]) for y in d3["news"]] == [("openai-skydive", "repeat")]


def test_backfill_fills_history_before_window(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    old = rss(("OpenAI launches Skydive preview", "Verge", "Wed, 02 Dec 2026 20:00:00 GMT", "p1"))
    qs: list[str] = []

    def feed_for(q):
        return old if q.startswith("OpenAI") and "after:2026-11-30" in q else rss()
    def handler(req):
        if req.url.host == "news.google.com":
            q = req.url.params.get("q", "")
            qs.append(q)
            return httpx.Response(200, text=feed_for(q) if "after:" in q else OPENAI if q.startswith("OpenAI") else rss())
        return httpx.Response(200, json=arena_json([row("m1", "Google", 1, 1500)]))
    tri = triage_by_title({"preview": {"type": "agent", "imp": 2, "event": "openai-skydive-preview", "new_info": True,
                                       "tags": ["computer_use"]},
                           "Skydive": {"type": "agent", "imp": 3, "event": "openai-skydive", "new_info": True,
                                       "tags": ["computer_use"]}})
    llm = FakeLLM(rank=tri, backfill=tri, summary=detail_all)
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        d = at.build(now=NOW, client=c, days=10, backfill=2)
    hist = d.pop("_hist")
    spans = sorted({re.search(r"after:\S+ before:\S+", q).group(0) for q in qs if "after:" in q})
    assert spans == ["after:2026-11-23 before:2026-12-01", "after:2026-11-30 before:2026-12-08"]  # 이번 창(12-08~) 바로 앞 2주
    assert d["week"] == {"from": "2026-12-08", "to": "2026-12-17"}
    # 기사 없는 주는 AI 를 부르지 않음 → 지난 주 1(Flash-Lite 먼저인 backfill 작업) + 이번 주 분류 1 + 요약 1
    assert llm.calls == ["backfill", "rank", "summary", "title"]   # 마지막은 지난 주 사건의 제목 옮기기(여기서는 답이 없어 건너뜀)
    assert any("backfill 2026-11-24~2026-11-30: 기사 없음" in w for w in d["warnings"])
    e = hist["events"]["openai-skydive-preview"]
    assert e["shown"] == [] and e["fresh"] == ["2026-12-03"]   # 지난 주 채우기는 화면에 보여 준 것으로 치지 않음
    assert hist["coverage"] == [["2026-12-01", "2026-12-17"]]   # 기사 없던 주는 자료 없음으로
    assert d["flow"]["co"]["openai"][9]["n"] == 1 and d["flow"]["bins"][9] == {"from": "2026-11-27", "to": "2026-12-03", "ok": False, "days": 3}
    assert d["flow"]["bins"][10]["ok"] is True and d["flow"]["bins"][8]["days"] == 0
    assert [y["event"] for y in d["news"]] == ["openai-skydive"] and d["news"][0]["novel"] == "new"


def test_backfill_skips_covered_weeks_and_stops_at_time_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    at.HIST.write_text(json.dumps({"coverage": [["2026-11-24", "2026-11-30"]]}), encoding="utf-8")  # 2주 전은 이미 채움
    clock = iter([0, 10, 10 + at.BACKFILL_TIME_LIMIT + 1] + [10**6] * 50)
    monkeypatch.setattr(at, "CLOCK", lambda: next(clock))
    qs: list[str] = []
    llm = FakeLLM(rank=triage_by_title(RULES), backfill=triage_by_title(RULES), summary=detail_all)
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    with httpx.Client(transport=news_transport({"Anthropic": ANTH}, qs)) as c:
        d = at.build(now=NOW, client=c, days=10, backfill=3)
    spans = sorted({re.search(r"after:\S+ before:\S+", q).group(0) for q in qs if "after:" in q})
    # 3주 전(11-17~11-23)만 모으고, 이미 채운 11-24~11-30 은 건너뛰고, 그다음(12-01~12-07)은 시간 제한으로 남김
    assert spans == ["after:2026-11-16 before:2026-11-24"]
    assert any("시간 제한으로 2026-12-01부터 1주를 남김" in w for w in d["warnings"])


def test_pick_puts_crowded_stories_first():
    def it(i, title, day):
        return {"id": f"i{i}", "co": "anthropic", "date": f"2026-12-{day:02d}", "title": title, "source": "S", "url": "https://x", "desc": ""}
    items = []
    for i in range(30):  # 날마다 관련도 높은 평범한 기사가 먼저 온다(Claude 는 거의 모든 제목에 → 화제 표시 아님)
        items.append(it(i, f"Claude story number {i} about pricing tier {i}", 10 + i % 8))
    items += [it(100 + k, t, 10) for k, t in enumerate([
        "Anthropic ends Claude Duet waitlist", "Claude Duet leaves research preview", "Anthropic rolls out Claude Duet to Pro",
        "What is Claude Duet? Explained", "Claude Duet arrives in 150 countries"])]
    got = at.pick(items, 12)
    titles = [x["title"] for x in got]
    assert len(got) == 12 and len(set(x["id"] for x in got)) == 12
    assert sum("Duet" in t for t in titles) == at.HOT_EACH            # 몰린 사건이 먼저, 묶음마다 3건까지
    assert titles[0] == "Anthropic ends Claude Duet waitlist"         # 묶음 안에서는 검색 순서(관련도)
    assert {x["date"] for x in got[at.HOT_EACH:]} >= {"2026-12-17", "2026-12-16"}  # 나머지는 날짜마다 고르게
    assert at.pick(items[:5], 12) == items[:5]                        # 후보가 적으면 전부
    assert "claude" in at._tokens("Claude Duet") and "the" not in at._tokens("The M4 is here") and "m4" in at._tokens("The M4 is here")


def test_known_events_until_hides_later_events():
    hist = {"events": {"old": {"co": "openai", "first": "2026-11-20", "last": "2026-11-21", "shown": [], "imp": 2, "title": "a"},
                       "later": {"co": "openai", "first": "2026-12-10", "last": "2026-12-12", "shown": ["2026-12-17"], "imp": 3, "title": "b"}}}
    assert [k for k, _ in at.known_events(hist, at.date(2026, 12, 17))] == ["later", "old"]
    assert [k for k, _ in at.known_events(hist, at.date(2026, 12, 17), at.date(2026, 11, 30))] == ["old"]


def test_check_detail_maps_company_names_to_ids():
    a = _it("a1", "openai", "2026-12-15", "OpenAI launches Skydive agent")
    b = _it("b1", "etc", "2026-12-14", "Salesforce unveils agents")
    sel = [{"key": "k1", "co": "openai", "rep": a, "items": [a]}, {"key": "k2", "co": "etc", "rep": b, "items": [b]}]
    r = {"week_ko": "", "items": [], "trends": [],
         "co_lines": [{"co": "오픈AI", "line": "Skydive 공개"}, {"co": "기타 기업", "line": "에이전트 출시"}]}
    _items, lines, _t, _w = at.check_detail(r, sel, set())
    assert lines == {"openai": "Skydive 공개", "etc": "에이전트 출시"}
    assert at._co_id("Moonshot Kimi") == "moonshot" and at._co_id("Mistral") == "mistral" and at._co_id("??") == "??"


class FakeGemini(FakeLLM):
    """대체 모델 기록(_working)·건너뛰기(skipped)가 있는 Gemini 흉내: 응답마다 (모델, 함수)"""
    def __init__(self, seq):
        super().__init__(summary=None)
        self.seq, self.max_requests, self._working, self.skipped, self._fails, self.skips = list(seq), 5, {}, set(), {}, []

    def models_for(self, task):
        return ["gemini-4-hydrogen", "gemini-flash-lite-latest"]

    def json_call(self, **kw):
        self.calls.append(kw["task"])
        self.requests += 1
        self.skips.append(set(self.skipped))
        model, f = self.seq.pop(0)
        self._working[kw["task"]] = [model]
        return f(kw["user"])


def test_apply_detail_asks_again_when_lite_answered():
    x = _it("z1", "anthropic", "2026-12-16", "Anthropic ships Claude Duet")
    y = _it("z2", "openai", "2026-12-15", "OpenAI launches Skydive")
    sel = [{"key": "k1", "co": "anthropic", "rep": x, "items": [x], "novel": "new", "related": 1, "org": ""},
           {"key": "k2", "co": "openai", "rep": y, "items": [y], "novel": "new", "related": 1, "org": ""}]
    hist = {"seen": {"z1": {"date": "2026-12-16", "relevant": True, "event": "k1"}, "z2": {"date": "2026-12-15", "relevant": True, "event": "k2"}}}
    weak = lambda user: {"week_ko": "한 주", "co_lines": [], "trends": [], "items": [  # noqa: E731
        {"id": "z1", "title_ko": "듀엣 출시", "summary_ko": "", "why_ko": "", "claims": []}]}
    good = lambda user: {"week_ko": "", "co_lines": [{"co": "anthropic", "line": "Claude Duet 정식 출시"}], "items": [  # noqa: E731
        {"id": "z2", "title_ko": "오픈AI, Skydive 공개", "summary_ko": "s", "why_ko": "w", "claims": []}],
        "trends": [{"title": "에이전트", "text": "Duet·Skydive 로 에이전트 경쟁", "ids": ["z1", "z2"]}]}
    llm = FakeGemini([("gemini-flash-lite-latest", weak), ("gemini-4-hydrogen", good)])
    lines, trends, week = at.apply_detail(sel, hist, llm, {})
    assert llm.calls == ["summary", "summary"] and llm.skips[1] == {"gemini-flash-lite-latest"}  # 두 번째는 Lite 를 빼고
    assert lines == {"anthropic": "Claude Duet 정식 출시"} and len(trends) == 1 and week == "한 주"  # 두 답을 합침
    assert hist["seen"]["z1"]["title_ko"] == "듀엣 출시" and hist["seen"]["z2"]["title_ko"] == "오픈AI, Skydive 공개"
    assert at.co_line_fallback(sel, hist["seen"], lines) == {"anthropic": "Claude Duet 정식 출시", "openai": "오픈AI, Skydive 공개"}
    llm2 = FakeGemini([("gemini-4-hydrogen", good)])
    hist2 = {"seen": {"z1": {"date": "2026-12-16", "relevant": True, "event": "k1", "title_ko": "듀엣"},
                      "z2": {"date": "2026-12-15", "relevant": True, "event": "k2", "title_ko": "스카이다이브"}}}
    sel1 = sel[:1]
    at.apply_detail(sel1, hist2, llm2, {})  # 좋은 모델이 빠짐없이 답하면 다시 묻지 않음
    assert llm2.calls == ["summary"]


def test_reset_history_drops_recent_records():
    hist = {"seen": {"a": {"date": "2026-11-30"}, "b": {"date": "2026-12-03"}},
            "events": {"old": {"co": "openai", "first": "2026-11-20", "last": "2026-12-05", "shown": ["2026-11-23", "2026-12-04"],
                               "fresh": ["2026-11-20", "2026-12-04"]},
                       "new": {"co": "openai", "first": "2026-12-02", "last": "2026-12-05", "shown": [], "fresh": ["2026-12-02"]}},
            "coverage": [["2026-10-01", "2026-12-17"]]}
    at.reset_history(hist, at.date(2026, 12, 1))
    assert list(hist["seen"]) == ["a"] and list(hist["events"]) == ["old"]
    assert hist["events"]["old"] == {"co": "openai", "first": "2026-11-20", "last": "2026-11-30", "shown": ["2026-11-23"], "fresh": ["2026-11-20"]}
    assert hist["coverage"] == [["2026-10-01", "2026-11-30"]]


def test_apply_triage_sends_batches_and_shares_new_keys(monkeypatch):
    """후보를 회사 순서대로 나눠 묻고, 앞 묶음에서 붙인 새 사건 키를 뒤 묶음의 [지난 사건]에 넣음"""
    monkeypatch.setattr(at, "TRIAGE_BATCH", 2)
    items = [_it("a1", "anthropic", "2026-12-15", "Anthropic Opus 5 lands"), _it("a2", "anthropic", "2026-12-14", "Opus 5 benchmarks"),
             _it("o1", "openai", "2026-12-16", "OpenAI launches Skydive"), _it("g1", "google", "2026-12-16", "Google Opus 5 rival")]
    llm = FakeLLM(rank=triage_by_title({"Opus 5": RULES["Opus 5"], "Skydive": RULES["Skydive"]}))
    prompts: list[str] = []
    orig = llm.json_call

    def spy(**kw):
        prompts.append(kw["user"])
        return orig(**kw)
    llm.json_call = spy
    hist: dict = {}
    assert at.apply_triage(items, hist, llm, at.date(2026, 12, 17)) == 4 and llm.calls == ["rank", "rank"]
    assert [i for i, _c, _t in prompt_items(prompts[0])] == ["a1", "a2"]            # 회사 순서(앤트로픽 먼저)·최근 순
    assert "- (없음)" in prompts[0] and "- anthropic-opus-5 | Anthropic | 2026-12-15 |" in prompts[1]  # 앞 묶음의 새 키
    assert hist["seen"]["g1"]["event"] == "anthropic-opus-5"


def test_apply_triage_keeps_going_after_one_failed_batch(monkeypatch, no_sleep):
    monkeypatch.setattr(at, "TRIAGE_BATCH", 1)
    items = [_it("a1", "anthropic", "2026-12-15", "Opus 5 lands"), _it("o1", "openai", "2026-12-16", "Skydive"),
             _it("g1", "google", "2026-12-16", "Opus 5 rival")]
    ok = triage_by_title(RULES)
    n = {"k": 0}

    def flaky(user):
        n["k"] += 1
        if n["k"] == 1:
            raise RuntimeError("gemini finishReason=MAX_TOKENS")
        return ok(user)
    hist: dict = {}
    llm = FakeLLM(rank=flaky)
    assert at.apply_triage(items, hist, llm, at.date(2026, 12, 17)) == 3
    assert set(hist["seen"]) == {"a1", "o1", "g1"} and llm.calls == ["rank"] * 4  # 실패한 묶음(a1)은 쉬었다가 한 번 더
    assert at.TRIAGE_RETRY_WAIT in no_sleep

    def down(user):
        raise RuntimeError("503")
    llm = FakeLLM(rank=down)
    with pytest.raises(RuntimeError):
        at.apply_triage(items[:1] + [_it("x1", "xai", "2026-12-16", "Grok")] + [_it("m1", "meta", "2026-12-16", "Llama")], {}, llm,
                        at.date(2026, 12, 17))
    assert llm.calls == ["rank"] * 4  # 돌기마다 두 번 잇달아 실패하면 나머지 묶음은 묻지 않음(2돌기)


def test_backfill_week_failure_moves_on(tmp_path, monkeypatch, no_sleep):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    w1 = rss(("OpenAI Skydive preview leaks", "Verge", "Wed, 25 Nov 2026 20:00:00 GMT", "p0"))
    w2 = rss(("OpenAI launches Skydive preview", "Verge", "Wed, 02 Dec 2026 20:00:00 GMT", "p1"))

    def handler(req):
        if req.url.host == "news.google.com":
            q = req.url.params.get("q", "")
            if not q.startswith("OpenAI"):
                return httpx.Response(200, text=rss())
            return httpx.Response(200, text=w1 if "after:2026-11-23" in q else w2 if "after:2026-11-30" in q else OPENAI)
        return httpx.Response(200, json=arena_json([row("m1", "Google", 1, 1500)]))
    tri = triage_by_title({"preview": {"type": "agent", "imp": 2, "event": "openai-skydive-preview", "new_info": True},
                           "Skydive": {"type": "agent", "imp": 3, "event": "openai-skydive", "new_info": True}})
    n = {"k": 0}

    def flaky(user):
        n["k"] += 1
        if n["k"] <= 2:  # 첫 주: 처음 묻기와 다시 묻기 모두 실패
            raise RuntimeError("503 overloaded")
        return tri(user)
    llm = FakeLLM(rank=tri, backfill=flaky, summary=detail_all)
    llm.skipped, llm._fails = {"gemini-flash-lite-latest"}, {"gemini-flash-lite-latest": 2}
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        d = at.build(now=NOW, client=c, days=10, backfill=2)
    hist = d.pop("_hist")
    assert llm.calls == ["backfill", "backfill", "backfill", "rank", "summary", "title"] and 90 in no_sleep and 30 in no_sleep
    assert any("backfill 2026-11-24~2026-11-30: AI 분류 실패 (RuntimeError) — 이 주는 자료 없음으로" in w for w in d["warnings"])
    assert "openai-skydive-preview" in hist["events"] and hist["coverage"] == [["2026-12-01", "2026-12-17"]]
    assert "gemini-flash-lite-latest" not in llm.skipped and d["_ai_failed"] is False  # 주마다 Flash-Lite 를 다시 씀


def test_main_does_not_save_when_ai_classification_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")

    def down(user):
        raise RuntimeError("gemini finishReason=MAX_TOKENS")
    llm = FakeLLM(rank=down, summary=detail_all)
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    real = at.build

    def build(**kw):
        with httpx.Client(transport=news_transport({"Anthropic": ANTH})) as c:
            return real(now=NOW, client=c, **kw)
    monkeypatch.setattr(at, "build", build)
    assert at.main([]) == 1 and not at.OUT.exists()  # 지난 판을 그대로 둠
    hist = json.loads(at.HIST.read_text(encoding="utf-8"))  # 기록(지난 주 채우기·LMArena 스냅숏)은 저장
    assert hist["arena"]["text"] and not hist.get("events") and not hist.get("coverage")
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (None, lambda: None))
    assert at.main([]) == 0 and at.OUT.exists()  # AI 를 쓸 수 없을 때(키 없음)는 기사 제목만으로 저장


def test_agent_launch_outranks_same_importance_business_news():
    """Claude Duet 정식 출시(12-11, 에이전트·중요도 2)가 엿새 뒤 칩 구매 협상(사업·중요도 2)에 밀리지 않게. 반복 보도는 여전히 아래"""
    today = at.date(2026, 12, 17)
    items = [_it("d1", "anthropic", "2026-12-11"), _it("n1", "anthropic", "2026-12-17"), _it("s1", "anthropic", "2026-12-16"),
             _it("r1", "anthropic", "2026-12-16")]
    seen = {"d1": {"relevant": True, "event": "claude-duet-ga", "imp": 2, "new_info": True, "type": "agent", "tags": ["work_agent"]},
            "n1": {"relevant": True, "event": "nvidia-chip-talks", "imp": 2, "new_info": True, "type": "business", "tags": ["compute"]},
            "s1": {"relevant": True, "event": "economic-index", "imp": 2, "new_info": True, "type": "research", "tags": ["work_agent"]},
            "r1": {"relevant": True, "event": "old-agent", "imp": 2, "new_info": False, "type": "agent", "tags": ["computer_use"]}}
    hist = {"events": {"old-agent": {"co": "anthropic", "first": "2026-12-01", "last": "2026-12-02", "shown": ["2026-12-03"]}}}
    cl = at.cluster_events(items, seen, hist, today, 10)
    assert [c["key"] for c in cl] == ["economic-index", "claude-duet-ga", "nvidia-chip-talks", "old-agent"]
    assert cl[1]["type"] == "agent" and cl[-1]["novel"] == "repeat"


def test_build_drops_unclassified_stories_when_some_batches_fail(tmp_path, monkeypatch, no_sleep):
    """과부하로 오픈AI 묶음만 분류 실패 → 그 기사는 카드·다른 소식·보드에서 빼고 partial 로 표시(예비 예약이 다시 분류)"""
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    monkeypatch.setattr(at, "TRIAGE_BATCH", 2)
    ok = triage_by_title(RULES)

    def rank(user):
        if "Skydive" in user:
            raise RuntimeError("503 overloaded")
        return ok(user)
    llm = FakeLLM(rank=rank, summary=detail_all)
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    with httpx.Client(transport=news_transport({"Anthropic": ANTH, "OpenAI": OPENAI})) as c:
        d = at.build(now=NOW, client=c)
    hist = d.pop("_hist")
    assert {y["co"] for y in d["news"]} == {"anthropic"} and all(y["co"] != "openai" for y in d["others"])
    assert "openai" not in d["board"] and d["partial"] == 2 and d["_ai_failed"] is False
    assert any("분류하지 못한 기사 2건" in w for w in d["warnings"])
    assert "coverage" not in hist or not hist["coverage"]  # 절반을 분류 못 했으니 이번 주는 '모았다'고 치지 않음


def test_pick_keeps_room_for_launch_milestones():
    """화제 묶음이 아닌 단건 '정식 제공' 기사(Claude Duet, 12-11)가 최신 날짜의 평범한 기사에 밀리지 않게"""
    def it(i, title, day):
        return {"id": f"i{i}", "co": "anthropic", "date": f"2026-12-{day:02d}", "title": title, "source": "S", "url": "https://x", "desc": ""}
    items = [it(i, f"Anthropic Claude story number {i} about pricing tier {i}", 10 + i % 8) for i in range(40)]
    items.append(it(99, "Anthropic's Claude Duet AI agent for work leaves research preview and drops its waitlist", 11))
    items += [it(200 + k, f"Anthropic launches gizmo{k}", 17) for k in range(5)]
    got = at.pick(items, 16)
    titles = [x["title"] for x in got]
    assert len(got) == 16 and titles[0].startswith("Anthropic's Claude Duet")   # 정식 제공(마일스톤)이 먼저
    assert sum("launches" in t for t in titles) == int(16 * at.LAUNCH_SHARE) - 1  # 출시 제목은 남은 몫만큼
    assert len({x["date"] for x in got[int(16 * at.LAUNCH_SHARE):]}) >= 6         # 나머지는 날짜마다 고르게


def test_rerun_keeps_last_run_stories_in_window(tmp_path, monkeypatch):
    """같은 주에 다시 돌렸는데 검색 결과에서 지난번 기사가 빠져도, 지난 판의 기사를 이어 받아 사건이 사라지지 않음(AI 추가 요청 없음)"""
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "ai-trends-history.json")
    llm = FakeLLM(rank=triage_by_title(RULES), summary=detail_all)
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (llm, lambda: None))
    with httpx.Client(transport=news_transport({"Anthropic": ANTH, "OpenAI": OPENAI})) as c:
        d = at.build(now=NOW, client=c)
    hist = d.pop("_hist")
    d.pop("_ai_failed")
    at.OUT.write_text(json.dumps(d), encoding="utf-8")
    at.HIST.write_text(json.dumps(hist), encoding="utf-8")
    n0 = len(llm.calls)
    with httpx.Client(transport=news_transport({"Anthropic": ANTH})) as c:  # 오픈AI 기사가 이번 검색에는 없음
        d2 = at.build(now=NOW, client=c)
    assert "openai-skydive" in {y["event"] for y in d2["news"]} and llm.calls[n0:] == []


def test_number_words_and_thousands_are_not_invented_numbers():
    assert at._ok_text("미스트랄 수학팀 첫 성과, 에르되시 문제 4건은 이미 풀린 것", "Mistral AI Math Team Debuts, Touting Four Erdős Solutions That Already Had Answers", 60)
    assert at._ok_text("바이두 샤오다, 기업 7천 곳 확보", "Baidu unveils Xiaoda AI assistant as enterprise platform reaches 7,000 companies", 60)
    assert at._ok_text("딥시크 모델, 5분 안에 웹 앱 침투", "DeepSeek Model Can Break Into Some Web Apps In Less Than Five Minutes", 60)
    assert at._ok_text("사용자 2만 5천 명", "25,000 users", 60)
    assert at._ok_text("최고 에이전트도 일상 과제의 3분의 1 놓쳐", "Even top AI agents still miss nearly a third of everyday tasks", 60)
    assert not at._ok_text("바이두, 기업 8천 곳 확보", "Baidu platform reaches 7,000 companies", 60)


def _past_hist():
    ev = {f"o{i}": {"co": "openai", "type": "product", "imp": 1, "fresh": [f"2026-12-0{i + 1}"], "title": f"OpenAI story {i}"} for i in range(4)}
    ev["big"] = {"co": "google", "type": "model", "imp": 3, "fresh": ["2026-12-05"], "title": "Google ships 3 models", "ko": "구글, 모델 3종 출시"}
    ev["old"] = {"co": "etc", "org": "Cursor", "type": "agent", "imp": 2, "fresh": ["2026-12-06"], "title": "커서, 새 에이전트"}
    ev["now"] = {"co": "meta", "type": "model", "imp": 3, "fresh": ["2026-12-16"], "title": "This week"}
    return {"events": ev, "coverage": [["2026-11-01", "2026-12-17"]]}


def test_past_weeks_keep_two_per_company_first():
    today = at.date(2026, 12, 17)
    p = at.past_of(_past_hist(), today, cap=4)
    assert [(w["from"], w["to"], w["n"]) for w in p] == [("2026-12-04", "2026-12-10", 3), ("2026-11-27", "2026-12-03", 3)]  # 이번 주 칸은 뺌
    assert p[0]["rows"][0] == ["2026-12-05", "google", "model", 3, "구글, 모델 3종 출시", "Google ships 3 models", ""]
    assert p[0]["rows"][1] == ["2026-12-06", "etc", "agent", 2, "커서, 새 에이전트", "", "Cursor"]
    assert [r[4] for r in p[1]["rows"]] == ["OpenAI story 2", "OpenAI story 1", "OpenAI story 0"]


def test_apply_titles_translates_this_week_then_past_weeks():
    hist = _past_hist()
    hist["seen"] = {"a": {"date": "2026-12-16", "relevant": True}, "b": {"date": "2026-12-16", "title_ko": "있음"}}
    shown = [{"rep": _it("a", "openai", "2026-12-16", "OpenAI cuts prices by 20%"), "co": "openai"},
             {"rep": _it("b", "openai", "2026-12-16", "Done"), "co": "openai"}]
    asked = []

    def reply(user):
        got = re.findall(r"^\[(t\d+)\] \(([^)]*)\) (.*)$", user, re.M)
        asked.extend(t for _i, _c, t in got)
        return {"items": [{"id": i, "ko": "오픈AI, 가격 30% 인하" if "20%" in t else "영어 그대로 x" if t.endswith("3") else "english only" if t.endswith("2")
                           else f"오픈AI 소식 {t[-1]}"} for i, _c, t in got] + [{"id": "zz", "ko": "없는 번호"}]}
    llm = FakeLLM(title=reply)
    at.apply_titles(shown, hist, llm, at.date(2026, 12, 17))
    assert asked == ["OpenAI cuts prices by 20%", "OpenAI story 3", "OpenAI story 2", "OpenAI story 1", "OpenAI story 0"]
    assert "t_ko" not in hist["seen"]["a"] and hist["seen"]["a"]["t_tries"] == 1        # 값이 달라 버림
    ev = hist["events"]
    assert ev["o0"]["ko"] == "오픈AI 소식 0" and "ko" not in ev["o2"] and ev["o2"]["t_tries"] == 1
    at.apply_titles(shown, hist, llm, at.date(2026, 12, 17))
    at.apply_titles(shown, hist, llm, at.date(2026, 12, 17))   # 두 번까지만 묻고 멈춤
    assert llm.calls == ["title", "title"]


def test_translated_title_shows_in_other_news_and_history():
    x = _it("q1", "openai", "2026-12-16", "OpenAI opens an office")
    c = {"rep": x, "items": [x], "co": "openai", "key": "k", "type": "business", "imp": 1, "novel": "new", "related": 1, "srcs": [], "tags": [],
         "ai": True, "first": "2026-12-16", "last": "2026-12-16", "fresh": [], "new_tag": "", "org": "", "score": 1}
    seen = {"q1": {"date": "2026-12-16", "t_ko": "오픈AI, 새 사무실"}}
    assert at.other_item(c, seen)["title_ko"] == "오픈AI, 새 사무실" and at.news_item(c, seen)["title_ko"] == "오픈AI, 새 사무실"
    hist = {"seen": seen, "events": {}}
    at.update_events(hist, [c], [], at.date(2026, 12, 17))
    assert hist["events"]["k"]["title"] == "OpenAI opens an office" and hist["events"]["k"]["ko"] == "오픈AI, 새 사무실"


def test_rank_history_best_and_top_scores():
    rows = [{"model": "a", "org": "OpenAI", "rank": 1, "score": 1550, "lic": "", "cn": False}, {"model": "b", "org": "OpenAI", "rank": 2, "score": 1540, "lic": "", "cn": False},
            {"model": "q", "org": "Alibaba", "rank": 9, "score": 1480, "lic": "MIT", "cn": True}]
    snaps = at.remember_snapshot([{"asof": "2026-12-05", "ranks": {"a": 2}}], "2026-12-12", rows)
    assert snaps[-1]["w"] == 1550 and snaps[-1]["cn"] == 1480
    assert at.rank_history(snaps, ["a", "b"]) == {"dates": ["2026-12-05", "2026-12-12"], "ranks": {"a": [2, 1], "b": [None, 2]}, "w": [None, 1550], "cn": [None, 1480]}
    assert [x["model"] for x in at.best_of(rows)] == ["a", "q"]


def test_build_trims_past_weeks_to_document_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(at, "OUT", tmp_path / "ai-trends.json")
    monkeypatch.setattr(at, "HIST", tmp_path / "h.json")
    hist = {"events": {f"e{i}": {"co": "openai", "type": "model", "imp": 1, "fresh": [f"2026-12-0{i % 6 + 1}"], "title": "가" * 60} for i in range(90)},
            "coverage": [["2026-11-20", "2026-12-10"]]}
    (tmp_path / "h.json").write_text(json.dumps(hist), encoding="utf-8")
    monkeypatch.setattr(at, "ai_session", lambda no_ai, extra=0: (None, lambda: None))
    with httpx.Client(transport=news_transport({"Anthropic": ANTH})) as c:
        full = at.build(now=NOW, client=c)
        monkeypatch.setattr(at, "SIZE_MAX", at.packed_size({k: v for k, v in full.items() if not k.startswith("_")}) - 1000)
        small = at.build(now=NOW, client=c)
    assert max(len(w["rows"]) for w in full["past"]) == 34 and max(len(w["rows"]) for w in small["past"]) < 34
