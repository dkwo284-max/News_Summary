"""선별 로직 개선(2026-12-10): 지역별 압축 선별·4축 정렬 점수·피드 공정 사전 선별·지면 구성 통합·스냅샷/성적표/재현·재선별 복구."""
import copy
import json
from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import rank
import rerank
import scorecard
import snapshot
from common import Article, Source
from llm import GeminiLLM, RequestCapReached
from main import pop_hidden
from summarize import pick_reason, summarize_all

T = datetime(2026, 12, 10, 1, tzinfo=timezone.utc)
DAY = "2026-12-10"


def art(i, title, section="nz_national", score=6.0, priority=0.0, feed="f1", minutes=0, desc="", source=None, kind="other", tone="neutral"):
    a = Article(id=str(i), section=section, title=title, url=f"https://ex.nz/{i}", source=source or f"S{i}",
                published=T - timedelta(minutes=minutes), description=desc, feed_id=feed, publisher_domain="ex.nz")
    a.score, a.priority, a.kind, a.tone = score, priority, kind, tone
    return a


# ── 규칙 점수: 사건·재난 키워드에 가산하지 않음 ─────────────────────

def test_rules_do_not_boost_crime_or_disaster(cfg):
    plain = rank.heuristic_score(art(1, "Council reviews community hall opening hours"), cfg, "nz", T)[0]
    crime = rank.heuristic_score(art(2, "Police investigate burglary and assault"), cfg, "nz", T)[0]
    storm = rank.heuristic_score(art(3, "Storm brings flooding to Coromandel"), cfg, "nz", T)[0]
    visa = rank.heuristic_score(art(4, "Work visa changes announced for migrants"), cfg, "nz", T)[0]
    assert crime == plain and storm == plain and visa > plain


def test_prompt_keeps_crime_calm(cfg):
    p = rank._system_prompt(cfg, "nz")
    high = p.split("가중치 높음")[1].split("가중치 낮음")[0]
    assert "  - 치안:" not in high and "  - 기상재해:" not in high       # 7~10점 후보 목록에서 빠짐
    assert "치안·기상재해: 단건 사건·사고는 4~5점" in high
    assert "4축(a)" in p and "f=표시 글자" in p


# ── 정렬 점수 0~100 ────────────────────────────────────────

def test_priority_spreads_ties_with_axes(cfg):
    assert rank.priority_of(7, [], cfg) == 70.0
    assert rank.priority_of(7, [2, 2, 2, 2], cfg) == 70 + 0.5 * (6 + 3 + 3 + 3)
    assert rank.priority_of(7, [3, 3, 3, 3], cfg) > rank.priority_of(7, [3, 0, 1, 1], cfg) > rank.priority_of(7, [0, 0, 0, 0], cfg)
    assert rank.priority_of(10, [3, 3, 3, 3], cfg) == 100.0 and rank.priority_of(1, [0, 0, 0, 0], cfg) == 0.0
    a = art(1, "x")
    rank._heuristic_fill(a, cfg, "nz", T)
    assert a.scored_by == "rules" and a.axes == [] and a.priority == round(20 + 4.5 * a.score, 1) and a.priority <= 65


def test_order_breaks_ties_by_recency_not_keywords():
    old = art(1, "Visa rules", score=7, minutes=600)
    new = art(2, "Library opens", score=7, minutes=5)
    assert rank._top([old, new], 1)[0].id == "2"
    hi = art(3, "Library opens", score=7, priority=78, minutes=900)
    assert rank._top([old, new, hi], 1)[0].id == "3"


# ── 사전 선별: 피드별 몫 + 최신순 ─────────────────────────────

def test_preselect_is_feed_fair_newest_first():
    crime = [art(f"c{i}", f"Police incident {i}", feed="crime", minutes=i) for i in range(10)]
    school = [art(f"s{i}", f"School news {i}", feed="school", minutes=100 + i) for i in range(3)]
    multi = art("m", "Big story", feed="crime", minutes=500)
    multi.extra_sources = [Source("Other", "https://o.nz/1")]
    sport = art("x", "Rugby result", feed="sport", minutes=0)
    got = rank._preselect([*crime, *school, multi, sport], 8, low=lambda a: a.id == "x")
    ids = [a.id for a in got]
    assert ids[0] == "m"                                   # 여러 언론사가 함께 보도한 기사 먼저
    assert {"s0", "s1", "s2"} <= set(ids)                  # 키워드 없는 학교 소식도 자리를 받는다
    assert "x" not in ids                                  # 낮은 주제는 자리가 남을 때만
    assert ids[1:3] == ["c0", "s0"]                        # 피드마다 돌아가며 가장 최신부터


