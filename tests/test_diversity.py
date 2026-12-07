"""뉴스 다양성: 쏠림 제한(kind_caps)·칸 나누기(slots)·AI 분류로 한국/세계 섹션 정하기"""
from datetime import datetime, timezone

import rank
from common import Article
from rank import _pick, allocate, heuristic_kind, select

T = datetime(2026, 10, 15, 20, tzinfo=timezone.utc)


def art(i, title, section="kr_society", score=6, kind="other", source=None, category=""):
    a = Article(id=str(i), section=section, title=title, url=f"https://ex.kr/{i}", source=source or f"S{i}", published=T)
    a.score, a.kind, a.category = score, kind, category
    return a


def test_kind_cap_limits_incidents_per_section(monkeypatch):
    monkeypatch.setattr(rank, "KIND_CAPS", {"incident": 2, "weather": 1})
    monkeypatch.setattr(rank, "KIND_EXEMPT", {"akl_safety"})
    items = [art(i, f"사고 {i}", score=9 - i, kind="incident") for i in range(4)] + \
            [art(10, "폭염 특보", score=8, kind="weather"), art(11, "호우 예보", score=7, kind="weather"),
             art(12, "금리 동결", score=5), art(13, "예산안 통과", score=4)]
    out = _pick(items, 5, "nz_society")
    kinds = [a.kind for a in out]
    assert kinds.count("incident") == 2 and kinds.count("weather") == 1 and len(out) == 5
    # 치안 섹션은 제한 없음
    assert [a.kind for a in _pick(items, 8, "akl_safety")].count("incident") == 4


def test_allocate_moves_slots_to_important_sections():
    edu = [art(i, f"edu {i}", score=4) for i in range(6)]          # 중요도 낮은 교육 소식 6건
    eco = [art(10 + i, f"eco {i}", score=8) for i in range(7)]     # 중요도 높은 경제 소식 7건
    pol = [art(20 + i, f"pol {i}", score=6) for i in range(2)]
    alloc = allocate({"edu": edu, "eco": eco, "pol": pol}, total=12, min_n=2,
                     max_n={"edu": 8, "eco": 7, "pol": 6}, filler=5)
    assert alloc == {"edu": 2, "eco": 7, "pol": 2}   # 교육은 보장분 2건만, 남은 칸은 경제로 (점수 5 미만은 채우지 않음)


def test_allocate_respects_total_and_quiet_days():
    a = [art(i, f"a {i}", score=9) for i in range(10)]
    b = [art(20 + i, f"b {i}", score=9) for i in range(10)]
    alloc = allocate({"a": a, "b": b}, total=9, min_n=2, max_n={"a": 6, "b": 6}, filler=5)
    assert sum(alloc.values()) == 9 and max(alloc.values()) <= 6
    quiet = allocate({"a": a[:1], "b": []}, total=9, min_n=2, max_n={"a": 6, "b": 6}, filler=5)
    assert quiet == {"a": 1, "b": 0}


def test_heuristic_kind():
    assert heuristic_kind(art(1, "Two injured in Coromandel plane crash")) == "incident"
    assert heuristic_kind(art(2, "MetService issues heavy rain warning")) == "weather"
    assert heuristic_kind(art(3, "전북 호우 피해 15건")) == "weather"
    assert heuristic_kind(art(4, "OCR held at 2.75%")) == "other"


class CatLLM:
    """제목 앞 단어로 한국 기사 분류를 돌려주는 가짜 AI."""
    provider = "fake"

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        rows = []
        for line in user.splitlines():
            if " | " not in line:
                continue
            i, rest = line.split(" | ", 1)
            i = i.split("] ")[-1]
            cat = "politics" if "탄핵" in rest else "world" if "백악관" in rest else "tech" if "AI" in rest else ""
            rows.append({"id": i, "score": 7, "immigration": False, "auckland": False, "same_as": "", "junk": False,
                         "radar": 0, "category": cat, "nz_related": True, "akl_topic": "", "kind": "other"})
        return {"scores": rows}


def test_kr_articles_go_to_section_by_ai_category(cfg):
    arts = [
        art(1, "여당 대법원장 탄핵 추진", section="kr_economy", source="연합뉴스"),
        art(2, "백악관 관세 발표", section="kr_society", source="조선일보"),
        art(3, "AI 반도체 수출 급증", section="kr_economy", source="매일경제"),
        art(4, "기준금리 동결", section="kr_economy", source="한겨레"),
    ]
    for a in arts:
        a.score = 0
    chosen = select(arts, cfg, CatLLM(), T)
    where = {a.id: k for k, items in chosen.items() for a in items}
    assert where["1"] == "kr_politics" and where["2"] == "kr_world" and where["3"] == "kr_tech" and where["4"] == "kr_economy"


class RadarLLM:
    provider, max_requests, requests = "fake", 9, 1

    def __init__(self):
        self.calls = 0

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        self.calls += 1
        return {"groups": [{"ids": ["1", "2"]}, {"ids": ["3"]}]}


def test_radar_recheck_merges_same_issue(cfg):
    a1 = art(1, "Immigration NZ accredits thousands of employers without checks", section="nz_immigration", score=8)
    a2 = art(2, "40% of employer accreditations auto-approved, AI concerns", section="nz_immigration", score=7)
    a3 = art(3, "Man deported for abusing refugee claim", section="nz_immigration", score=6)
    for a in (a1, a2, a3):
        a.radar_score = 8
    llm = RadarLLM()
    out = rank.recheck_radar([a1, a2, a3], cfg, llm, 5)
    assert llm.calls == 1 and [a.id for a in out] == ["1", "3"] and a2.title in out[0].related
    llm.requests = 5   # 남은 몫이 적으면 부르지 않음
    assert rank.recheck_radar([a1, a3], cfg, llm, 5) == [a1, a3] and llm.calls == 1
