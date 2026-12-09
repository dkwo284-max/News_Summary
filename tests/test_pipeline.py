import json
from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from build import BriefValidationError, prune_and_index, validate, write_brief
from common import Article, Source
import httpx

from llm import ClaudeLLM, GeminiLLM, LLMError, RequestCapReached, make_llm, to_gemini_schema
from main import main, should_run
from make_fixtures import FIXTURE_NOW
from notify import compose
from rank import heuristic_score, select
from summarize import clamp_line, summarize_all, summarize_region

T = datetime(2026, 10, 15, 20, tzinfo=timezone.utc)


import rank as rank_mod  # noqa: E402


def art(i, title, section="nz_national", desc=""):
    return Article(id=str(i), section=section, title=title, url=f"https://ex.co.nz/{i}", source="RNZ", published=T,
                   description=desc, publisher_domain="ex.co.nz")


class FakeLLM:
    """rank / summary 호출을 흉내내는 가짜 AI (네트워크 없음)."""

    provider = "fake"

    def __init__(self):
        self.calls = []

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        self.calls.append({"task": task, "user": user, "system": system})
        if task == "rank":
            rows = []
            for line in user.splitlines():
                if " | " not in line:
                    continue
                i, rest = line.split(" | ", 1)
                i = i.split("] ")[-1]  # 한국·뉴질랜드 통합 선별은 줄 앞에 [KR]/[NZ] 가 붙는다
                visa = "visa" in rest.lower()
                rows.append({"id": i, "score": 9 if visa else 5, "immigration": visa, "radar": 8 if visa else 0})
            return {"scores": rows}
        ids, secs = [], set()
        for line in user.splitlines():
            if line.startswith("[id] "):
                ids.append(line[5:])
            if line.startswith("[섹션] "):
                secs.update(line[5:].split(", "))
        nz = "이 독자에게" in system
        return {"briefings": [{"section": k, "briefing": f"{k} 한 줄"} for k in secs],
                "items": [{"id": i, "title_ko": f"번역 제목 {i}", "summary_ko": ["가" * 100, "둘째 줄", "셋째 줄", "넷째 줄"],
                           "why_it_matters": "이민 준비자에게 의미" if nz else "", "tags": ["비자", "주거"]} for i in ids]}


# ── 선별 ──

def test_heuristic_prefers_immigration_over_sports(cfg):
    visa, _ = heuristic_score(art(1, "Work visa changes announced for migrants"), cfg, "nz", FIXTURE_NOW), None
    rugby, _ = heuristic_score(art(2, "All Blacks win rugby match"), cfg, "nz", FIXTURE_NOW), None
    assert visa[0] > rugby[0] and visa[1] is True and rugby[1] is False
    assert rugby[0] < 3


def test_select_with_llm_builds_immigration_radar(cfg):
    topics = ["harbour bridge", "school zones", "hospital waits", "power prices", "dairy exports", "kiwifruit season",
              "train timetables", "ferry fares", "library hours", "water meters", "cycle lanes", "tourism numbers"]
    items = [art(i, f"New visa rules for {t}" if i % 3 == 0 else f"Council report on {t}") for i, t in enumerate(topics)]
    items.append(art(99, "INZ notice", section="nz_immigration"))
    llm = FakeLLM()
    chosen = select(items, cfg, llm, FIXTURE_NOW)
    assert [c["task"] for c in llm.calls] == ["rank"]  # 채점 1회 (이슈 묶기는 같은 호출의 same_as)
    # 레이더에 실린 비자 기사는 뉴질랜드 탭(사회·교육·경제·정치)에서 빠짐
    nz = [a for k in ("nz_society", "nz_education", "nz_economy", "nz_politics") for a in chosen[k]]
    assert nz and {a.id for a in nz}.isdisjoint({a.id for a in chosen["nz_immigration"]})
    assert {a.id for a in chosen["nz_national"]} == {a.id for a in nz}  # 묶음 = 카테고리 섹션의 합

    radar_ids = {a.id for a in chosen["nz_immigration"]}
    assert {"0", "3", "6", "9"} <= radar_ids
    assert all(a.section == "nz_immigration" for a in chosen["nz_immigration"])


# ── 요약 ──

def test_summarize_region_single_request_and_postprocess(cfg):
    a, b = art(1, "Visa change"), art(2, "Rent rise", section="nz_auckland")
    a.score, b.score = 8, 6
    imm = art(1, "Visa change", section="nz_immigration")  # 같은 기사가 이민 레이더에도 있음
    imm.score = 8
    llm = FakeLLM()
    cfg = {**cfg, "llm": {**cfg["llm"], "summary_groups": []}}   # 묶음 없음: 지역 전체를 요청 1회로
    chosen = {"nz_national": [a], "nz_auckland": [b], "nz_immigration": [imm]}
    out = summarize_region("nz", ["nz_national", "nz_auckland", "nz_immigration"], chosen, cfg, llm)
    assert len(llm.calls) == 1 and llm.calls[0]["task"] == "summary"
    assert llm.calls[0]["user"].count("[id] 1") == 1  # 중복 기사는 한 번만 전송
    item = out["nz_national"]["items"][0]
    assert len(item["summary_ko"]) == 3 and all(len(x) <= 80 for x in item["summary_ko"])
    assert item["why_it_matters"] and item["sources"][0]["url"].startswith("https://")
    assert item["importance"] == 8 and out["nz_national"]["briefing"] == "nz_national 한 줄"
    assert out["nz_immigration"]["items"][0]["title_ko"] == "번역 제목 1"


def test_summarize_all_uses_two_requests(cfg):
    kr = art(1, "금리 동결", section="kr_economy")
    kr.score = 7
    llm = FakeLLM()
    out = summarize_all({"kr_economy": [kr], "nz_society": [art(2, "Visa")]}, cfg, llm)
    assert len(llm.calls) == 2
    assert "nz_national" not in out and out["nz_society"]["items"][0]["why_it_matters"]
    assert "why_it_matters" not in out["kr_economy"]["items"][0]
    assert out["kr_society"]["items"] == []


def test_summarize_region_chunks_and_keeps_partial_success(cfg):
    """기사가 많으면 묶음으로 나눠 요청하고, 한 묶음이 실패해도 나머지 요약은 남는다."""
    cfg = {**cfg, "llm": {**cfg.get("llm", {}), "summary_chunk": 2}}
    a = [art(i, f"Story {i}") for i in range(1, 4)]
    b = [art(i, f"Akl {i}", section="nz_auckland") for i in range(4, 6)]

    class Flaky(FakeLLM):
        def json_call(self, **kw):
            if "[id] 5" in kw["user"]:
                self.calls.append(kw)
                raise LLMError("503")
            return super().json_call(**kw)
    llm = Flaky()
    out = summarize_region("nz", ["nz_national", "nz_auckland"], {"nz_national": a, "nz_auckland": b}, cfg, llm)
    assert len(llm.calls) == 3  # 5건 → 2·2·1
    assert "error" not in out["nz_national"] and out["nz_national"]["items"][0]["title_ko"] == "번역 제목 1"
    assert out["nz_national"]["briefing"] == "nz_national 한 줄"
    bad = out["nz_auckland"]
    titles = {it["id"]: it["title_ko"] for it in bad["items"]}
    assert bad["error"] == "503" and titles["4"] == "번역 제목 4" and titles["5"] != "번역 제목 5"
    # 전부 실패하면 예전과 같이 원문 대체 + error
    class Boom:
        def json_call(self, **kw):
            raise LLMError("down")
    allbad = summarize_region("nz", ["nz_national"], {"nz_national": a}, cfg, Boom())
    assert allbad["nz_national"]["error"] == "down"


def test_summarize_failure_falls_back(cfg):
    class Boom:
        def json_call(self, **kw):
            raise LLMError("down")
    a = art(1, "Visa change", desc="First sentence. Second one.")
    sec = summarize_region("nz", ["nz_national"], {"nz_national": [a]}, cfg, Boom())["nz_national"]
    assert sec["items"][0]["summary_ko"] == ["First sentence.", "Second one."]
    assert sec["items"][0]["why_it_matters"]
    assert "error" in sec


