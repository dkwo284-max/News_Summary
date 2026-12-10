"""🎧 5분 브리핑 대본: 오클랜드 먼저·뉴질랜드 다음, 이민 레이더·지난 소식 제외, AI 실패해도 요약 대본."""
from common import load_config
from podcast import build_podcast, pick_items


def _item(i, imp=5, level="none", carried=False):
    it = {"id": i, "title_ko": f"기사 {i}", "summary_ko": [f"{i} 요약 첫 문장.", f"{i} 둘째 문장.", "셋째."], "importance": imp,
          "why_it_matters": "영향", "impact": {"level": level, "reason": f"{i} 이유"}}
    if carried:
        it["carried_from"] = "2026-11-20"
    return it


SECS = {
    "akl_life": {"items": [_item("a1", 8), _item("a2", 5, "high"), _item("a3", 9, carried=True)]},
    "akl_safety": {"items": [_item("a4", 6), _item("a5", 3)]},
    "nz_economy": {"items": [_item("n1", 9), _item("n2", 4, "medium")]},
    "nz_politics": {"items": [_item("n3", 7)]},
    "nz_immigration": {"items": [_item("i1", 10, "high")]},
}


def test_pick_order_and_exclusions():
    cfg = load_config()
    ids = [p["id"] for p in pick_items(SECS, cfg)]
    assert ids[:4] == ["a2", "a1", "a4", "a5"]          # 생활 영향 high 가 앞으로, 지난 소식(a3) 제외
    assert set(ids[4:]) == {"n1", "n2", "n3"} and "i1" not in ids


def test_template_when_no_llm():
    pc = build_podcast(SECS, load_config(), None, "2026-11-26")
    assert pc["source"] == "template" and pc["intro"].startswith("11월 26일 목요일")
    assert pc["segments"][0]["text"].startswith("먼저 오클랜드 소식입니다") and pc["segments"][4]["text"].startswith("이어서 뉴질랜드")


class FakeLLM:
    def __init__(self, segs):
        self.segs = segs

    def json_call(self, **kw):
        assert "a2" in kw["user"] and "i1" not in kw["user"]
        return {"intro": "11월 26일 목요일 소식입니다.", "segments": self.segs, "outro": "여기까지입니다."}


def test_ai_script_used_and_missing_filled():
    segs = [{"id": i, "title": f"제목 {i}", "text": f"{i} 앵커 대본입니다."} for i in ["a2", "a1", "a4", "n1", "n2"]]
    pc = build_podcast(SECS, load_config(), FakeLLM(segs), "2026-11-26")
    assert pc["source"] == "ai" and [s["id"] for s in pc["segments"]] == ["a2", "a1", "a4", "a5", "n1", "n2", "n3"]
    assert pc["segments"][0]["text"] == "a2 앵커 대본입니다." and pc["segments"][3]["text"].startswith("기사 a5")   # 빠진 건 요약으로


def test_ai_failure_falls_back():
    class Bad:
        def json_call(self, **kw):
            raise RuntimeError("quota")
    pc = build_podcast(SECS, load_config(), Bad(), "2026-11-26")
    assert pc["source"] == "template" and len(pc["segments"]) == 7


def _en(i, imp=9):
    """요약이 실패한 기사: title_ko·summary_ko 에 영어 원문이 그대로"""
    return {"id": i, "title_ko": f"'So we're stuck here': Tree blocks road {i}", "summary_ko": [f"Tree blocks road near school {i}."], "importance": imp,
            "original_title": f"Tree blocks road {i}"}


def test_english_only_items_stay_out_of_korean_script():
    secs = {**SECS, "akl_local": {"items": [_en("e1"), _en("e2")]}}
    ids = [p["id"] for p in pick_items(secs, load_config())]
    assert "e1" not in ids and "e2" not in ids and ids[0] == "a2"
    assert build_podcast({"akl_local": {"items": [_en("e1")]}}, load_config(), None, "2026-12-11") is None


def test_refresh_rebuilds_script_made_from_english_summaries():
    from podcast import refresh_podcast, stale
    cfg = load_config()
    bad = {"date": "2026-12-11", "title": "x", "intro": "12월 11일 금요일, 소식입니다.", "outro": "끝.", "source": "template",
           "segments": [{"id": "a1", "region": "akl", "title": "Tree", "text": "먼저 오클랜드 소식입니다. 'So we're stuck here': Tree blocks road near school."}]}
    brief = {"date": "2026-12-11", "sections": SECS, "podcast": bad}
    assert stale(brief)
    assert refresh_podcast(brief, cfg, None) is True                       # AI 몫 없음 → 지금(한국어) 요약으로 다시
    pc = brief["podcast"]
    assert pc["source"] == "template" and all(s["text"][:2] in ("먼저", "이어", "기사") or "기사" in s["text"] for s in pc["segments"])

    class LLM(FakeLLM):
        max_requests, requests = 3, 0
    segs = [{"id": i, "title": f"제목 {i}", "text": f"{i} 앵커 대본입니다."} for i in ["a2", "a1", "a4", "a5", "n1", "n2", "n3"]]
    assert refresh_podcast(brief, cfg, LLM(segs)) is True and brief["podcast"]["source"] == "ai"   # 몫이 남으면 AI 대본
    assert not stale(brief) and refresh_podcast(brief, cfg, LLM(segs)) is False                    # 이미 맞으면 그대로
