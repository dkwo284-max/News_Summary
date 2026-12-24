"""영어 날씨 제목 → 한국어 한 줄 (규칙만, AI 요청 0회).

요약 AI 가 실패한 날에도 날씨 특보가 영어로 남지 않게 한다. 제목에 실제로 있는 단서만 옮긴다:
어디(지명) · 무엇(비·바람·더위 …) · 단계(경보·주의보·위험) · 기온 · 언제(요일·크리스마스).
없는 내용을 지어내지 않고, 옮길 단서가 하나도 없으면 None 을 돌려준다(원문 그대로 둔다).

    gist_ko("Heavy rain warning for Northland")  → "노스랜드: 폭우 경보"
"""
from __future__ import annotations

import re

# 긴 이름을 앞에 (North Auckland 가 Auckland 보다 먼저, lower North Island 가 North Island 보다 먼저)
PLACES = [
    ("north auckland", "북오클랜드"), ("south auckland", "남오클랜드"), ("auckland", "오클랜드"), ("northland", "노스랜드"), ("whangarei", "황가레이"),
    ("coromandel", "코로만델"), ("waikato", "와이카토"), ("hamilton", "해밀턴"), ("bay of plenty", "베이오브플렌티"), ("tauranga", "타우랑가"),
    ("rotorua", "로토루아"), ("taupo", "타우포"), ("gisborne", "기즈번"), ("tairawhiti", "타이라휘티"), ("hawke's bay", "혹스베이"), ("napier", "네이피어"),
    ("hastings", "헤이스팅스"), ("taranaki", "타라나키"), ("new plymouth", "뉴플리머스"), ("whanganui", "왕가누이"), ("manawatu", "마나와투"),
    ("palmerston north", "파머스턴노스"), ("wairarapa", "와이라라파"), ("wellington", "웰링턴"), ("kapiti", "카피티"), ("marlborough", "말버러"),
    ("nelson", "넬슨"), ("tasman", "태즈먼"), ("buller", "불러"), ("west coast", "웨스트코스트"), ("canterbury", "캔터베리"), ("christchurch", "크라이스트처치"),
    ("mackenzie", "매켄지"), ("waitaki", "와이타키"), ("central otago", "센트럴오타고"), ("otago", "오타고"), ("dunedin", "더니든"), ("queenstown", "퀸스타운"),
    ("southland", "사우스랜드"), ("invercargill", "인버카길"), ("fiordland", "피오르드랜드"), ("chatham", "채텀 제도"),
    ("lower north island", "북섬 남부"), ("upper north island", "북섬 북부"), ("central north island", "북섬 중부"), ("north island", "북섬"),
    ("upper south island", "남섬 북부"), ("lower south island", "남섬 남부"), ("south island", "남섬"), ("deep south", "남섬 남부"),
    ("central new zealand", "뉴질랜드 중부"), ("northern regions", "북부 지역"),
]
HAZARDS = [
    (r"fire bans?|restricted fire season|prohibited fire season", "야외 불 사용 금지"), (r"wild\s?fires?|scrub fires?|bush\s?fires?", "산불"), (r"fires?", "화재"),
    (r"thunder\s?storms?|thunder|lightning", "뇌우"),
    (r"heavy rain(?:fall)?|torrential(?: rain)?|downpours?|deluge|heavy showers?", "폭우"), (r"flash flood(?:ing|s)?|flood(?:ing|s|ed)?", "홍수"),
    (r"severe gales?|gales?|gale[- ]force(?: winds?)?|strong winds?|damaging winds?|high winds?|wild winds?", "강풍"),
    (r"tropical cyclone|ex-cyclone|cyclones?", "사이클론"), (r"tornado(?:es)?", "토네이도"), (r"hail(?:stones?)?", "우박"), (r"heavy snow|snow(?:fall)?", "눈"),
    (r"slips?|landslides?|landslips?", "산사태"), (r"heavy swells?|large swells?|king tides?|coastal inundation", "높은 파도"),
    (r"heat\s?waves?|heat alert|extreme heat|intense heat", "폭염"), (r"heat|scorch(?:er|ers|ing)|sizzl(?:es?|ing)|swelter(?:s|ing)?|muggy|hottest|hot", "더위"),
    (r"drought|dry spell", "가뭄"), (r"el ni[nñ]o", "엘니뇨"), (r"la ni[nñ]a", "라니냐"), (r"polar blast|cold snap|cold front|big chill|freez(?:e|ing)|frosts?", "추위"),
    (r"storms?|wild weather|severe weather", "악천후"), (r"fog", "안개"), (r"rain(?:y)?|showers?|wet", "비"), (r"winds?|windy", "바람"), (r"sunshine|sunny|fine weather", "맑음"),
]
LEVELS = [(r"red (?:heavy |wind |rain )*warnings?", "적색 경보"), (r"orange (?:heavy |wind |rain )*warnings?", "주황 경보"), (r"warnings?|warned", "경보"),
          (r"watch(?:es)?", "주의보"), (r"alerts?", "특보"), (r"risks?|threat|danger", "위험")]
DAYS = {"monday": "월요일", "tuesday": "화요일", "wednesday": "수요일", "thursday": "목요일", "friday": "금요일", "saturday": "토요일", "sunday": "일요일"}
WHEN = [("christmas eve", "크리스마스이브"), ("christmas day", "크리스마스"), ("boxing day", "박싱데이"), ("new year's eve", "새해 전날"), ("new year's day", "새해 첫날"),
        ("long weekend", "연휴"), ("weekend", "주말"), ("overnight", "밤사이"), ("tonight", "오늘 밤"), ("tomorrow", "내일"), ("this week", "이번 주")]