def test_clamp_line():
    assert clamp_line("가" * 81) == "가" * 79 + "…"
    assert len(clamp_line("가" * 81)) == 80
    assert clamp_line("- 짧은 문장") == "짧은 문장"


# ── AI 래퍼: Gemini ──

def _gemini(cfg, handler, sleeps=None):
    import os
    os.environ["GEMINI_API_KEY"] = "test-key"
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiLLM(cfg, client=client, sleep=(sleeps.append if sleeps is not None else lambda s: None))


def _gemini_ok(text='{"ok": 1}', finish="STOP"):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 200, "thoughtsTokenCount": 0}}


def test_gemini_request_shape_and_zero_cost(cfg):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=_gemini_ok())

    llm = _gemini(cfg, handler)
    schema = {"type": "object", "properties": {"x": {"type": "array", "items": {"type": "string"}}},
              "required": ["x"], "additionalProperties": False}
    assert llm.json_call(task="rank", system="s", user="u", schema=schema) == {"ok": 1}
    req = seen[0]
    assert "gemini-3.8-flash-lite:generateContent" in str(req.url)
    assert "key=" not in str(req.url) and req.headers["x-goog-api-key"] == "test-key"
    body = json.loads(req.content)
    gc = body["generationConfig"]
    assert gc["responseMimeType"] == "application/json"
    assert gc["responseSchema"]["type"] == "OBJECT" and "additionalProperties" not in gc["responseSchema"]
    assert "thinkingConfig" not in gc
    rep = llm.report()
    assert rep["total_cost_usd"] == 0 and rep["requests"] == 1 and rep["provider"] == "gemini"


def test_gemini_request_cap(cfg):
    cfg["llm"]["max_requests_per_run"] = 2
    llm = _gemini(cfg, lambda req: httpx.Response(200, json=_gemini_ok()))
    llm.json_call(task="rank", system="s", user="u", schema={})
    llm.json_call(task="summary", system="s", user="u", schema={})
    with pytest.raises(RequestCapReached):
        llm.json_call(task="summary", system="s", user="u", schema={})


def test_gemini_503_moves_to_next_model(cfg):
    urls, sleeps = [], []

    def handler(req):
        urls.append(str(req.url))
        if "gemini-flash-lite-latest:" in str(req.url):   # 요약 모델 목록의 첫 번째(Flash-Lite)
            return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})
        return httpx.Response(200, json=_gemini_ok('{"ok": 3}'))

    llm = _gemini(cfg, handler, sleeps)
    assert llm.json_call(task="summary", system="s", user="u", schema={}) == {"ok": 3}
    assert len(urls) == 2 and "gemini-3.8-flash:" in urls[1] and 20.0 not in sleeps   # 빠른 전환: 같은 모델을 기다리지 않고 바로 다음 모델


def test_gemini_429_retries_once_then_errors(cfg):
    cfg["llm"]["gemini"]["rounds"] = 1
    calls, sleeps = [], []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})

    llm = _gemini(cfg, handler, sleeps)
    with pytest.raises(LLMError, match="429"):
        llm.json_call(task="rank", system="s", user="u", schema={})
    n = len(cfg["llm"]["gemini"]["rank_model"])
    assert len(calls) == n and 60.0 not in sleeps  # 첫 라운드는 기다리지 않고 후보를 한 번씩 (재시도는 둘째 라운드부터)
    cfg["llm"]["gemini"]["fast_fallback"] = False
    calls.clear()
    with pytest.raises(LLMError, match="429"):
        _gemini(cfg, handler, sleeps).json_call(task="rank", system="s", user="u", schema={})
    assert len(calls) == 2 * n and 60.0 in sleeps  # 끄면 예전처럼 모델마다 1회 재시도


def test_gemini_429_then_success(cfg):
    responses = [httpx.Response(429, json={}), httpx.Response(200, json=_gemini_ok('{"ok": 2}'))]
    llm = _gemini(cfg, lambda req: responses.pop(0))
    assert llm.json_call(task="rank", system="s", user="u", schema={}) == {"ok": 2}


def test_gemini_bad_finish_and_blocked(cfg):
    llm = _gemini(cfg, lambda req: httpx.Response(200, json=_gemini_ok("{", finish="MAX_TOKENS")))
    with pytest.raises(LLMError, match="MAX_TOKENS"):
        llm.json_call(task="summary", system="s", user="u", schema={})
    llm = _gemini(cfg, lambda req: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(LLMError, match="SAFETY"):
        llm.json_call(task="summary", system="s", user="u", schema={})


def test_gemini_rank_failure_uses_heuristic(cfg):
    llm = _gemini(cfg, lambda req: httpx.Response(500, text="boom"))
    chosen = select([art(1, "Work visa changes for migrants"), art(2, "All Blacks rugby match")], cfg, llm, FIXTURE_NOW)
    assert [a.id for a in chosen["nz_immigration"]] == ["1"]  # 휴리스틱: 취업비자 → 레이더
    assert chosen["nz_national"] == []                         # 럭비는 점수 미달, 비자 기사는 레이더로 이동


def test_gemini_invalid_key_stops_further_requests(cfg):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(400, json={"error": {"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}})

    llm = _gemini(cfg, handler)
    for _ in range(3):
        with pytest.raises(LLMError):
            llm.json_call(task="rank", system="s", user="u", schema={})
    assert len(calls) == 1


def test_gemini_model_404_falls_back_and_remembers(cfg):
    urls = []

    def handler(req):
        urls.append(str(req.url))
        if "3.8-flash-lite" in str(req.url):
            return httpx.Response(404, json={"error": {"message": "no longer available"}})
        return httpx.Response(200, json=_gemini_ok())

    llm = _gemini(cfg, handler)
    llm.json_call(task="rank", system="s", user="u", schema={})
    llm.json_call(task="rank", system="s", user="u", schema={})
    assert ["3.8-flash-lite" in u for u in urls] == [True, False, False]
    assert "flash-lite-latest" in urls[1] and urls[1] == urls[2]
    assert llm.requests == 2


def test_gemini_all_models_404(cfg):
    llm = _gemini(cfg, lambda req: httpx.Response(404, json={}))
    with pytest.raises(LLMError, match="404"):
        llm.json_call(task="summary", system="s", user="u", schema={})


def test_to_gemini_schema_nested():
    out = to_gemini_schema({"type": "object", "additionalProperties": False,
                            "properties": {"a": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                                            "properties": {"b": {"type": "integer"}}}}}})
    assert out == {"type": "OBJECT", "properties": {"a": {"type": "ARRAY", "items": {"type": "OBJECT",
                                                                                      "properties": {"b": {"type": "INTEGER"}}}}}}


def test_make_llm_requires_key(cfg, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        make_llm(cfg)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert make_llm(cfg).provider == "gemini"


# ── AI 래퍼: Claude (선택) ──

def _resp(text, stop="end_turn", model="claude-haiku-5-5"):
    return SimpleNamespace(model=model, stop_reason=stop, usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
                           content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)])


def test_claude_wrapper_usage_and_fallback_kwargs(cfg):
    seen = {}
    client = SimpleNamespace(
        messages=SimpleNamespace(create=lambda **kw: seen.setdefault("plain", kw) and _resp('{"ok": 1}')),
        beta=SimpleNamespace(messages=SimpleNamespace(
            create=lambda **kw: seen.setdefault("beta", kw) and _resp('{"ok": 2}', model="claude-sonnet-5-5"))),
    )
    llm = ClaudeLLM(cfg, client=client)
    assert llm.json_call(task="rank", system="s", user="u", schema={}) == {"ok": 1}
    assert llm.json_call(task="summary", system="s", user="u", schema={}) == {"ok": 2}
    assert seen["plain"]["model"] == "claude-haiku-5-5"
    assert seen["plain"]["output_config"]["format"]["type"] == "json_schema"
    assert "tool_choice" not in seen["plain"]
    assert seen["beta"]["fallbacks"] == "default" and seen["beta"]["betas"] == ["server-side-fallback-2026-07-01"]
    rep = llm.report()
    assert rep["models"]["claude-haiku-5-5"]["cost_usd"] == pytest.approx(0.0002)
    assert rep["models"]["claude-sonnet-5-5"]["cost_usd"] == pytest.approx(0.004)


def test_claude_wrapper_refusal(cfg):
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: _resp("", stop="refusal")))
    with pytest.raises(LLMError):
        ClaudeLLM(cfg, client=client).json_call(task="rank", system="s", user="u", schema={})


