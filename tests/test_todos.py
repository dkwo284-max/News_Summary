"""할 일 모아보기: 날짜·신청이 걸린 것만, 막연한 문장은 빼고, 같은 이야기는 하나로."""
import json
from datetime import date

from todos import build_todos, due_of, pick, topic_of

T = date(2026, 12, 24)


def _brief(d, rows, key="nz_society"):
    items = [{"id": f"{d}-{n}", "title_ko": f"기사 {n}", "sources": [{"name": "https://awaaz.co.nz/", "url": f"https://x/{d}/{n}"}],
              "impact": {"level": lv, "reason": "", "actions": acts, "actions_en": [f"EN {a}" for a in acts]}} for n, (lv, acts) in enumerate(rows)]
    return {"date": d, "sections": {key: {"items": items}}}


def test_due_and_topic():
    assert due_of("내년 2월 공청회 안내를 확인하세요", T) == "2027-02" and due_of("1월 18일까지 신청하세요", T) == "2027-01-18"
    assert due_of("위탁 수하물 규정을 사전에 확인하세요", T) is None
    assert topic_of("렌트 계약 갱신 시 조항 점검") == "home" and topic_of("야외 활동") == "life" and topic_of("비자 신청 예산") == "visa"


def test_pick_rules():
    assert pick("비자 신청 예산에 인상분 반영하기", "high", T) == (True, None)
    assert pick("비자 신청 예산에 인상분 반영하기", "low", T) == (False, None)        # 영향 낮음은 날짜가 있을 때만
    assert pick("1월 18일까지 신청하세요", "low", T) == (True, "2027-01-18")
    for vague in ("영주권 신청 카테고리별 동향 주시하기", "경찰 신고 번호(111 또는 105) 숙지", "물가 추이를 꾸준히 비교하세요", "안전에 유의하세요"):
        assert pick(vague, "high", T)[0] is False
    assert pick("위탁 수하물 규정과 무게를 사전에 확인하세요", "medium", T)[0] is False


def test_build_orders_dedupes_and_expires(tmp_path):
    files = {
        "2026-12-24": _brief("2026-12-24", [("medium", ["렌트 계약 갱신 시 조항을 점검하세요"]), ("high", ["비자 신청 예산에 인상된 수수료 반영하기"])]),
        "2026-12-21": _brief("2026-12-21", [("high", ["비자 신청 예산에 인상된 VAC 수수료를 반영하세요"])], "nz_immigration"),
        "2026-12-15": _brief("2026-12-15", [("high", ["영주권 신청 서류 제출 전 검토"]), ("medium", ["2027년 1월 18일까지 온라인으로 신청", "12월 20일까지 등록하세요"])]),
    }
    for d, b in files.items():
        (tmp_path / f"{d}.json").write_text(json.dumps(b))
    out = build_todos(tmp_path, T)["items"]
    assert [x.get("due") for x in out] == ["2027-01-18", None, None]                  # 지난 날짜(12/20)와 7일 지난 날짜 없는 일은 빠짐
    assert out[1]["text"] == "비자 신청 예산에 인상된 수수료 반영하기" and out[1]["topic"] == "visa"   # 같은 이야기는 최근 것 하나
    assert out[2]["topic"] == "home" and out[2]["source"] == "awaaz.co.nz" and out[2]["text_en"].startswith("EN ")
    assert len({x["id"] for x in out}) == 3 and build_todos(tmp_path / "none", T)["items"] == []
