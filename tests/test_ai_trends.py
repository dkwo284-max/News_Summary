"""AI 트렌드 수집: Google 뉴스 RSS 파싱, LMArena 행 해석·순위 변화, AI 응답 검증, 전체 조립(네트워크 없이)"""
import json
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


def test_check_ai_drops_invented_numbers_and_claims():
    items = at.parse_feed(ANTH, "anthropic", r"anthropic|claude", NOW)
    a, b = items
    r = {"week_ko": "앤트로픽이 Claude Opus 5 를 공개했다. 투자 규모는 $13 billion.", "items": [
        {"id": a["id"], "relevant": True, "title_ko": "앤트로픽, Claude Opus 5 공개", "summary_ko": "SWE-bench Verified 80.9%를 기록했다고 밝혔다.",
         "why_ko": "코딩 자동화 수준이 2배 올랐다", "type": "model", "imp": 9,
         "claims": [{"model": "Claude Opus 5", "bench": "SWE-bench Verified", "value": "80.9%"},
                    {"model": "Claude Opus 5", "bench": "GPQA", "value": "88%"},          # 기사에 없는 벤치마크
                    {"model": "Claude Opus 5", "bench": "SWE-bench Verified", "value": "81%"}]},  # 기사에 없는 값
        {"id": b["id"], "relevant": False, "title_ko": "", "summary_ko": "", "why_ko": "", "type": "business", "imp": 2, "claims": []},
        {"id": "nope", "relevant": True}]}
    ok, week = at.check_ai(r, items)
    g = ok[a["id"]]
    assert g["title_ko"] == "앤트로픽, Claude Opus 5 공개" and g["summary_ko"].startswith("SWE-bench")
    assert g["why_ko"] == ""            # '2배' 는 기사에 없는 숫자 → 버림
    assert g["imp"] == 3 and g["type"] == "model"
    assert g["claims"] == [{"model": "Claude Opus 5", "bench": "SWE-bench Verified", "value": "80.9%"}]
    assert ok[b["id"]] == {"relevant": False} and "nope" not in ok
    assert week.startswith("앤트로픽이")


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls, self.requests = reply, 0, 0

    def json_call(self, **kw):
        self.calls += 1
        self.requests += 1
        self.last = kw
        return self.reply(kw["user"])


def test_apply_ai_caches_and_skips_seen():
    items = at.parse_feed(ANTH, "anthropic", r"anthropic|claude", NOW)
    ids = [x["id"] for x in items]
    llm = FakeLLM(lambda user: {"week_ko": "한 줄", "items": [
        {"id": i, "relevant": True, "title_ko": "제목", "summary_ko": "요약", "why_ko": "이유", "type": "model", "imp": 2, "claims": []}
        for i in ids if f"[{i}]" in user]})
    hist: dict = {}
    assert at.apply_ai(items, hist, llm) == "한 줄"
    assert set(hist["seen"]) == set(ids) and llm.calls == 1
    assert at.apply_ai(items, hist, llm) == "" and llm.calls == 1  # 이미 요약한 기사는 다시 묻지 않음


def test_select_news_caps_and_orders():
    def it(i, co, d):
        return {"id": i, "co": co, "date": d, "title": i, "source": "s", "url": "https://x/" + i}
    items = [it("o1", "openai", "2026-12-16"), it("o2", "openai", "2026-12-15"), it("o3", "openai", "2026-12-14"),
             it("o4", "openai", "2026-12-13"), it("o5", "openai", "2026-12-12"), it("d1", "deepseek", "2026-12-11")]
    seen = {"o1": {"relevant": True, "imp": 1, "title_ko": "가"}, "o2": {"relevant": False}, "o3": {"relevant": True, "imp": 3},
            "o4": {"relevant": True, "imp": 2}, "o5": {"relevant": True, "imp": 1}}
    out = at.select_news(items, seen)
    assert [y["id"] for y in out] == ["o3", "o4", "o1", "d1"]  # 중요도 → 최신, 회사당 3건, 무관 제외
    assert out[2]["title_ko"] == "가" and out[2]["ai"] is True and out[3]["ai"] is False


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
    assert [b["id"] for b in d["arena"]["boards"]] == ["text", "coding"]  # webdev 는 없음 → 경고
    assert d["arena"]["boards"][0]["config"] == "text_style_control" and d["arena"]["asof"] == "2026-12-12"
    assert any(w.startswith("lmarena webdev") for w in d["warnings"])
    assert hist["arena"]["text"][-1] == {"asof": "2026-12-12", "ranks": {"m1": 1, "m2": 2}}
    assert {c["grp"] for c in d["companies"]} == {"us", "eu", "cn"} and len(d["companies"]) == 14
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
    assert no_sleep.count(at.PAUSE) == len(at.COMPANIES) - 1  # 회사 사이마다 쉼


def test_news_retry_budget_caps_total_wait(no_sleep):
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(429))) as c:
        stats: dict = {}
        out = at.collect_news(c, NOW, stats)
    assert out == [] and stats["failed"] == len(at.COMPANIES)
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


def test_apply_ai_retries_missing_korean_title_once():
    items = [{"id": "z1", "co": "anthropic", "date": "2026-12-16", "title": "Anthropic buys $17 billion of chips", "source": "R", "url": "https://x", "desc": ""}]
    hist = {"seen": {"z1": {"date": "2026-12-16", "relevant": True, "title_ko": "", "why_ko": "w"}}}
    calls = []
    llm = FakeLLM(lambda user: calls.append(user) or {"week_ko": "", "items": [
        {"id": "z1", "relevant": True, "title_ko": "앤트로픽, 170억 달러 칩 구매", "summary_ko": "", "why_ko": "", "type": "chip", "imp": 2, "claims": []}]})
    at.apply_ai(items, hist, llm)
    assert hist["seen"]["z1"]["title_ko"] == "앤트로픽, 170억 달러 칩 구매" and hist["seen"]["z1"]["retried"] is True
    hist["seen"]["z1"]["title_ko"] = ""
    at.apply_ai(items, hist, llm)  # 이미 한 번 다시 물었으면 더 묻지 않음
    assert len(calls) == 1