# ── 스키마 · 저장 ──

def _brief(cfg, why="의미"):
    item = {"id": "a", "title_ko": "제목", "summary_ko": ["한 줄"], "tags": [], "importance": 5,
            "sources": [{"name": "RNZ", "url": "https://rnz.co.nz/x"}], "why_it_matters": why}
    return {"date": "2026-10-16", "generated_at": "2026-10-16T07:42:00+09:00", "timezone": "Asia/Seoul",
            "sections": {k: {"label": v["label"], "briefing": "", "items": [dict(item)] if k == "nz_national" else []}
                         for k, v in cfg["sections"].items()},
            "extras": {"nzd_krw": 812.3, "auckland_weather": {"max": 18, "min": 11, "desc": "맑음"}}}


def test_schema_accepts_valid(cfg):
    validate(_brief(cfg), cfg)


def test_schema_requires_why_for_nz(cfg):
    with pytest.raises(BriefValidationError, match="why_it_matters"):
        validate(_brief(cfg, why=""), cfg)


def test_schema_requires_source_link(cfg):
    b = _brief(cfg)
    b["sections"]["nz_national"]["items"][0]["sources"] = []
    with pytest.raises(BriefValidationError):
        validate(b, cfg)
    b["sections"]["nz_national"]["items"][0]["sources"] = [{"name": "x", "url": "javascript:alert(1)"}]
    with pytest.raises(BriefValidationError):
        validate(b, cfg)


def test_write_prune_index(cfg, tmp_path):
    for d in ("2026-09-01", "2026-09-20", "2026-10-15"):
        (tmp_path / f"{d}.json").write_text("{}")
    write_brief(_brief(cfg), tmp_path)
    dates = prune_and_index(tmp_path, date(2026, 10, 16), 30)
    assert dates == ["2026-10-16", "2026-10-15", "2026-09-20"]
    assert not (tmp_path / "2026-09-01.json").exists()
    assert json.loads((tmp_path / "latest.json").read_text())["date"] == "2026-10-16"
    assert json.loads((tmp_path / "index.json").read_text())["dates"][0] == "2026-10-16"


# ── 실행 시각 게이트 ──

@pytest.mark.parametrize("tzname,utc_iso,expected", [
    ("Asia/Seoul", "2026-10-15T21:30:00+00:00", True),        # 06:30 KST
    ("Asia/Seoul", "2026-10-15T20:30:00+00:00", False),       # 05:30 KST (run_hour 6 전)
    ("Pacific/Auckland", "2026-10-15T17:05:00+00:00", True),  # 06:05 NZDT (UTC+13, 서머타임)
    ("Pacific/Auckland", "2026-06-15T18:05:00+00:00", True),  # 06:05 NZST (UTC+12)
    ("Pacific/Auckland", "2026-06-15T17:30:00+00:00", False), # 05:30 NZST
])
def test_should_run_gate(cfg, tmp_path, tzname, utc_iso, expected):
    cfg["timezone"] = tzname
    cfg["run_hour"], cfg["catchup_until_hour"] = 6, 7
    local = datetime.fromisoformat(utc_iso).astimezone(ZoneInfo(tzname))
    assert should_run(cfg, local, tmp_path)[0] is expected


@pytest.mark.parametrize("utc_iso,expected", [
    ("2026-11-18T14:00:00+00:00", True),   # 03:00 NZDT — cron-job.org 주 실행
    ("2026-11-18T19:59:00+00:00", True),   # 08:59 NZDT — 복구 창 마지막
    ("2026-11-18T20:00:00+00:00", False),  # 09:00 NZDT — 창 밖
    ("2026-11-18T13:55:00+00:00", False),  # 02:55 NZDT — 너무 이름
])
def test_should_run_morning_window(cfg, tmp_path, utc_iso, expected):
    assert (cfg["run_hour"], cfg["catchup_until_hour"]) == (3, 9)
    local = datetime.fromisoformat(utc_iso).astimezone(ZoneInfo("Pacific/Auckland"))
    assert should_run(cfg, local, tmp_path)[0] is expected


def test_should_run_skips_when_already_generated(cfg, tmp_path):
    local = datetime(2026, 10, 16, 7, 30, tzinfo=ZoneInfo("Asia/Seoul"))
    (tmp_path / "2026-10-16.json").write_text("{}")
    assert should_run(cfg, local, tmp_path)[0] is False


def test_compose_hides_politics(cfg):
    b = _brief(cfg)
    b["sections"]["kr_politics"]["items"] = [b["sections"]["nz_national"]["items"][0]]
    b["sections"]["kr_politics"]["briefing"] = "정치 브리핑"
    text = compose(b, cfg)
    assert "정치 브리핑" not in text and "812.3" in text and cfg["output"]["app_url"] in text


# ── 전체 파이프라인 (오프라인) ──

def test_main_offline_end_to_end(fixtures_dir, monkeypatch, tmp_path):
    import main as main_mod
    monkeypatch.setattr(main_mod, "ROOT", tmp_path)
    rc = main(["--config", str(fixtures_dir.parent.parent.parent / "config.yaml"), "--dry-run", "--no-llm", "--fixtures", str(fixtures_dir), "--now", FIXTURE_NOW.isoformat()])
    assert rc == 0
    brief = json.loads((tmp_path / "out" / "dry-run" / "latest.json").read_text())
    assert brief["date"] == "2026-10-16"
    assert any(f["id"] == "hani_society" for f in brief["meta"]["failed_feeds"])
    for sec in brief["sections"].values():
        for item in sec["items"]:
            assert item["sources"] and all(s["url"].startswith("http") for s in item["sources"])


# ── 뉴질랜드 / 오클랜드 나누기 ──

class SplitLLM(FakeLLM):
    """오클랜드 판단과 same_as 를 돌려주는 가짜 AI."""

    def __init__(self, auckland_ids, same_as):
        super().__init__()
        self.auckland_ids, self.same_as = auckland_ids, same_as

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        out = super().json_call(task=task, system=system, user=user, schema=schema, max_tokens=max_tokens)
        if task == "rank":
            for row in out["scores"]:
                row["auckland"] = row["id"] in self.auckland_ids
                row["same_as"] = self.same_as.get(row["id"], "")
        return out


def test_split_nz_no_overlap_between_tabs(cfg):
    items = [
        art("n1", "Reserve Bank cuts OCR again"),                                   # 전국
        art("n2", "Mum heartbroken as toddler's cancer treatment delayed"),         # 오클랜드(스타쉽) — 전국 피드
        art("a1", "Starship Hospital delays cancer treatments over nurse shortage", section="nz_auckland"),
        art("a2", "Government announces nationwide fuel tax change", section="nz_auckland"),  # 오클랜드 피드지만 전국 소식
        art("a3", "Piha campground to reopen this summer", section="nz_auckland"),
    ]
    llm = SplitLLM(auckland_ids={"n2", "a1", "a3"}, same_as={"n2": "a1"})
    chosen = select(items, cfg, llm, FIXTURE_NOW)
    nat = {a.id for a in chosen["nz_national"]}
    akl = {a.id for a in chosen["nz_auckland"]}
    assert nat.isdisjoint(akl)
    assert nat == {"n1", "a2"}
    assert akl == {"a1", "a3"} or akl == {"n2", "a3"}  # 스타쉽 기사 두 건은 하나로 합쳐짐
    starship = next(a for a in chosen["nz_auckland"] if a.id in {"a1", "n2"})
    assert len(starship.sources) == 1 or {s.url for s in starship.sources} >= {"https://ex.co.nz/a1", "https://ex.co.nz/n2"}
    assert all(a.section == "nz_auckland" for a in chosen["nz_auckland"])