# ── 지면 구성 ─────────────────────────────────────────────

def _cfg(cfg, **slots):
    c = copy.deepcopy(cfg)
    c["slots"] = {**c.get("slots", {}), **slots}
    c["good_news"] = {"min_per_tab": 0, "tabs": []}
    rank._configure(c)
    return c


def test_weak_sections_are_not_forced_full(cfg):
    c = _cfg(cfg)
    pools = {
        "akl_health": [art("h1", "GP fees rise", "akl_health", score=4), art("h2", "Clinic hours change", "akl_health", score=4)],
        "akl_safety": [art(f"p{i}", f"Burglary in suburb {i}", "akl_safety", score=4, source=f"P{i}") for i in range(4)],
        "akl_local": [art("l1", "Market returns", "akl_local", score=7)],
    }
    got = rank.assemble_group(["akl_safety", "akl_local", "akl_health"], pools, 22, c, set())
    assert len(got["akl_health"]) == 1          # 둘째 칸은 5점 이상일 때만 → 4점 기사로 억지로 채우지 않음
    assert len(got["akl_safety"]) == 3          # 치안은 min_n 3·min_score 4 → 3칸 유지


def test_overlap_penalty_prefers_a_different_story(cfg):
    c = _cfg(cfg, min_per_section=1)
    pools = {
        "akl_local": [art("a", "Northcote night market returns with food trucks", "akl_local", 7, 70, minutes=1),
                      art("b", "Northcote night market food trucks draw crowds", "akl_local", 7, 68, minutes=2)],
        "akl_life": [art("c", "Waiheke vineyard festival tickets on sale", "akl_life", 7, 60, minutes=3),
                     art("d", "Devonport seaside cinema screenings announced", "akl_life", 7, 58, minutes=4)],
    }
    got = rank.assemble_group(["akl_local", "akl_life"], pools, 3, c, set())
    ids = {a.id for v in got.values() for a in v}
    assert ids == {"a", "c", "d"}               # b(68) 는 a 와 겹쳐 −12 → d(58) 가 들어간다


def test_topic_bonus_covers_a_new_reader_topic(cfg):
    c = _cfg(cfg, min_per_section=1)
    pools = {"akl_local": [art("a", "Ponsonby gallery hosts summer exhibition", "akl_local", 7, 70, minutes=1),
                           art("b", "New bus lanes planned for Dominion Road", "akl_local", 7, 66, minutes=2),
                           art("c", "Mission Bay fountain restored", "akl_local", 7, 68, minutes=3)]}
    got = rank.assemble_group(["akl_local"], pools, 2, c, set())
    assert {a.id for a in got["akl_local"]} == {"a", "b"}    # 교통(아직 안 다룬 생활 주제) +6 → c(68) 대신 b(66)
    assert ("교통" in dict(rank.reader_topics(c))) and ("교육" in dict(rank.reader_topics(c)))


def test_group_respects_used_ids_and_source_cap(cfg):
    c = _cfg(cfg, min_per_section=1)
    pools = {"akl_local": [art(f"x{i}", f"Unrelated local story number {i} {'abcdefgh'[i]}", "akl_local", 7, 70 - i, source="Same") for i in range(5)]}
    got = rank.assemble_group(["akl_local"], pools, 5, c, {"x0"})
    ids = [a.id for a in got["akl_local"]]
    assert "x0" not in ids and len(ids) == rank.MAX_PER_SOURCE


# ── '고른 이유' ────────────────────────────────────────────

def test_pick_reason_uses_strong_axes_only():
    a = art(1, "x")
    a.axes = [3, 1, 2, 0]
    assert pick_reason(a) == ("내 생활과 직결 · 새로운 전개", "Directly affects you · New development")
    a.axes = [1, 1, 1, 1]
    assert pick_reason(a) == ("", "")
    a.axes, a.radar_score = [], 8
    assert pick_reason(a)[0] == "이민 관련도 8/10"


# ── 스냅샷·성적표·재현 ─────────────────────────────────────

