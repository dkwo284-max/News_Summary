"""규정 시행일 모으기: 날짜가 적힌 규정 문장만, 지난 날짜는 빼고, 같은 규정은 하나로 묶고, 공식 자료를 구분한다."""
import json
from datetime import date

from rule_dates import build_rule_dates, find_dates, topic_of

T = date(2026, 12, 24)


def _write(d, name, body):
    (d / name).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def _brief(d, items):
    return {"date": d, "sections": {"nz_immigration": {"items": items}}}


def _art(title, lines=(), source="EIG Law", url="https://eig/1", en=()):
    return {"id": url, "title_ko": title, "summary_ko": list(lines), "summary_en": list(en), "sources": [{"name": source, "url": url}], "original_title": ""}


def test_find_dates_korean_english_and_missing_year():
    assert find_dates("2027년 5월 30부터 중단한다", T) == [("2027-05-30", "day")]
    assert find_dates("From 30 May 2027, the options will be suspended", T) == [("2027-05-30", "day")]
    assert find_dates("starting January 18, 2027.", T) == [("2027-01-18", "day")]
    assert find_dates("2027년 1월부터 인상", T) == [("2027-01", "month")] and find_dates("fees increase in January 2027", T) == [("2027-01", "month")]
    assert find_dates("1월 5일부터 시행", T) == [("2027-01-05", "day")]              # 연도가 없으면 다가오는 해
    assert find_dates("11월 30일부터 시행", date(2026, 11, 29)) == [("2026-11-30", "day")]
    assert find_dates("2월 30일부터", T) == [] and find_dates("숫자 없음", T) == []


def test_topic_prefers_specific_visa():
    assert topic_of("영구영주권 신청 요건")[0] == "prv" and topic_of("비자신청센터(VAC) 수수료")[0] == "vac" and topic_of("그린리스트 변경")[0] == "greenlist"
    assert topic_of("날씨 이야기") is None


def test_build_merges_same_rule_and_marks_official(tmp_path):
    _write(tmp_path, "inz-pages.json", {"lines": {"prv_commit": ["This option will be suspended from 30 May 2027.", "Published in 2024.",
                                                                "From 30 May 2027, the investment and business ways of showing your commitment to New Zealand will be suspended."]}})
    _write(tmp_path, "policy-news.json", {"items": [
        {"date": "2026-11-06", "title": "2027년 3월 8일 시행될 그린리스트 변경 예고", "url": "https://inz/g", "source": "Immigration New Zealand"},
        {"date": "2026-11-19", "title": "2027년 1월 부모 초청 이민 추첨 결과 변경", "url": "https://inz/p", "source": "Immigration New Zealand"}]})
    _write(tmp_path, "2026-12-20.json", _brief("2026-12-20", [
        _art("2027년 1월부터 적용되는 비자 신청센터 수수료 인상", ["2027년 1월 1일부터 한국을 포함한 여러 국가의 비자 신청센터(VAC) 서비스 수수료가 변경됩니다."],
             en=["VAC service fees change from 1 January 2027 for several countries including Korea."]),
        _art("영주권 취득 요건 중 일부 경로 일시 중단", ["2027년 5월 30일부터 시행되며 전략 수정이 불가피합니다."], "https://awaaz.co.nz/", "https://aw/1")]))
    _write(tmp_path, "2026-12-10.json", _brief("2026-12-10", [_art("이민성은 2026년 12월 7일부터 투자 옵션을 추가했습니다", url="https://eig/old")]))
    out = build_rule_dates(tmp_path, T)["items"]
    assert [(x["date"], x["topic"]) for x in out] == [("2027-01-01", "vac"), ("2027-03-08", "greenlist"), ("2027-05-30", "prv")]
    vac, green, prv = out
    assert vac["title"] == "비자센터(VAC) 수수료 인상 · 한국 포함" and vac["official"] is False and vac["note_en"].startswith("VAC service fees")
    assert green["title"] == "그린리스트 직종 변경" and green["official"] is True and green["level"] == 1
    assert prv["title"] == "영구영주권 투자·사업 방식 중단" and prv["official"] is True and prv["level"] == 2
    assert prv["sources"][0]["url"].startswith("https://www.immigration.govt.nz/") and prv["sources"][-1]["name"] == "awaaz.co.nz"
    assert prv["note_en"].startswith("From 30 May 2027") or "30 May 2027" in prv["note_en"]


def test_month_only_stays_when_no_exact_day_and_empty_is_fine(tmp_path):
    _write(tmp_path, "2026-12-20.json", _brief("2026-12-20", [_art("2027년 4월부터 학생비자 수수료 인상")]))
    out = build_rule_dates(tmp_path, T)["items"]
    assert [(x["date"], x["prec"], x["title"]) for x in out] == [("2027-04", "month", "학생비자 수수료 인상")]
    assert build_rule_dates(tmp_path / "none", T)["items"] == []


def test_polish_fixes_literal_translation():
    from rule_dates import _polish

    assert _polish("헌신 증명 두 가지 방식을 2027년 5월 30부터 중단") == "정착 의지(commitment) 증명 두 가지 방식을 2027년 5월 30일부터 중단"
    assert _polish("2027년 5월 30일부터 시행") == "2027년 5월 30일부터 시행"