def test_split_nz_heuristic_uses_auckland_keywords(cfg):
    items = [
        art("n1", "Auckland Transport announces new bus lanes"),
        art("n2", "Inflation eases to 2.1 percent"),
        art("a1", "Takapuna beach clean-up draws hundreds", section="nz_auckland"),
    ]
    chosen = select(items, cfg, None, FIXTURE_NOW)
    assert {a.id for a in chosen["nz_auckland"]} == {"n1", "a1"}
    assert {a.id for a in chosen["nz_national"]} == {"n2"}


def test_same_as_merges_kr_stories(cfg):
    items = [art("k1", "한일 통화스와프 연장 합의", section="kr_economy"),
             art("k2", "韓日 재무장관 100억달러 스와프 3년 연장", section="kr_economy")]
    items[1].source = "매일경제"
    llm = SplitLLM(auckland_ids=set(), same_as={"k2": "k1"})
    chosen = select(items, cfg, llm, FIXTURE_NOW)
    assert len(chosen["kr_economy"]) == 1
    assert {s.name for s in chosen["kr_economy"][0].sources} == {"RNZ", "매일경제"}


def test_immigration_radar_merges_same_issue(cfg):
    items = [
        art("n1", "Work visa refusals spike amid fraud crackdown"),
        art("i1", "NZ rejects 70 percent of Bangladeshi work visa applicants", section="nz_immigration"),
        art("i2", "New Zealand joins UK in work visa clampdown", section="nz_immigration"),
        art("i3", "Green List roles expanded for engineers", section="nz_immigration"),
    ]
    for a in items:
        a.title += " visa"
    llm = SplitLLM(auckland_ids=set(), same_as={"i1": "n1", "i2": "n1"})
    radar = select(items, cfg, llm, FIXTURE_NOW)["nz_immigration"]
    assert len(radar) == 2
    student = next(a for a in radar if a.id in {"n1", "i1", "i2"})
    assert len(student.sources) >= 1 and {a.id for a in radar} & {"i3"}


class GroupLLM(SplitLLM):
    """2차 이슈 묶기 요청에 그룹을 돌려주는 가짜 AI."""

    def __init__(self, auckland_ids, same_as, nz_groups, radar_groups):
        super().__init__(auckland_ids, same_as)
        self.nz_groups, self.radar_groups = nz_groups, radar_groups

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        if "nz_groups" in schema["properties"]:
            self.calls.append({"task": "group", "user": user, "system": system})
            return {"nz_groups": self.nz_groups, "radar_groups": self.radar_groups}
        return super().json_call(task=task, system=system, user=user, schema=schema, max_tokens=max_tokens)


def test_refine_groups_issue_and_moves_tab(cfg):
    cfg["llm"]["regroup_call"] = True  # 선택 기능: 별도 이슈 묶기 호출
    items = [
        art("n1", "Starship cancer treatment delayed for toddler"),       # 1차에서 전국으로 분류됨
        art("a1", "Starship cancer ward three months from full staffing", section="nz_auckland"),
        art("n2", "Thunderstorms and hail for the weekend"),
        art("n3", "Cold snap sends Christchurch temperatures plunging"),
        art("n4", "Slips close State Highway 3 after heavy rain"),
        art("n5", "Government delays home insurance review"),
        art("i1", "Work visa refusals spike visa", section="nz_immigration"),
        art("i2", "NZ rejects 70 percent of Bangladeshi work visa", section="nz_immigration"),
    ]
    llm = GroupLLM(
        auckland_ids={"a1"}, same_as={"n3": "n2", "n4": "n2"},  # 날씨 3건은 1차에서도 같은 이슈로 연결
        nz_groups=[{"ids": ["a1", "n1"], "tab": "auckland"}, {"ids": ["n2", "n3", "n4"], "tab": "national"},
                   {"ids": ["n5"], "tab": "national"}],
        radar_groups=[{"ids": ["i1", "i2"]}],
    )
    chosen = select(items, cfg, llm, FIXTURE_NOW)
    nat = {a.id for a in chosen["nz_national"]}
    akl = {a.id for a in chosen["nz_auckland"]}
    assert len(akl) == 1 and akl <= {"a1", "n1"} and nat.isdisjoint({"a1", "n1"})
    # 날씨 3건은 한 이슈로 묶여 뉴스 목록이 아니라 날씨 특보(날씨 카드 한 줄)로 간다
    wx = {a.id for a in chosen["nz_weather"]}
    assert not nat & {"n2", "n3", "n4"} and len(wx & {"n2", "n3", "n4"}) == 1 and "n5" in nat
    weather = next(a for a in chosen["nz_weather"] if a.id in {"n2", "n3", "n4"})
    assert len(weather.related) == 2
    assert len(chosen["nz_immigration"]) == 1
    assert sum(1 for c in llm.calls if c["task"] == "group") == 1


def test_refine_keeps_unrelated_items_separate(cfg):
    cfg["llm"]["regroup_call"] = True
    items = [
        art("a1", "Hamish McKay evicted from Mission Bay rental after dispute", section="nz_auckland"),
        art("a2", "Auckland Council approves new library budget", section="nz_auckland"),
        art("a3", "Hamish McKay tenancy dispute: tribunal orders eviction", section="nz_auckland"),
    ]
    llm = GroupLLM(auckland_ids={"a1", "a2", "a3"}, same_as={},
                   nz_groups=[{"ids": ["a1", "a2", "a3"], "tab": "auckland"}], radar_groups=[])
    akl = select(items, cfg, llm, FIXTURE_NOW)["nz_auckland"]
    ids = {a.id for a in akl}
    assert "a2" in ids and len(akl) == 2  # 무관한 시의회 기사는 따로, 매케이 기사 2건은 하나로
    mckay = next(a for a in akl if a.id != "a2")
    assert {s.url for s in mckay.sources} == {"https://ex.co.nz/a1", "https://ex.co.nz/a3"} or len(mckay.sources) == 1


# ── 제외 · 이민 레이더 (독자 프로필) ──

from rank import excluded_reason, heuristic_radar  # noqa: E402


@pytest.mark.parametrize("title,source,excluded", [
    ("Huntly mum's Givealittle page passes $50k", "NZ Herald", True),
    ("Remuera 68 sqm townhouse a mini masterpiece", "Stuff", True),
    ("Three-bedroom home for sale in Ponsonby", "Stuff", True),
    ("First-home buyers: best suburbs under $700k", "OneRoof", True),          # 출처 제외
    ("[광고] 여름 특가 항공권", "연합뉴스", True),
    ("강남 신축 아파트 분양 일정", "매일경제", True),
    ("Reserve Bank cuts OCR to 2.25%", "RNZ", False),
    ("Starship Hospital delays cancer treatments over nurse shortage", "RNZ", False),
    ("Saleswoman jailed for fraud", "RNZ", False),                              # 'sale' 부분 일치는 제외 안 함
])
def test_keyword_and_source_exclusion(cfg, title, source, excluded):
    a = art(1, title)
    a.source = source
    assert (excluded_reason(a, cfg) is not None) is excluded


def test_ai_junk_flag_drops_article(cfg):
    class JunkLLM(SplitLLM):
        def json_call(self, **kw):
            out = super().json_call(**kw)
            if kw["task"] == "rank" and "scores" in out:
                for r in out["scores"]:
                    r["junk"] = r["id"] == "n2"
            return out
    items = [art("n1", "Inflation eases to 2.1 percent"), art("n2", "Inside a stunning Mission Bay renovation")]
    chosen = select(items, cfg, JunkLLM(set(), {}), FIXTURE_NOW)
    assert [a.id for a in chosen["nz_national"]] == ["n1"]