class AI:
    """선별(압축 응답)·요약을 흉내내는 가짜 AI. requests 는 성공한 호출만 센다(실제와 같게)."""
    provider = "fake"

    def __init__(self, max_requests=9, fail_rank=False, boost=(), junk=()):
        self.max_requests, self.requests, self.calls = max_requests, 0, []
        self.fail_rank, self.boost, self.junk = fail_rank, set(boost), set(junk)

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        if self.requests >= self.max_requests:
            raise RequestCapReached("cap")
        self.calls.append(task)
        if task == "rank":
            if self.fail_rank:
                raise RuntimeError("gemini HTTP 503")
            rows = []
            for line in user.splitlines():
                if " | " in line:
                    i = line.split(" | ", 1)[0]
                    hot = i in self.boost
                    rows.append({"i": i, "s": 9 if hot else 5, "a": [3, 3, 2, 2] if hot else [1, 1, 1, 1], "d": "", "f": "j" if i in self.junk else "",
                                 "c": "society", "k": "other", "o": "neutral", "t": "none", "x": 0})
            self.requests += 1
            return {"r": rows}
        ids = [line[5:] for line in user.splitlines() if line.startswith("[id] ")]
        secs = {s for line in user.splitlines() if line.startswith("[섹션] ") for s in line[5:].split(", ")}
        self.requests += 1
        return {"briefings": [{"section": k, "briefing": f"{k} 요약", "briefing_en": ""} for k in secs],
                "items": [{"id": i, "title_ko": f"요약 {i}", "summary_ko": ["첫 줄"], "why_it_matters": "", "tags": []} for i in ids]}


def _articles():
    out = []
    for i in range(24):
        out.append(art(f"n{i}", f"National story {i} {'abcdefghijklmnopqrstuvwx'[i]} report", "nz_national", feed=f"nf{i % 4}", minutes=i * 7, source=f"N{i % 6}"))
    for i in range(24):
        out.append(art(f"a{i}", f"Auckland suburb {i} {'abcdefghijklmnopqrstuvwx'[i]} update", "nz_auckland", feed=f"af{i % 4}", minutes=i * 5, source=f"A{i % 6}"))
    for i in range(16):
        out.append(art(f"k{i}", f"한국 소식 {i}번 {'가나다라마바사아자차카타파하거너'[i]}", "kr_society", feed="kf", minutes=i * 3, source=f"K{i % 5}"))
    for a in out:
        a.score, a.priority = 0.0, 0.0
    return out


def _brief_from_rules(cfg, tmp_path):
    """AI 선별이 실패한 날을 재현: 규칙 선별 → 스냅샷 저장 → 요약(오프라인) 브리핑."""
    chosen = rank.select(_articles(), cfg, AI(fail_rank=True), T)
    assert rank.FAILED
    snap = snapshot.build(DAY, rank.STATS, True)
    snap["card"] = scorecard.day_card(snap, cfg)
    snapshot.write(tmp_path, DAY, snap)
    sections = summarize_all(chosen, cfg, None)
    pop_hidden(sections, cfg, chosen)
    return {"date": DAY, "sections": sections, "meta": {"rank_fallback": True, "degraded": False}, "extras": {}}


def test_snapshot_roundtrip_is_deterministic_and_pruned(cfg, tmp_path):
    rank.select(_articles(), cfg, None, T)
    snap = snapshot.build(DAY, rank.STATS, False)
    p = snapshot.write(tmp_path, DAY, snap)
    first = p.read_bytes()
    snapshot.write(tmp_path, DAY, snap)
    assert p.read_bytes() == first                         # 같은 내용이면 같은 파일 (커밋 차이 없음)
    back = snapshot.load(tmp_path, DAY)
    assert back["candidates"] and back["chosen"] and back["funnel"]["preselect"]
    old = snapshot.path_for(tmp_path, "2026-10-01")
    old.write_bytes(first)
    snapshot.prune(tmp_path, DAY)
    assert not old.exists() and p.exists()


def test_replay_reproduces_the_saved_selection(cfg, tmp_path):
    from replay import override, replay
    rank.select(_articles(), cfg, AI(boost={"n3", "a5", "k2"}), T)
    snap = snapshot.build(DAY, rank.STATS, False)
    chosen, out = replay(json.loads(json.dumps(snap)), cfg)
    assert {k: [a.id for a in v] for k, v in chosen.items() if k in snap["chosen"]} == snap["chosen"]
    # 가중치를 바꾸면 다시 계산된 정렬 점수로 구성된다 (AI 요청 없음)
    c2 = override(cfg, ["scoring.axes.relevance=0", "assembly.overlap_penalty=50"])
    assert c2["scoring"]["axes"]["relevance"] == 0 and cfg["scoring"]["axes"]["relevance"] == 6
    replay(json.loads(json.dumps(snap)), c2)


