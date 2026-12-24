"""영어 날씨 제목 → 한국어 한 줄 (규칙만): 제목에 있는 것만 옮기고, 특보 단계·지역·날짜를 헷갈리지 않는다."""
import re

import pytest

from weather_ko import gist_ko, localize_alert, places

CASES = [
    ("Heavy rain, strong winds for parts of central New Zealand: Monday's weather forecast", "뉴질랜드 중부: 폭우·강풍 예보 (월요일)"),
    ("Live: Heavy rain watches and thunderstorm risk as parts of North Island climb past 30C", "북섬: 폭우 주의보·뇌우 위험 30도"),
    ("Temporary fire ban issued for Upper Waitaki, Lakes and Central Otago", "와이타키·센트럴오타고: 야외 불 사용 금지"),
    ("Thunderstorm warning for North Auckland as front moves over NZ", "북오클랜드: 뇌우 경보"),
    ("Heavy rain collapses roof awning in Whangārei", "황가레이: 폭우 소식"),
    ("Napier tops 27C as Christmas week begins: Monday's weather forecast", "네이피어: 27도 예보 (월요일)"),
    ("Christchurch could match December record with 36C Christmas Eve scorcher", "크라이스트처치: 더위 36도 예보 (크리스마스이브)"),
    ("Heat alert possible as one city forecast to hit 35C on Christmas Eve", "폭염 특보 35도 가능 (크리스마스이브)"),
    ("Wind and snow to hit South Island after rain swept upper North", "남섬: 바람·눈 예보"),
]


@pytest.mark.parametrize("en,ko", CASES)
def test_gist(en, ko):
    assert gist_ko(en) == ko


def test_watch_prefix_is_not_a_weather_watch():
    ko = gist_ko("WATCH: Gales, thunderstorms and a 30C scorcher as wild weather sweeps in")
    assert ko == "강풍·뇌우·더위 30도" and "주의보" not in ko


def test_place_names_longest_first():
    assert places("Lower North Island and North Auckland on alert") == ["북섬 남부", "북오클랜드"]


def test_no_clue_or_korean_returns_none():
    assert gist_ko("Council votes on new rates") is None
    assert gist_ko("오클랜드 호우 주의보") is None and gist_ko("") is None


def test_localize_keeps_original_and_flags_auckland():
    a = localize_alert({"id": "x", "title_ko": "Heavy rain watch for Auckland", "original_title": "Heavy rain watch for Auckland", "auckland": False, "sources": []})
    assert a["title_ko"] == "오클랜드: 폭우 주의보" and a["rule"] is True and a["auckland"] is True
    assert a["original_title"] == a["title_en"] == "Heavy rain watch for Auckland"
    ko = {"id": "y", "title_ko": "남섬 강풍 경보", "original_title": "Orange wind warnings"}
    assert localize_alert(ko) is ko
    odd = {"id": "z", "title_ko": "Mystery headline"}
    assert localize_alert(odd) is odd                       # 옮길 단서가 없으면 원문 그대로


def test_every_past_english_alert_gets_korean():
    """실제로 영어로 나갔던 제목들 (2026-12) 이 모두 한국어로 바뀌는지."""
    for t in ("Homes lost in Hawke’s Bay fire with more intense heat and thunderstorms on the way", "Muggy nights and temperatures reaching 30C set to sweep North Island",
              "'Monster' El Niño fuels wildfire risk in Mackenzie", "‘Meteorological drought': First coastal area crosses the line as dry spell bites"):
        assert re.search(r"[가-힣]", gist_ko(t) or ""), t