def test_radar_prefers_profile_topics_and_has_no_overlap(cfg):
    class RadarLLM(SplitLLM):
        RADAR = {"r1": 9, "r2": 8, "r3": 2, "r4": 3, "n1": 0}

        def json_call(self, **kw):
            out = super().json_call(**kw)
            if kw["task"] == "rank" and "scores" in out:
                for r in out["scores"]:
                    r["radar"] = self.RADAR.get(r["id"], 0)
                    r["score"] = 8
            return out
    items = [
        art("r1", "Post-study work visa holders get longer to find skilled jobs"),       # 전국 피드 → 레이더로
        art("r2", "Skilled Migrant Category points threshold unchanged", section="nz_immigration"),
        art("r3", "Student visa refusals spike amid fraud crackdown"),                  # 학생비자: 관심 낮음
        art("r4", "Tourist visa fees to rise", section="nz_immigration"),
        art("n1", "Inflation eases to 2.1 percent"),
    ]
    chosen = select(items, cfg, RadarLLM(set(), {}), FIXTURE_NOW)
    radar = [a.id for a in chosen["nz_immigration"]]
    nat = {a.id for a in chosen["nz_national"]}
    assert radar == ["r1", "r2"]               # 졸업 후 취업비자·영주권만, 관련도 순
    assert "r1" not in nat and nat >= {"n1", "r3"}  # 레이더 기사는 뉴질랜드 탭에서 빠지고, 학생비자 기사는 뉴질랜드 탭에 남음


def test_heuristic_radar_scores(cfg):
    assert heuristic_radar(art(1, "Changes to post-study work visa rules"), cfg) >= 8
    assert heuristic_radar(art(2, "Green List residence pathway expanded"), cfg) >= 8
    assert heuristic_radar(art(3, "International students: student visa refusals rise"), cfg) <= 3
    assert heuristic_radar(art(4, "Inflation eases"), cfg) == 0


def test_radar_low_topics_capped_even_if_ai_scores_high(cfg):
    class HighLLM(SplitLLM):
        def json_call(self, **kw):
            out = super().json_call(**kw)
            if kw["task"] == "rank" and "scores" in out:
                for r in out["scores"]:
                    r["radar"], r["score"] = 9, 8
            return out
    items = [art("s1", "Student visa refusals spike amid fraud crackdown"),
             art("f1", "Global mobility forum discusses residence options", section="nz_immigration"),
             art("w1", "Median wage threshold for work visas to change", section="nz_immigration")]
    radar = [a.id for a in select(items, cfg, HighLLM(set(), {}), FIXTURE_NOW)["nz_immigration"]]
    assert "w1" in radar and "s1" not in radar
    assert "f1" in radar  # 'residence'(관심 키워드)가 함께 있으면 제한하지 않음


def test_kr_story_not_repeated_across_categories(cfg):
    items = [art("k1", "SK 솔리다임, 트럼프 측근 로비스트 영입", section="kr_economy"),
             art("k1", "SK 솔리다임, 트럼프 측근 로비스트 영입", section="kr_politics"),
             art("k2", "국정감사 여야 정면충돌", section="kr_politics")]
    chosen = select(items, cfg, None, FIXTURE_NOW)
    assert [a.id for a in chosen["kr_economy"]] == ["k1"]
    assert [a.id for a in chosen["kr_politics"]] == ["k2"]


def test_cap_radar_study_visa_wording(cfg):
    from rank import cap_radar
    assert cap_radar(art(1, "What is behind a recent spike in refused study visa applications?"), cfg, 9) == 3
    assert cap_radar(art(2, "Post-study work visa changes for graduates"), cfg, 9) == 9


def test_gemini_timeout_moves_to_next_model(cfg):
    urls = []

    def handler(req):
        urls.append(str(req.url))
        if "gemini-flash-lite-latest:" in str(req.url):
            raise httpx.ReadTimeout("The read operation timed out", request=req)
        return httpx.Response(200, json=_gemini_ok('{"ok": 4}'))

    llm = _gemini(cfg, handler)
    assert llm.json_call(task="summary", system="s", user="u", schema={}) == {"ok": 4}
    assert sum("gemini-flash-lite-latest:" in u for u in urls) == 1 and "gemini-3.8-flash:" in urls[-1]


# ── 뉴질랜드 사회·교육·경제·정치 ──

def test_nz_categories_split_with_ai(cfg):
    class CatLLM(SplitLLM):
        CAT = {"e1": "education", "e2": "education", "p1": "politics", "c1": "economy", "s1": "society", "x1": "weird"}

        def json_call(self, **kw):
            out = super().json_call(**kw)
            if kw["task"] == "rank" and "scores" in out:
                for r in out["scores"]:
                    r["category"] = self.CAT.get(r["id"], "")
                    r["score"] = 7
            return out
    items = [art("e1", "Primary schools get new maths curriculum"), art("e2", "Intermediate school lunches cut"),
             art("p1", "Coalition parties clash over budget bill"), art("c1", "Reserve Bank holds OCR"),
             art("s1", "Storm closes roads in Northland"), art("x1", "Something unusual happened")]
    chosen = select(items, cfg, CatLLM(set(), {}), FIXTURE_NOW)
    assert {a.id for a in chosen["nz_education"]} == {"e1", "e2"}
    assert [a.id for a in chosen["nz_politics"]] == ["p1"]
    assert [a.id for a in chosen["nz_economy"]] == ["c1"]
    assert {a.id for a in chosen["nz_society"]} == {"s1", "x1"}  # 알 수 없는 분류는 키워드 → 없으면 사회
    secs = [chosen[k] for k in ("nz_society", "nz_education", "nz_economy", "nz_politics")]
    ids = [a.id for sec in secs for a in sec]
    assert len(ids) == len(set(ids))  # 카테고리 간 중복 없음


def test_nz_categories_heuristic(cfg):
    from rank import heuristic_category
    assert heuristic_category(art(1, "Primary school teachers vote on pay offer"), cfg) == "education"
    assert heuristic_category(art(2, "Luxon and Hipkins clash in first election debate"), cfg) == "politics"
    assert heuristic_category(art(3, "Inflation eases as petrol prices fall"), cfg) == "economy"
    assert heuristic_category(art(4, "Man rescued after kayak capsizes"), cfg) == "society"


def test_brief_sections_have_nz_categories_not_pool(cfg, fixtures_dir, monkeypatch, tmp_path):
    import main as main_mod
    monkeypatch.setattr(main_mod, "ROOT", tmp_path)
    rc = main(["--config", str(fixtures_dir.parent.parent.parent / "config.yaml"), "--dry-run", "--no-llm",
               "--fixtures", str(fixtures_dir), "--now", FIXTURE_NOW.isoformat()])
    assert rc == 0
    brief = json.loads((tmp_path / "out" / "dry-run" / "latest.json").read_text())
    assert "nz_national" not in brief["sections"]
    assert {"nz_society", "nz_education", "nz_economy", "nz_politics"} <= set(brief["sections"])
    assert "nz_auckland" not in brief["sections"]
    assert {"akl_life", "akl_local", "akl_health", "akl_education", "akl_safety", "akl_property"} <= set(brief["sections"])


def test_gemini_disconnect_moves_to_next_model(cfg):
    urls = []

    def handler(req):
        urls.append(str(req.url))
        if "gemini-flash-lite-latest:" in str(req.url):   # 요약 모델 목록의 첫 번째(Flash-Lite)가 연결을 끊으면
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.", request=req)
        return httpx.Response(200, json=_gemini_ok('{"ok": 5}'))

    llm = _gemini(cfg, handler)
    assert llm.json_call(task="summary", system="s", user="u", schema={}) == {"ok": 5}
    assert "gemini-3.8-flash:" in urls[-1]   # 다음 후보로 넘어간다


def test_new_exclusions_and_radar_caps(cfg):
    from rank import cap_radar
    a = art(1, "'Fundraising to stay alive': Nurse's rare cancer")
    assert excluded_reason(a, cfg)
    assert cap_radar(art(2, "Express Entry points: 3 critical changes for applicants"), cfg, 9) <= 3


def test_preselect_keeps_reserved_feed_items():
    from rank import _preselect
    busy = [art(f"b{i}", f"Busy story {i}") for i in range(10)]
    for a in busy:
        a.extra_sources = [Source("X", f"https://x.com/{a.id}")]
    school = art("s1", "Primary school gets new playground")
    school.feed_id = "gn_nz_education"
    out = _preselect([*busy, school], 5, {"gn_nz_education"})
    assert "s1" in {a.id for a in out} and len(out) == 6