FORECAST = re.compile(r"\bforecasts?\b|\boutlook\b|\blooking like\b|\bpredict|\bexpect|\bset to\b|\bcould\b|\bmay\b|\bpossible\b|\bon the way\b|\bto (?:hit|sweep|batter|bring|reach|return)\b", re.I)
WARNISH = re.compile(r"경보|주의보|특보")
COVERS = {"폭우": "비", "강풍": "바람", "폭염": "더위", "산불": "화재"}   # 센 말이 있으면 약한 말은 빼기
MACRON = str.maketrans("āēīōūĀĒĪŌŪ’‘", "aeiouAEIOU''")


def _norm(title: str) -> str:
    t = (title or "").translate(MACRON)
    # 'WATCH:' 는 영상 보라는 뜻이지 주의보가 아니고, 'Live:' 는 생중계 표시
    return re.sub(r"^\s*(?:watch|live|video|weather|breaking)\s*(?:live)?\s*[:|-]\s*", "", t, flags=re.I)


def places(title: str) -> list[str]:
    """제목에 나오는 지명 (나온 순서, 한국어). 큰 지명에 포함된 짧은 이름은 한 번만."""
    t, found = _norm(title).lower(), []
    for en, ko in sorted(PLACES, key=lambda p: -len(p[0])):
        m = re.search(rf"\b{re.escape(en)}\b", t)
        if m:
            found.append((m.start(), ko))
            t = t[: m.start()] + " " * (m.end() - m.start()) + t[m.end():]
    return [ko for _, ko in sorted(found)]


def _hazards(t: str) -> list[str]:
    hits: list[tuple[int, int, str]] = []
    head = re.split(r"\bafter\b", t, maxsplit=1, flags=re.I)[0]   # 'after rain swept …' 는 지나간 날씨
    if any(re.search(rf"\b(?:{pat})\b", head, re.I) for pat, _ in HAZARDS):
        t = head
    low = t.lower()
    for pat, ko in HAZARDS:
        for m in re.finditer(rf"\b(?:{pat})\b", low):
            if ko == "폭염" and "alert" in m.group(0):
                hits.append((m.start(), m.end(), "폭염 특보"))
            else:
                hits.append((m.start(), m.end(), ko))
            low = low[: m.start()] + " " * (m.end() - m.start()) + low[m.end():]   # 'heavy rain' 을 다시 '비'로 세지 않게
            break
    out: list[str] = []
    for i, (_, end, ko) in enumerate(sorted(hits)):
        nxt = sorted(hits)[i + 1][0] if i + 1 < len(hits) else len(t)
        tail = " ".join(t[end:nxt].lower().split()[:3])   # 바로 뒤 세 낱말 안의 경보·주의보만 이 현상의 단계로 본다
        lv = next((ko_l for pat, ko_l in LEVELS if re.search(rf"\b(?:{pat})\b", tail)), "")
        word = ko if not lv or WARNISH.search(ko) or "금지" in ko else f"{ko} {lv}"
        if word not in out:
            out.append(word)
    weak = {w for strong, w in COVERS.items() if any(x.startswith(strong) for x in out)}
    return [x for x in out if x not in weak]


def gist_ko(title: str) -> str | None:
    """영어 날씨 제목의 핵심만 한국어로. 단서가 없으면 None."""
    t = _norm(title)
    if not t or re.search(r"[가-힣]", t):
        return None
    where, what = places(t), _hazards(t)
    temps = [int(x) for x in re.findall(r"(?<![\d.])(\d{2})\s?(?:°\s?C?|C\b|degrees\b)", t)]
    low = t.lower()
    when = next((ko for en, ko in WHEN if en in low), "") or next((ko for en, ko in DAYS.items() if re.search(rf"\b{en}\b", low)), "")
    if not what and not temps and not (when or where):
        return None
    forecast = bool(FORECAST.search(t)) and not any(WARNISH.search(w) for w in what)
    body = "·".join(what[:3])
    if temps:
        body = f"{body} {max(temps)}도".strip()
    if not body:
        body = "날씨"
    if any(WARNISH.search(w) for w in what) and re.search(r"\bpossible\b|\bcould\b|\bmay\b|\blikely\b", t, re.I):
        body += " 가능"
    if forecast:
        body += " 예보"
    elif body == "날씨":
        return None
    elif not temps and not re.search(r"경보|주의보|특보|위험|금지", body):
        body += " 소식"
    return (f"{'·'.join(where[:3])}: " if where else "") + body + (f" ({when})" if when else "")


def localize_alert(a: dict) -> dict:
    """날씨 특보 한 건: 제목이 영어면 규칙으로 만든 한국어 한 줄로 바꾸고(rule: true), 원문 제목은 그대로 남긴다."""
    title = a.get("title_ko") or a.get("original_title") or ""
    if re.search(r"[가-힣]", title):
        return a
    ko = gist_ko(a.get("original_title") or title)
    if not ko:
        return a
    return {**a, "title_ko": ko, "title_en": a.get("title_en") or a.get("original_title") or title, "original_title": a.get("original_title") or title, "rule": True,
            "auckland": bool(a.get("auckland")) or any("오클랜드" in p for p in places(title))}