def test_scorecard_counts(cfg, tmp_path):
    rank.select(_articles(), cfg, AI(boost={"n3"}), T)
    snap = snapshot.build(DAY, rank.STATS, False)
    card = scorecard.day_card(snap, cfg)
    assert card["ai_share"] == 100 and card["chosen"] == sum(len(v) for v in snap["chosen"].values())
    assert card["topics_total"] == len(rank.reader_topics(cfg)) and 0 <= card["cut_pct"] <= 100
    snap["card"] = card
    snapshot.write(tmp_path, DAY, snap)
    w = scorecard.week(tmp_path, DAY)
    assert w["days"] == 1 and w["ai_share"] == 100 and w["rule_days"] == 0 and w["by_day"][0]["date"] == DAY
    assert scorecard.describe(card).startswith("AI 채점 100%")


# ── 재선별 (AI 선별 실패일 복구) ─────────────────────────────

def _all_ids(brief):
    return [it["id"] for s in brief["sections"].values() for it in s.get("items", []) if not it.get("carried_from")]


def test_rerank_rescues_a_rules_day(cfg, tmp_path):
    brief = _brief_from_rules(cfg, tmp_path)
    assert rerank.wanted(brief, tmp_path)
    before = copy.deepcopy(brief)
    llm = AI(boost={"n20", "n21", "a22", "k15"})
    res = rerank.rerank(brief, cfg, llm, tmp_path, now=T, fetch_bodies=False)
    assert res["rescored"] == ["nz", "kr"] and llm.calls[:2] == ["rank", "rank"]
    assert res["sections"] and not res["pending"]
    ids = _all_ids(brief)
    assert len(ids) == len(set(ids))                              # 탭 사이 중복 없음
    assert {"n20", "a22", "k15"} & set(ids)                       # AI 가 높게 본 기사가 들어온다
    m = brief["meta"]
    assert m["rank_fallback"] is False and m["rank_retries"] == 1 and m["reranked"]["requests"] == llm.requests
    snap = snapshot.load(tmp_path, DAY)
    assert snap["rank_failed"] is False and all(r["by"] == "ai" for r in snap["candidates"]) and snap["reranked"]
    assert snap["card"]["ai_share"] == 100
    assert not rerank.wanted(brief, tmp_path)
    for k in res["sections"]:                                     # 다시 요약한 탭: AI 요약 + 고른 이유
        for it in brief["sections"][k]["items"]:
            assert it["title_ko"].startswith("요약 ") and len(it.get("axes", [])) == 4
    for k, sec in brief["sections"].items():                      # 다시 요약하지 않은 탭은 요약 문장이 그대로
        if k not in res["sections"]:
            assert [it["summary_ko"] for it in sec["items"]] == [it["summary_ko"] for it in before["sections"][k]["items"] if it["id"] in {x["id"] for x in sec["items"]}]


def test_rerank_failure_changes_nothing_and_stops_after_two_tries(cfg, tmp_path):
    brief = _brief_from_rules(cfg, tmp_path)
    before = copy.deepcopy(brief["sections"])
    for n in (1, 2):
        res = rerank.rerank(brief, cfg, AI(fail_rank=True), tmp_path, now=T, fetch_bodies=False)
        assert not res["rescored"] and not res["sections"] and brief["sections"] == before
        assert brief["meta"]["rank_retries"] == n and brief["meta"]["rank_fallback"] is True
    assert not rerank.wanted(brief, tmp_path)