def test_preselect_prefers_relevant_over_irrelevant(cfg):
    from rank import _preselect, heuristic_score
    now = datetime(2026, 10, 16, 6, 0, tzinfo=timezone.utc)
    sport = [art(f"sp{i}", f"All Blacks rugby match report {i}") for i in range(4)]
    visa = art("v1", "New work visa rules for migrant workers announced")
    out = _preselect([*sport, visa], 2, relevance=lambda a: heuristic_score(a, cfg, "nz", now)[0])
    assert "v1" in {a.id for a in out} and len(out) == 2


def test_skip_existing_avoids_regeneration(fixtures_dir, tmp_path):
    root = fixtures_dir.parent.parent.parent
    cfg_path = tmp_path / "config.yaml"
    text = (root / "config.yaml").read_text(encoding="utf-8")
    cfg_path.write_text(text.replace('data_dir: "web/public/data"', f'data_dir: "{(tmp_path / "data").as_posix()}"'), encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026-10-16.json").write_text("{}")
    now = datetime(2026, 10, 16, 7, 0, tzinfo=ZoneInfo("Pacific/Auckland")).isoformat()
    rc = main(["--config", str(cfg_path), "--force", "--skip-existing", "--no-llm", "--fixtures", str(fixtures_dir), "--now", now])
    assert rc == 0 and (tmp_path / "data" / "2026-10-16.json").read_text() == "{}"


def test_foreign_items_dropped_from_nz(cfg):
    class ForeignLLM(SplitLLM):
        def json_call(self, **kw):
            out = super().json_call(**kw)
            if kw["task"] == "rank" and "scores" in out:
                for r in out["scores"]:
                    r["category"], r["score"] = "education", 7
                    r["nz_related"] = r["id"] != "f1"
            return out
    items = [art("n1", "Primary schools trial new reading programme"), art("f1", "Geelong school bans popular game")]
    chosen = select(items, cfg, ForeignLLM(set(), {}), FIXTURE_NOW)
    assert [a.id for a in chosen["nz_education"]] == ["n1"]


# ── 뉴질랜드 출처 제한 ──

@pytest.mark.parametrize("domain,ok", [
    ("rnz.co.nz", True), ("nzherald.co.nz", True), ("immigration.govt.nz", True), ("stats.govt.nz", True),
    ("chrislynchmedia.com", True), ("teaomaori.news", True),
    ("vietnam.vn", False), ("tuko.co.ke", False), ("legit.ng", False), ("fragomen.com", False), ("", False),
    ("notnz.com", False),
])
def test_is_nz_source(cfg, domain, ok):
    from rank import is_nz_source
    a = art(1, "x")
    a.publisher_domain = domain
    assert is_nz_source(a, cfg) is ok


def test_non_nz_sources_dropped_only_from_nz_sections(cfg):
    nz_ok = art("n1", "Work visa changes announced", section="nz_immigration")
    nz_bad = art("n2", "New Zealand work visa changes explained", section="nz_immigration")
    nz_bad.publisher_domain = "vietnam.vn"
    kr = art("k1", "금리 동결 결정", section="kr_economy")
    kr.publisher_domain = "yna.co.kr"
    chosen = select([nz_ok, nz_bad, kr], cfg, None, FIXTURE_NOW)
    assert [a.id for a in chosen["nz_immigration"]] == ["n1"]
    assert [a.id for a in chosen["kr_economy"]] == ["k1"]


def test_auckland_split_by_topic(cfg):
    items = [
        art("a1", "Middlemore Hospital emergency department wait times worsen", section="nz_auckland"),
        art("a2", "Auckland police arrest three after Henderson ram raid", section="nz_auckland"),
        art("a3", "Auckland house prices fall for third month, QV says", section="nz_auckland"),
        art("a4", "Albany primary school zone to shrink next year", section="nz_auckland"),
        art("a5", "Auckland Transport changes Northern Express timetable", section="nz_auckland"),
        art("a6", "Auckland petrol prices climb again as winter ends", section="nz_auckland"),
    ]
    chosen = select(items, cfg, None, FIXTURE_NOW)
    got = {k: [a.id for a in chosen[k]] for k in ("akl_health", "akl_safety", "akl_property", "akl_education", "akl_local", "akl_life")}
    assert got == {"akl_health": ["a1"], "akl_safety": ["a2"], "akl_property": ["a3"], "akl_education": ["a4"], "akl_local": ["a5"], "akl_life": ["a6"]}
    assert {a.id for a in chosen["nz_auckland"]} == {"a1", "a2", "a3", "a4", "a5", "a6"}


def test_sport_never_lands_in_health_or_education(cfg):
    from rank import fix_sport
    a = art("s1", "Auckland FC beat Phoenix in season opener", section="nz_auckland")
    assert fix_sport(a, "health") == "life" and fix_sport(a, "education") == "life" and fix_sport(a, "safety") == "safety"
    b = art("s2", "Starship hospital opens new ward", section="nz_auckland")
    assert fix_sport(b, "health") == "health"


def test_same_source_capped_per_section():
    import rank
    from common import Article
    mk = lambda i, src, sc: Article(id=i, section="nz_immigration", title=f"t{i}", url="u", source=src, published=None, description="")
    items = [mk("a", "NZ Herald", 9), mk("b", "NZ Herald", 9), mk("c", "NZ Herald", 9), mk("d", "RNZ", 8), mk("e", "INZ", 7)]
    for x, sc in zip(items, (9, 9, 9, 8, 7)):
        x.score = sc
    rank.MAX_PER_SOURCE = 2
    got = [a.id for a in rank._top(items, 4)]
    assert got == ["a", "b", "d", "e"]          # 같은 출처 3번째는 빠짐
    assert [a.id for a in rank._top(items[:3], 3)] == ["a", "b", "c"]   # 출처가 하나뿐이면 빈 섹션 대신 채움


def test_carry_over_fills_empty_topic_from_recent_brief(cfg, tmp_path):
    from main import carry_over

    item = {"id": "x1", "title_ko": "병원 소식", "summary_ko": ["a"], "tags": [], "importance": 6,
            "sources": [{"name": "RNZ", "url": "https://rnz.co.nz/x"}]}
    old = {"date": "2026-10-24", "sections": {"akl_health": {"label": "의료", "briefing": "", "items": [item]},
                                             "akl_safety": {"label": "치안", "briefing": "", "items": [item]}}}
    (tmp_path / "2026-10-24.json").write_text(json.dumps(old), encoding="utf-8")
    sections = {"akl_health": {"label": "의료", "briefing": "", "items": []},
                "akl_safety": {"label": "치안", "briefing": "", "items": []}}
    carry_over(sections, cfg, tmp_path, "2026-10-27")
    assert sections["akl_health"]["items"][0]["carried_from"] == "2026-10-24"   # carry_days 3
    assert sections["akl_safety"]["items"] == []                                 # carry_days 2 → 너무 오래됨


def test_other_region_title_not_auckland(cfg):
    items = [art("a1", "Rotorua Lake Road to get 60 social homes", section="nz_auckland"),
             art("a2", "Auckland and Wellington rents diverge", section="nz_auckland")]
    chosen = select(items, cfg, None, FIXTURE_NOW)
    assert [a.id for a in chosen["nz_auckland"]] == ["a2"]
    assert "a1" in {a.id for k in ("nz_society", "nz_economy", "nz_education", "nz_politics") for a in chosen[k]}


def test_production_profile_prefers_flash_and_test_prefers_lite(cfg, monkeypatch):
    monkeypatch.delenv("AI_PROFILE", raising=False)
    llm = _gemini(cfg, lambda req: httpx.Response(200, json=_gemini_ok("{}")))
    assert llm.models_for("rank")[0] == "gemini-3.8-flash-lite" and llm.models_for("summary")[0] == "gemini-flash-lite-latest"
    assert llm.min_interval == 10
    monkeypatch.setenv("AI_PROFILE", "production")
    llm = _gemini(cfg, lambda req: httpx.Response(200, json=_gemini_ok("{}")))
    assert llm.models_for("rank")[0] == "gemini-3.8-flash" and llm.models_for("summary") == ["gemini-3.8-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]
    assert llm.min_interval == 13


def test_summary_prompt_asks_for_area_on_home_invasions_and_forbids_ethnicity():
    from summarize import _system_prompt
    nz = _system_prompt("nz", {"akl_safety": "치안"}, "독자")
    assert "주택 침입" in nz and "발생 지역" in nz and "인종·국적" in nz
    assert "발생 지역" not in _system_prompt("kr", {"kr_society": "사회"})


# ── 지역별 선별 (뉴질랜드 1회 + 한국 1회) · 이슈 묶기 호출 없음 ──

def test_rank_is_one_request_per_region_nz_first(cfg):
    kr = [art(f"k{i}", f"한국 뉴스 {i}", section="kr_society") for i in range(3)]
    nz = [art("n1", "New visa rules announced"), art("n2", "Council library hours change")]
    llm = FakeLLM()
    select([*kr, *nz], cfg, llm, FIXTURE_NOW)
    ranks = [c for c in llm.calls if c["task"] == "rank"]
    assert len(ranks) == 2
    assert "n1 | " in ranks[0]["user"] and "k0 | " not in ranks[0]["user"]   # 뉴질랜드 먼저, 지역이 섞이지 않음
    assert "k0 | " in ranks[1]["user"] and "n1 | " not in ranks[1]["user"]
    assert "같은 대표 id" in ranks[0]["system"]          # 이슈 묶기 지시가 선별 호출에 들어 있다
    assert "akl_topic" not in ranks[1]["system"]        # 한국 요청에는 오클랜드 규칙이 없다(짧은 프롬프트)
    assert rank_mod.STATS["rank"]["nz"]["ai"] == 2 and rank_mod.STATS["rank"]["kr"]["ai"] == 3


def test_rank_accepts_compact_rows(cfg):
    """압축 응답 {"r":[{i,s,a,f,c,k,o,t,x,d}]} — 기사당 출력 토큰을 절반으로."""
    class Compact(FakeLLM):
        def json_call(self, *, task, system, user, schema, max_tokens=16000):
            self.calls.append({"task": task, "user": user, "system": system, "schema": schema})
            return {"r": [{"i": "n1", "s": 8, "a": [3, 2, 3, 1], "f": "ia", "c": "politics", "k": "other", "o": "neutral", "t": "none", "x": 9, "d": ""},
                          {"i": "n2", "s": 6, "a": [1, 1, 1, 1], "f": "j", "c": "society", "k": "other", "o": "neutral", "t": "life", "x": 0, "d": ""}]}
    llm = Compact()
    items = [art("n1", "New visa rules announced"), art("n2", "Open home this weekend")]
    rank_mod._configure(cfg)
    rank_mod.score_articles(items, cfg, "nz", llm, FIXTURE_NOW)
    a, b = items
    assert a.score == 8 and a.is_immigration and a.is_auckland and a.radar_score == 9 and a.axes == [3, 2, 3, 1] and a.scored_by == "ai"
    assert a.priority == rank_mod.priority_of(8, [3, 2, 3, 1], cfg) and a.priority > 80
    assert b.junk and b.score == 0 and b.priority == 0
    props = llm.calls[0]["schema"]["properties"]["r"]["items"]["properties"]
    assert set(props) >= {"i", "s", "a", "f", "c", "k", "o", "t", "x", "d"}


def test_rank_splits_in_half_on_max_tokens(cfg):
    """출력 한도 초과(MAX_TOKENS)면 반으로 나눠 다시 — 나눈 두 묶음 모두 AI 점수를 받는다."""
    class Overflow(FakeLLM):
        def json_call(self, *, task, system, user, schema, max_tokens=16000):
            n = sum(1 for line in user.splitlines() if " | " in line)
            if task == "rank" and n > 60:
                self.calls.append({"task": "overflow", "user": "", "system": ""})
                raise RuntimeError("gemini finishReason=MAX_TOKENS")
            return super().json_call(task=task, system=system, user=user, schema=schema, max_tokens=max_tokens)
    llm = Overflow()
    llm.max_requests, llm.requests = 9, 0
    items = [art(f"n{i}", f"Story number {i} about council") for i in range(100)]
    rank_mod.FAILED = False
    rank_mod.STATS.clear()
    rank_mod.score_articles(items, cfg, "nz", llm, FIXTURE_NOW)
    assert [c["task"] for c in llm.calls] == ["overflow", "rank", "rank"]
    assert all(a.scored_by == "ai" for a in items) and not rank_mod.FAILED
    assert rank_mod.STATS["rank"]["nz"]["split"] == 1


def test_rank_failure_of_one_region_keeps_the_other(cfg):
    class KrDown(FakeLLM):
        def json_call(self, *, task, system, user, schema, max_tokens=16000):
            if task == "rank" and "k1 | " in user:
                raise RuntimeError("gemini HTTP 503")
            return super().json_call(task=task, system=system, user=user, schema=schema, max_tokens=max_tokens)
    items = [art("k1", "한국 뉴스", section="kr_society"), art("n1", "New visa rules")]
    select(items, cfg, KrDown(), FIXTURE_NOW)
    st = rank_mod.STATS["rank"]
    assert st["nz"]["ai"] == 1 and not st["nz"]["failed"]
    assert st["kr"]["rules"] == 1 and "503" in st["kr"]["failed"] and rank_mod.FAILED


def test_same_issue_merges_without_regroup_call(cfg):
    """AI same_as 를 못 달았어도 제목 핵심어가 3개 이상 겹치면 같은 이슈로 한 건만 센다."""
    items = [
        art("a1", "Auckland engineers pay equity claim changes announced", section="nz_auckland"),
        art("a2", "Engineers pay equity claim changes spark union anger", section="nz_auckland"),
        art("a3", "Piha campground to reopen this summer", section="nz_auckland"),
    ]
    llm = SplitLLM(auckland_ids={"a1", "a2", "a3"}, same_as={})
    akl = select(items, cfg, llm, FIXTURE_NOW)["nz_auckland"]
    assert [c["task"] for c in llm.calls] == ["rank"]
    assert len(akl) == 2 and any(len(a.related) == 1 for a in akl)


def test_gemini_cools_down_and_retries_all_candidates_once_more(cfg):
    """모든 후보가 503 이면 잠시 쉬었다 한 번 더 — 두 번째 라운드에서 성공하면 그 결과를 쓴다."""
    cfg["llm"]["gemini"]["rounds"] = 2
    cfg["llm"]["gemini"]["cooldown_seconds"] = 77
    sleeps, state = [], {"n": 0}
    n_models = len(cfg["llm"]["gemini"]["rank_model"])

    def handler(req):
        state["n"] += 1
        if state["n"] <= 2 * n_models:   # 첫 라운드: 모델마다 2회(재시도 포함) 전부 과부하
            return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})
        return httpx.Response(200, json=_gemini_ok('{"ok": 9}'))

    llm = _gemini(cfg, handler, sleeps)
    assert llm.json_call(task="rank", system="s", user="u", schema={}) == {"ok": 9}
    assert 77.0 in sleeps and llm.requests == 1


