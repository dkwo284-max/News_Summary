"""가벼운 14일 파일: 화면이 읽는 모양은 브리핑과 같고, 큰 글(요약·분석)과 필요 없는 링크는 빠진다."""
import json
from datetime import date

from recent import build_recent, light_brief, light_item, top_ids, write_recent


def _item(i, **kw):
    return {"id": f"a{i}", "title_ko": f"제목 {i}", "title_en": f"Title {i}", "original_title": f"Orig {i}", "importance": 5, "tags": ["주택"], "summary_ko": ["긴 요약"] * 3,
            "impact": {"level": "high", "reason": "이유", "actions": ["할 일"]}, "sources": [{"name": "https://awaaz.co.nz/", "url": "https://x/1"}, {"name": "RNZ", "url": "https://x/2"}], **kw}


def _brief(d, items, imm=(), fx=700.0):
    return {"date": d, "generated_at": d, "sections": {"nz_society": {"label": "사회", "briefing": "b", "items": items}, "nz_immigration": {"label": "이민 레이더", "briefing": "", "items": list(imm)}},
            "extras": {"nzd_krw": fx, "living_costs": {"fuel": {"petrol91": {"nzd_per_l": 2.95}}, "rent": {"median": 650}}, "auckland_weather": {"days": [1] * 7}}}


def test_light_item_drops_text_and_keeps_what_screens_use():
    quiet = {"impact": {"level": "low", "reason": "이유", "actions": []}}
    old = light_item(_item(1, **quiet), "nz_society", 6)
    assert old == {"id": "a1", "title_ko": "제목 1", "importance": 5, "impact": {"level": "low"}, "sources": [{"name": "awaaz.co.nz", "url": ""}]}
    near = light_item(_item(1, carried_from="2026-12-20"), "nz_society", 2)     # 어제~3일 전: 새 소식 판단용 원문 제목·영어 제목
    assert near["original_title"] == "Orig 1" and near["title_en"] == "Title 1" and near["carried_from"] == "2026-12-20"
    assert "original_title" not in light_item(_item(1), "nz_society", 0)          # 오늘은 브리핑 전체를 따로 받는다


def test_links_of_the_top_items_stay_for_a_week():
    """'지난 방문 이후' 목록: 지난 한 주는 날마다 중요한 기사 8건을 바로 열 수 있어야 한다"""
    low = {"impact": {"level": "low"}}
    b = _brief("2026-12-20", [_item(i, importance=i, **low) for i in range(12)] + [_item(20, importance=9, carried_from="2026-12-19")])
    linked = {i["id"] for i in light_brief(b, 6)["sections"]["nz_society"]["items"] if i["sources"][0]["url"]}
    assert linked == {f"a{i}" for i in range(4, 12)}                                # 점수 높은 8건, 이어 온 기사는 뺌
    assert all("title_en" in i for i in light_brief(b, 6)["sections"]["nz_society"]["items"] if i["id"] in linked)
    for age in (0, 8):                                                              # 오늘은 브리핑 전체에 있고, 한 주가 지나면 뺀다
        assert not any(i["sources"][0]["url"] for i in light_brief(b, age)["sections"]["nz_society"]["items"])
    assert top_ids(_brief("d", [_item(1, importance=7, impact={"level": "high"}), _item(2, importance=8, impact=None)]), 1) == {"a1"}   # 영향 높음은 +18


def test_light_item_keeps_links_and_figures_for_immigration():
    imm = light_item(_item(2, figure={"v": "3주", "l": "처리"}, published_at="2026-12-01T00:00"), "nz_immigration", 12)
    assert imm["sources"][0]["url"] == "https://x/1" and imm["tags"] == ["주택"] and imm["figure"]["v"] == "3주" and imm["original_title"] == "Orig 2"
    assert "summary_ko" not in imm and "actions" not in imm["impact"]


def test_build_recent_window_and_missing_days(tmp_path):
    for d in ("2026-12-24", "2026-12-23", "2026-12-20", "2026-12-10"):           # 21·22일은 없음, 10일은 14일 밖
        (tmp_path / f"{d}.json").write_text(json.dumps(_brief(d, [_item(1)], [_item(9)])))
    (tmp_path / "2026-12-22.json").write_text("{broken")
    r = build_recent(tmp_path, date(2026, 12, 24))
    assert [b["date"] for b in r["briefs"]] == ["2026-12-24", "2026-12-23", "2026-12-20"]
    ex = r["briefs"][0]["extras"]
    assert ex == {"nzd_krw": 700.0, "living_costs": {"fuel": {"petrol91": {"nzd_per_l": 2.95}}}}
    assert r["series"]["nzd_krw"] == [["2026-12-10", 700.0], ["2026-12-20", 700.0], ["2026-12-23", 700.0], ["2026-12-24", 700.0]]   # 한 달 추이는 31일
    assert r["series"]["petrol91"][-1] == ["2026-12-24", 2.95]
    write_recent(tmp_path, date(2026, 12, 24))
    assert json.loads((tmp_path / "recent.json").read_text())["updated"] == "2026-12-24"
    assert build_recent(tmp_path, date(2025, 1, 1)) is None