def test_rerank_within_budget_then_finishes_without_rescoring(cfg, tmp_path):
    brief = _brief_from_rules(cfg, tmp_path)
    llm = AI(max_requests=3, boost={"n20", "n21", "a22", "a23", "k15"})
    res = rerank.rerank(brief, cfg, llm, tmp_path, now=T, fetch_bodies=False)
    assert llm.requests == 3 and len(res["sections"]) >= 1 and res["pending"]
    assert brief["meta"]["rank_fallback"] is True                 # 남은 묶음이 있어 한 번 더
    ids = _all_ids(brief)
    assert len(ids) == len(set(ids))
    llm2 = AI(max_requests=9)
    res2 = rerank.rerank(brief, cfg, llm2, tmp_path, now=T, fetch_bodies=False)
    assert "rank" not in llm2.calls and not res2["rescored"]      # 점수는 스냅샷에 저장돼 다시 매기지 않는다
    assert not res2["pending"] and brief["meta"]["rank_fallback"] is False
    ids = _all_ids(brief)
    assert len(ids) == len(set(ids))


def test_rerank_drops_ai_junk_from_sections_it_could_not_resummarize(cfg, tmp_path):
    """예산이 모자라 옛 구성을 둔 탭에서도, 재채점에서 AI 가 '싣지 않음'(해외·무관)으로 본 기사는 뺀다."""
    brief = _brief_from_rules(cfg, tmp_path)
    firsts = {k: [it["id"] for it in s.get("items", []) if not it.get("carried_from")] for k, s in brief["sections"].items()}
    junk = {ids[0] for ids in firsts.values() if len(ids) >= 2}
    llm = AI(max_requests=3, junk=junk)
    res = rerank.rerank(brief, cfg, llm, tmp_path, now=T, fetch_bodies=False)
    assert res["pending"] and res["dropped"]
    for k in res["pending"]:
        ids = [it["id"] for it in brief["sections"][k]["items"]]
        assert ids and not (set(ids) & junk)                        # 옛 구성은 두되 '싣지 않음' 기사는 빠진다
        if len(firsts.get(k, [])) >= 2:
            assert res["dropped"][k] == [firsts[k][0]]
    assert brief["meta"]["reranked"]["dropped"] == res["dropped"]
    assert not (set(_all_ids(brief)) & junk)


def test_rerank_waits_when_budget_is_too_small(cfg, tmp_path):
    brief = _brief_from_rules(cfg, tmp_path)
    res = rerank.rerank(brief, cfg, AI(max_requests=1), tmp_path, now=T, fetch_bodies=False)
    assert not res["rescored"] and brief["meta"].get("rank_retries", 0) == 0   # 시도 횟수를 쓰지 않음


def test_retry_gate_and_repair_only_use_rerank(cfg, tmp_path, monkeypatch):
    import main as main_mod
    import llm as llm_mod
    import incidents
    import notify
    brief = _brief_from_rules(cfg, tmp_path)
    (tmp_path / f"{DAY}.json").write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
    fake = AI(boost={"n20", "a22"})
    fake.log_report = lambda: {"requests": fake.requests}
    monkeypatch.setattr(llm_mod, "make_llm", lambda c: fake)
    monkeypatch.setattr(main_mod, "set_output", lambda *a, **k: None)
    monkeypatch.setattr(incidents, "update_incidents", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr(notify, "notify", lambda *a, **k: sent.append(1))
    import insight
    monkeypatch.setattr(insight, "attach_insights", lambda *a, **k: 0)
    import summarize
    monkeypatch.setattr(summarize, "attach_excerpts", lambda *a, **k: None)
    now = datetime(2026, 12, 10, 4, 0, tzinfo=timezone(timedelta(hours=13)))
    from types import SimpleNamespace
    rc = main_mod.repair_only(cfg, tmp_path, brief, now, 1, SimpleNamespace(ignore_cap=True))
    assert rc == 0 and fake.calls.count("rank") == 2
    saved = json.loads((tmp_path / f"{DAY}.json").read_text(encoding="utf-8"))
    assert saved["meta"]["rank_fallback"] is False and saved["meta"]["rank_retries"] == 1 and not sent


# ── 선별 요청만 긴 응답 대기 ───────────────────────────────

def test_gemini_rank_uses_its_own_timeout(cfg):
    seen = []

    def handler(req):
        seen.append(req.extensions.get("timeout", {}).get("read"))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}], "usageMetadata": {}})
    cfg["llm"]["gemini"]["rank_timeout_seconds"] = 150
    cfg["llm"]["gemini"]["min_interval_seconds"] = 0
    llm = GeminiLLM(cfg, client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    llm.min_interval = 0
    llm.json_call(task="rank", system="s", user="u", schema={"type": "object"})
    llm.json_call(task="summary", system="s", user="u", schema={"type": "object"})
    assert seen[0] == 150 and seen[1] != 150