def test_failed_calls_do_not_count_against_the_request_budget(cfg):
    cfg["llm"]["gemini"]["rounds"] = 1
    cfg["llm"]["max_requests_per_run"] = 2
    llm = _gemini(cfg, lambda req: httpx.Response(503, json={}))
    for _ in range(3):
        with pytest.raises(LLMError):
            llm.json_call(task="rank", system="s", user="u", schema={})
    assert llm.requests == 0                       # 응답을 받지 못했으니 하루 몫을 쓰지 않음
    for _ in range(3):                              # 시도 4~6번째까지는 실패해도 계속 시도(상한 = 요청 상한의 3배 = 6)
        with pytest.raises(LLMError) as e:
            llm.json_call(task="rank", system="s", user="u", schema={})
        assert not isinstance(e.value, RequestCapReached)
    with pytest.raises(RequestCapReached, match="max attempts"):
        llm.json_call(task="rank", system="s", user="u", schema={})


def test_gemini_run_deadline_stops_waiting(cfg):
    """서버가 계속 503 이어도 실행 전체 상한을 넘기면 더 기다리지 않고 바로 실패한다."""
    cfg["llm"]["gemini"]["run_deadline_seconds"] = 100
    calls, sleeps = [], []

    def handler(req):
        calls.append(1)
        return httpx.Response(503, json={})

    llm = _gemini(cfg, handler, sleeps)
    llm._t0 -= 1000  # 이미 상한을 넘긴 상태
    with pytest.raises(LLMError, match="deadline"):
        llm.json_call(task="rank", system="s", user="u", schema={})
    assert calls == [] and sleeps == []


def test_summarize_region_by_tab_group_isolates_failure(cfg):
    """탭 묶음별로 요청: 한 탭이 실패해도 다른 탭은 요약되고, 실패한 탭의 섹션만 error 로 남는다."""
    cfg = {**cfg, "llm": {**cfg["llm"], "summary_groups": [["kr_society", "kr_politics"], ["kr_economy", "kr_entertainment"]]}}
    soc, eco = art(1, "사회 기사", section="kr_society"), art(2, "경제 기사", section="kr_economy")

    class Flaky(FakeLLM):
        def json_call(self, **kw):
            if "kr_economy" in kw["user"]:
                raise LLMError("503")
            return super().json_call(**kw)

    llm = Flaky()
    out = summarize_region("kr", ["kr_society", "kr_economy", "kr_politics", "kr_entertainment"], {"kr_society": [soc], "kr_economy": [eco]}, cfg, llm)
    assert not out["kr_society"].get("error") and out["kr_society"]["items"][0]["title_ko"].startswith("번역 제목")
    assert out["kr_economy"].get("error")


def test_summarize_all_order_auckland_nz_immigration_korea(cfg):
    """요약 순서: 오클랜드 → 뉴질랜드 → 이민 → 한국 (config llm.summary_groups 순서)."""
    chosen = {"kr_society": [art(1, "한국 기사", section="kr_society")], "nz_society": [art(2, "NZ news", section="nz_society")],
              "akl_life": [art(3, "Auckland news", section="akl_life")], "nz_immigration": [art(4, "Visa", section="nz_immigration")]}
    llm = FakeLLM()
    summarize_all(chosen, cfg, llm)
    firsts = []
    for c in llm.calls:
        u = c["user"]
        firsts.append("akl" if "[섹션] akl_life" in u else "nz" if "[섹션] nz_society" in u else "imm" if "[섹션] nz_immigration" in u else "kr")
    assert firsts == ["akl", "nz", "imm", "kr"], firsts


def test_gemini_skips_model_after_repeated_failures(cfg):
    """한 실행에서 연달아 2번 과부하된 모델은 남은 요청에서 아예 시도하지 않는다."""
    cfg["llm"]["gemini"]["skip_after_failures"] = 2
    urls = []

    def handler(req):
        urls.append(str(req.url))
        if "gemini-flash-lite-latest:" in str(req.url):
            return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})
        return httpx.Response(200, json=_gemini_ok())

    llm = _gemini(cfg, handler)
    for _ in range(4):
        llm._working.clear()   # 성공 모델 기억을 지워 매번 첫 후보부터 시도하게
        llm.json_call(task="summary", system="s", user="u", schema={})
    lite = [u for u in urls if "gemini-flash-lite-latest:" in u]
    assert len(lite) == 2 and "gemini-flash-lite-latest" in llm.skipped
    assert llm.report()["skipped_models"] == ["gemini-flash-lite-latest"]


@pytest.mark.parametrize("title,source,allowed", [
    ("Where house prices rose and fell in 2026 as housing downturn deepens", "NZ Herald", False),       # 이민 피드에 섞인 집값 기사
    ("'You could barely move': Police find more than 800 cannabis plants", "NZ Herald", False),
    ("I asked Waikato Museum to respect our flag. Someone asked if I had a say as a migrant", "awaaz", False),  # migrant 만 등장
    ("Full video: The parties react to the final election results", "1News", False),
    ("Thousands of businesses approved to hire migrants without human checks", "RNZ", True),
    ("NZ's $5 million investor visa shift: what does it mean for housing", "Indianweekender", True),
    ("新西兰技术移民优先级大洗牌", "新西兰中文先驱网", True),
    ("뉴질랜드 영주권 신청 수수료 인상", "Google News", True),
    ("Two ways of showing your commitment to be suspended", "Immigration New Zealand", True),         # INZ 공식은 항상 통과
])
def test_radar_gate_keeps_only_immigration_system_stories(cfg, title, source, allowed):
    from rank import cap_radar
    a = art(1, title)
    a.source = source
    a.section = "nz_immigration"
    assert (cap_radar(a, cfg, 8) >= 5) is allowed          # AI 가 8점을 줘도 관문에서 걸러짐
    assert (heuristic_radar(a, cfg) >= 5) is allowed       # AI 가 실패한 날(키워드 대체)도 같은 기준


@pytest.mark.parametrize("title,desc,url,foreign", [
    ("A far-right party will lead a German state for the first time since the Nazi era", "", "https://www.stuff.co.nz/world-news/1/x", True),
    ("纽约地铁遇袭的中国移民恐脑死亡，华社拟示威抗议仇恨犯罪", "", "https://news.google.com/x", True),
    ("Trump expands immigration raids", "", "https://www.rnz.co.nz/news/x", True),
    ("Immigration crackdown sparks protests", "US agents detained hundreds in Chicago.", "https://ex.co.nz/a", True),
    ("NZ's $5 million investor visa shift: What does it mean?", "", "https://ex.co.nz/a", False),
    ("反向移民！澳洲人为什么退休后选择来新西兰？", "", "https://ex.co.nz/a", False),
    ("Kiwis in Australia face new residency rules", "", "https://ex.co.nz/a", False),
    ("Immigration adviser ordered to pay $15,600", "The family planned to move to New Zealand from the US.", "https://ex.co.nz/a", False),
    ("Thousands of businesses approved to hire migrants without human checks", "", "https://ex.co.nz/a", False),
])
def test_radar_foreign_story(cfg, title, desc, url, foreign):
    from rank import cap_radar, foreign_story
    a = art(1, title)
    a.description, a.url = desc, url
    assert foreign_story(a, cfg) is foreign
    if foreign:
        assert cap_radar(a, cfg, 9) == 0 and heuristic_radar(a, cfg) == 0


def test_heuristic_radar_needs_title_word(cfg):
    """AI 없이 고를 때: 설명에만 이민 낱말이 스친 기사(집값·사건)는 이민 전용 피드에서 왔어도 레이더 0."""
    a = art(1, "Where house prices rose and fell in 2026")
    a.description, a.section, a.is_immigration = "Net migration slowed and prices fell.", "nz_immigration", True
    assert heuristic_radar(a, cfg) == 0
    b = art(2, "Migration linked to rental housing development takes effect")
    b.section, b.is_immigration = "nz_immigration", True
    assert heuristic_radar(b, cfg) >= 5


def test_feed_title_require_exclude():
    """이민 자문사·법무법인 피드: 제목 거르기 (title_require 중 하나 + title_exclude 없음)."""
    from fetch import parse_feed
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    rss = ("<rss><channel>"
           + "".join(f"<item><title>{t}</title><link>https://ex.co.nz/{i}</link><pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate></item>"
                     for i, t in enumerate([
                         "Green List Changes from 8 March 2027: What They Mean",
                         "How to Immigrate to New Zealand as a Software Engineer: Visa changes",
                         "Can I Work Full-Time in New Zealand After Graduation?",
                         "Active Investor Plus Visa: Build to Rent Added",
                     ]))
           + "</channel></rss>")
    feed = {"id": "x", "name": "X", "section": "nz_immigration",
            "title_require": ["chang", "added"], "title_exclude": ["^how to "]}
    titles = [a.title for a in parse_feed(rss, feed, now, 72, 30)]
    assert titles == ["Green List Changes from 8 March 2027: What They Mean", "Active Investor Plus Visa: Build to Rent Added"]


def test_nz_source_feed_flag(cfg):
    """nz_source: true 피드로 들어온 해외 도메인 글만 인정 (같은 도메인이 일반 검색 피드로 오면 제외)."""
    from rank import is_nz_source
    a = art(1, "New Zealand: Green List Changes")
    a.publisher_domain, a.feed_id = "fragomen.com", "adv_fragomen"
    assert is_nz_source(a, cfg)
    a.feed_id = "gn_nz_work_visa"
    assert not is_nz_source(a, cfg)
