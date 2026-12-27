"""레저(골프·요트·카약·낚시) 요금 데이터: 공식 페이지를 읽어 web/public/data/leisure.json 을 만든다.

- 시설 목록은 data/leisure-src.json (손으로 관리), 평점·직접 확인한 요금은 data/leisure-manual.json 에 적는다.
- 요금은 잘 안 바뀌므로 매일 도는 파이프라인에는 넣지 않았다. 워크플로(.github/workflows/leisure.yml)는 한 달에 한 번 공식 페이지를 받아
  "페이지 글의 지문"이 이전과 같으면 AI 를 쓰지 않고, 바뀐 시설만 AI 로 다시 읽는다(보통 AI 0회). 요금·가입 상태가 바뀌면 changes 에 기록하고 알림.
- 흐름: 좌표(Nominatim, 캐시) → 공식 페이지 글 받기(HTML·PDF) → AI(Gemini)로 요금 항목만 뽑기 → 검증 → 저장.
- 검증: AI 가 뽑은 금액이 실제 페이지 글에 그 숫자로 들어 있지 않으면 버린다(추정·환산·창작 방지). 못 읽은 시설은 이전 값을 유지하고
  "미확인"으로 표시한다. AI 요청은 시설 3곳당 1회(전체 보통 10회 안팎, 1년에 한 번). 키·예산이 없으면 AI 단계는 건너뛴다.

    python scripts/leisure.py              # 바뀐 페이지만 AI 로 갱신 (지문이 같으면 AI 0회)
    python scripts/leisure.py --seed-hashes   # 이미 읽은 값의 지문만 기록(AI 없음)
    python scripts/leisure.py --no-ai      # 좌표·수동 값만 (AI·요금 페이지 읽기 없음)
    python scripts/leisure.py --only g-wainui,g-pupuke
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import io
import json
import logging
import re
import sys
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlparse

import httpx

from common import ROOT, load_config, log

SRC = ROOT / "data" / "leisure-src.json"
MANUAL = ROOT / "data" / "leisure-manual.json"
OUT = ROOT / "web" / "public" / "data" / "leisure.json"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
BBOX = (-37.45, -36.15, 174.20, 175.30)  # 오클랜드 광역시(위도 하한·상한, 경도 하한·상한)
KINDS = ["golf", "sailing", "kayak", "jetski", "fishing", "kids", "swim", "sports", "walk", "gym", "tennis", "climb", "studio"]
FEE_KINDS = ["adult", "couple", "family", "junior", "student", "social", "joining", "joining_family", "greenfee18", "greenfee9", "hire", "tour", "berth", "child", "adult_entry", "family_pass", "lesson", "other"]
PERIODS = ["year", "season", "month", "week", "day", "hour", "round", "once", "person"]
STATUS = ["open", "waitlist", "closed", "unknown"]
BATCH = 3             # AI 한 번에 보내는 시설 수(작게 보내야 과부하·한도에 덜 걸림)
PAGE_CHARS = 5000     # 페이지당 AI 에 보내는 최대 글자
FACILITY_CHARS = 8000
GOLF_PAGE_CHARS, GOLF_FACILITY_CHARS = 7000, 12000   # 회원 종류가 많은 골프장은 길게 읽는다
_FEE, _RATE = r"(?<!cof)fee", r"(?<![a-z])rates?(?![a-z])"     # coffee, curated·corporate 속의 글자는 요금이 아니다
LINK_WORDS = re.compile(rf"member|subscri|{_FEE}|{_RATE}|green|price|pricing|join|categor|cost|admission|entry|ticket|casual|visit|hours|opening|book|timetable|plans\b", re.I)
DETAIL_KEYS = ("booking", "parking", "bring", "busy", "hours", "hours_osm")
FILL_RETRY_DAYS = 30  # 읽었는데 운영 시간이 없던 곳은 30일 뒤에 한 번 더 시도
BOOKING = ["required", "recommended", "walkin", "unknown"]  # Gemini 스키마는 빈 문자열 enum 을 받지 않는다
SKIP_LINKS = re.compile(r"login|log-in|signin|sign-in|members?-?area|member-?portal|cart|checkout|wp-admin", re.I)

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "status": {"type": "string", "enum": STATUS},
                    "status_quote": {"type": "string"},
                    "season": {"type": "string"},
                    "note": {"type": "string"},
                    "details": {
                        "type": "object",
                        "properties": {"booking": {"type": "string", "enum": BOOKING}, "parking": {"type": "string"}, "bring": {"type": "string"},
                                       "busy": {"type": "string"}, "hours": {"type": "string"},
                                       "hours_osm": {"type": "string"}},
                        "required": ["booking", "parking", "bring", "busy", "hours", "hours_osm"],
                        "additionalProperties": False,
                    },
                    "fees": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "kind": {"type": "string", "enum": FEE_KINDS},
                                "amount": {"type": "number"},
                                "period": {"type": "string", "enum": PERIODS},
                                "quote": {"type": "string"},
                            },
                            "required": ["label", "kind", "amount", "period", "quote"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["id", "status", "status_quote", "season", "note", "details", "fees"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

SYSTEM = """당신은 뉴질랜드 레저 시설(골프장·요트클럽·카약·낚시)의 요금표를 정리하는 조사원입니다.
각 시설(id)마다 주어진 공식 페이지 글에서 요금 항목만 뽑으세요. 금액은 모두 NZD 이며, 규칙은 엄격합니다.
- 글에 실제로 적힌 금액만 쓰세요. 계산·환산·추정·평균·다른 시설 값 참고 금지. 모르면 항목을 비우세요.
- kind: adult=성인 1인 정규 연회비(골프는 18홀 풀 플레잉 회원), couple=부부·성인 2인 연회비(총액),
  family=가족 연회비, junior=주니어·청소년, student=학생, social=비플레이 사교 회원, joining=입회비(1회),
  joining_family=가족·부부 회원권의 입회비(1회). 나중에 입회비에서 빼 주는 신청금(application fee)은 joining 이 아니라 other,
  greenfee18=비회원(방문자) 18홀 1인 성인 요금(여러 개면 평일·비제휴 방문자 기준), greenfee9=같은 조건 9홀,
  hire=장비 대여(시간 또는 일 단위), tour=가이드 투어, berth=정박료, other=그 밖의 요금.
  (키즈카페·수영장·가족 시설) child=어린이 1인 입장·이용료(나이 구분은 label 에), adult_entry=성인 1인 입장료, family_pass=가족권(구성은 label 에),
  lesson=어린이 수영·교실 수강료(period=season 은 학기). '무료'라고 적힌 항목은 금액을 만들지 말고 note 에 한국어로 적으세요.
- period: year/season/month/week/day/hour/round(1라운드)/once(1회)/person(1인 1회).
- label: 글에 나온 이름 그대로(영어 가능). quote: 그 금액이 적힌 원문을 80자 이내로 그대로 옮기세요.
- 표의 한 줄(또는 '칸 제목: 값 ; 칸 제목: 값'으로 풀어 적은 줄)에 연회비(annual, subscription)와 입회비(joining, entrance, entry)가 같이 있으면
  두 금액을 각각 항목으로 적으세요(금액이 같아도 둘 다). 입회비가 모든 종류에 같다고 한 문장으로 적혀 있으면 한 번만 적으세요.
- 신청금을 미리 내고 나머지를 낸다고 적혀 있으면 빼기 전의 전체 입회비를 joining 으로 적으세요. 신청·행정 처리비만 적혀 있으면 other 입니다.
- 핸디캡·제휴(affiliated)만 되는 회원은 adult 가 아니라 other, 공공 코스의 1년 시즌 패스(7일)는 adult 입니다.
- 같은 종류가 여럿(예: 풀·위크데이·9홀)이면 각각 별도 항목으로, label 에 구분을 넣으세요. 입회비도 회원 종류마다 다르면 label 에 그 종류를 적으세요. adult 는 가장 일반적인 한 개만.
- status: 지금 신규 회원 가입을 받는지(성인 정회원 기준. 주니어 등 일부 회원만 마감이면 closed·waitlist 가 아님). open=받는다고 적혀 있음(온라인 신청만 멈추고 현장·전화로 받아도 open), waitlist=대기 명단에 올려야 함,
  closed=어떤 방법으로도 신규 가입을 받지 않는다고 적혀 있음, 글만으로 알 수 없으면 unknown.
  status_quote: 그렇게 본 근거 문장 하나를 글에서 그대로 120자 이내로 옮기세요(이어진 글을 그대로, 고치거나 합치지 않음. 회원 종류별로 적혀 있으면 그 종류 이름부터 이어서 옮김). 근거 문장이 없으면 "" 로 두고 status 는 unknown.
- season: 요금이 적용되는 시즌·연도 표기(예: "2026", "1 Sept 2026 – 31 Aug 2027")를 글 그대로. 없으면 "".
- note: 입회 심사·대기·참고 조건을 한국어 한 줄(40자 이내)로. 요금표가 지난해보다 오래된 연도의 것일 때만 "2017년 기준"처럼 그 연도를 맨 앞에 적으세요. 없으면 "".
- details: 방문에 필요한 정보. 글에 분명히 적힌 것만 쓰고, 없으면 빈 문자열("")로 두세요(추측 금지).
  booking: 예약이 필수면 "required", 권장이면 "recommended", 예약 없이 바로 이용이면 "walkin", 글에 없으면 "unknown".
  parking: 주차 안내를 한국어 20자 이내로(예: "무료 주차 있음", "유료 주차 2시간 $4"). bring: 준비물·복장 규정을 한국어 30자 이내로(예: "미끄럼 방지 양말 필수").
  busy: 붐비는 시간·한가한 시간 안내를 한국어 30자 이내로. hours: 운영 시간을 글에 적힌 그대로 70자 이내로(예: "Mon–Fri 6am–9pm, Sat–Sun 7am–7pm").
  hours_osm: 같은 운영 시간을 OpenStreetMap opening_hours 형식으로(예: "Mo-Fr 06:00-21:00; Sa,Su 07:00-19:00"). 요일 Mo Tu We Th Fr Sa Su, 24시간제 HH:MM.
  글에 요일별 시간이 분명할 때만 쓰고, 공휴일·방학·시즌별로 달라 하나로 정리할 수 없거나 확실하지 않으면 "".
모든 id 를 한 번씩 반환하세요. 요금을 못 찾은 시설은 fees 를 빈 배열로."""


# ── 글 받기 ─────────────────────────────────────────────

def _html_to_text(html: str) -> str:
    try:
        import trafilatura

        text = trafilatura.extract(html, include_tables=True, include_comments=False, favor_recall=True)
        if text:
            return text
    except Exception:  # noqa: BLE001
        pass
    text = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"&nbsp;|&#160;", " ", text))


MONEY = re.compile(r"\$\s?\d[\d,]*(?:\.\d{2})?|(?<![\d,.])\d{1,2},\d{3}(?!\d|,\d)")


def _plain(html: str) -> str:
    """태그만 걷어낸 글. 표의 칸은 ' | ', 줄·문단은 줄바꿈으로 남긴다."""
    t = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", html)
    t = re.sub(r"(?i)</t[dh]>", " | ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(?:p|div|tr|li|h\d|section|table|[uod]l|d[td]|option|nav|header|footer|article|main|aside|button|label|figcaption|blockquote)>", "\n", t)
    t = html_lib.unescape(re.sub(r"(?s)<[^>]+>", " ", t))
    lines = (re.sub(r"[\s\u200b]+", " ", x).strip(" |") for x in t.splitlines())
    return "\n".join(x for x in lines if x)


def with_lost_prices(text: str, html: str) -> str:
    """본문만 뽑는 도구가 요금표를 통째로 빠뜨리는 페이지가 있다. 원본에만 있는 금액의 줄을 앞 두 줄(항목 이름)과 함께 덧붙인다."""
    norm = lambda s: re.sub(r"[$,\s]|\.00$", "", s)   # noqa: E731
    have = {norm(m) for m in MONEY.findall(text)}
    lines, want = _plain(html).splitlines(), set()
    for i, line in enumerate(lines):
        if any(norm(m) not in have for m in MONEY.findall(line)):
            want.update(range(max(0, i - 2), min(len(lines), i + 2)))
    return text + "\n" + "\n".join(lines[i] for i in sorted(want)) if want else text


PRICE_CELL = re.compile(r"\$\s?\d|^\d{1,2},\d{3}(?:\.\d\d)?\D{0,3}$|^(?!(?:19|20)\d\d\D{0,3}$)\d{3,4}(?:\.\d\d)?\D{0,3}$")
FEE_HEAD = re.compile(r"fee|sub|price|cost|annual|joining|entrance|entry|rate|total|amount|\$", re.I)


def table_lines(html: str) -> list[str]:
    """HTML 요금표를 줄마다 '칸 제목: 값 ; 칸 제목: 값'으로 풀어 적는다. 연회비와 입회비가 나란한 표에서 어느 금액이 무엇인지 분명해진다."""
    try:
        import lxml.html

        root = lxml.html.fromstring(html)
    except Exception:  # noqa: BLE001
        return []
    out: list[str] = []
    for tb in root.iter("table"):
        if sum(1 for _ in tb.iter("table")) > 1:
            continue                                                    # 화면 배치에 쓴 바깥 표
        head: list[str] = []
        section = ""
        for tr in tb.iter("tr"):
            wide: list[str] = []                                        # 합친 칸(colspan)은 제목 줄에서만 되풀이한다
            cells: list[str] = []
            for c in tr:
                if c.tag in ("td", "th"):
                    v = re.sub(r"[\s\u200b\xa0]+", " ", c.text_content()).strip()
                    n = min(int(c.get("colspan") or 1) if str(c.get("colspan") or 1).isdigit() else 1, 12)
                    wide += [v] * n
                    cells += [v] + [""] * (n - 1)
            filled = [c for c in cells if c]
            priced = [bool(PRICE_CELL.search(c)) for c in cells]
            if not any(priced):
                if len(filled) >= 2:
                    head, section = wide, ""
                elif filled and len(filled[0]) <= 60:
                    section = filled[0]
                continue
            if not head:
                continue
            parts = [section] if section else []
            for i, c in enumerate(cells):
                h = head[i] if i < len(head) else ""
                if c and priced[i] and "$" not in c and FEE_HEAD.search(h):
                    c = "$" + c
                if c:
                    parts.append(f"{h}: {c}" if h and h != c else c)
            out.append(" ; ".join(parts))
    return out[:80]


def script_prices(html: str, text: str) -> list[str]:
    """화면을 스크립트로 그리는 페이지는 글이 스크립트 안에만 있다. 그 안의 문장 가운데 화면 글에 없는 금액이 든 것만 꺼낸다."""
    have = {re.sub(r"[$,\s]|\.00$", "", m) for m in MONEY.findall(text)}
    out: list[str] = []
    for body in re.findall(r"(?is)<script\b[^>]*>(.*?)</script>", html):
        body = re.sub(r"\\u00(3[cCeE]|26|27|22)", lambda m: chr(int(m.group(1), 16)), body)      # "\\u003e$145 per year" → ">$145 per year"
        for m in re.finditer(r"\$\s?\d[\d,]{2,}(?:\.\d{2})?", body):
            if re.sub(r"[$,\s]|\.00$", "", m.group()) in have:
                continue
            left = re.split(r"[\"'`<>{}\\\n]", body[max(0, m.start() - 140): m.start()])[-1]
            right = re.split(r"[\"'`<>{}\\\n]", body[m.end(): m.end() + 80])[0]
            line = re.sub(r"\s+", " ", left + m.group() + right).strip()
            if line not in out:
                out.append(line)
    return out[:40]


def golf_text(text: str, html: str) -> str:
    """골프장 페이지의 글: 풀어 적은 요금표를 맨 앞에, 추출기가 빠뜨린 금액을 뒤에 붙인다. 가족 회원권 문장은 잘리지 않게 앞에 둔다."""
    text = with_lost_prices(text, html)
    extra = script_prices(html, text)
    if extra:
        text += "\n" + "\n".join(extra)
    table = table_lines(html)
    if table:
        text = "\n".join(table) + "\n" + text
    fam = family_line(text) or family_line(_plain(html))
    if fam and fam not in focus_golf(text, GOLF_PAGE_CHARS):
        text = fam + "\n" + text
    return text


def contact_of(html: str) -> dict:
    """페이지의 전화·메일(링크 먼저, 없으면 글) → {"tel": "09 443 5002", "mail": "admin@club.co.nz"}. 개인 이름 같은 주소는 쓰지 않는다."""
    out: dict[str, str] = {}
    plain = _plain(html)
    for raw in re.findall(r"""(?i)href=["']tel:([^"']+)""", html) + re.findall(r"(?<!\d)(?:\+64[\s(]*0?|\(?0)\)?\s?9\)?[\s-]?\d{3}[\s-]?\d{4}(?!\d)", plain):
        d = re.sub(r"\D", "", html_lib.unescape(raw).replace("%20", ""))
        d = "0" + d[2:].lstrip("0") if d.startswith("64") else d
        if re.fullmatch(r"0[34679]\d{7}", d):              # 유선 번호만(직원 휴대폰은 뺀다)
            out["tel"] = f"{d[:2]} {d[2:5]} {d[5:]}"
            break
    for raw in re.findall(r"""(?i)href=["']mailto:([^"'?]+)""", html) + re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", plain):
        m = html_lib.unescape(raw).replace("%20", "").strip().lower()
        if re.fullmatch(r"(?:admin|info|office|golf|club|manager|gm|secretary|enquir\w*|contact|reception|members?(?:hip)?|support|hello|proshop)[\w.-]*@[\w.-]+\.\w+", m):
            out["mail"] = m
            break
    return out


def _pdf_to_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader

        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages[:6])
    except Exception as e:  # noqa: BLE001
        log.warning("pdf read failed: %s", e)
        return ""


# 페이지 대신 사람인지 확인하는 화면이 온 경우. 우회하지 않는다: 읽지 못한 것으로 보고 이전 값을 그대로 두며, 이번 실행에서는 그 사이트를 더 열지 않는다
BOT_CHECK = re.compile(r"request is being verified|checking your browser|verify(?:ing)? (?:that )?you are (?:a )?human|enable javascript and cookies to continue", re.I)
BLOCKED: set[str] = set()


def fetch_page(client: httpx.Client, url: str) -> tuple[str, str]:
    """(글, 원본 HTML). 실패하면 빈 값."""
    r = None
    if urlparse(url).netloc in BLOCKED:
        return "", ""
    for attempt in range(2):
        try:
            r = client.get(url)
            r.raise_for_status()
            break
        except httpx.HTTPStatusError as e:
            if e.response.status_code >= 500 and attempt == 0:
                time.sleep(4)
                continue
            log.warning("leisure fetch failed %s: %s", url, e)
            return "", ""
        except Exception as e:  # noqa: BLE001
            log.warning("leisure fetch failed %s: %s", url, e)
            return "", ""
    if r is None:
        return "", ""
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or url.lower().split("?")[0].endswith(".pdf"):
        return _pdf_to_text(r.content), ""
    text = _html_to_text(r.text)
    if len(text) < 500 and BOT_CHECK.search(text):
        BLOCKED.add(urlparse(url).netloc)
        log.warning("leisure: 확인 화면만 와서 읽지 못함 %s", url)
        return "", ""
    return text, r.text


def link_rank(words: str) -> int:
    """회원권을 보는 곳(골프·요트)에서 먼저 읽을 순서: 회원 종류 → 요금 → 그 밖, 예약·신청서·매장 페이지는 뒤로."""
    later = re.search(r"form\b|sign-?up|book|tee[ -]?time|my-|member-home|corporate|pro-?shop|gift|voucher", words, re.I)
    return (3 if later else 0) + (0 if re.search(r"categor|member|subscri|package", words, re.I) else 1 if re.search(rf"{_FEE}|pric|{_RATE}|cost", words, re.I) else 2)


def discover_links(html: str, base: str, limit: int = 3, member_first: bool = False) -> list[str]:
    """홈페이지에서 요금·회원 관련 링크를 최대 limit 개 찾는다(같은 사이트만).
    member_first 면 나온 순서 대신 link_rank 순서로 고른다(예약 링크가 먼저 나와 요금 페이지를 놓치지 않게)."""
    host = urlparse(base).netloc
    out: list[str] = []
    rank: dict[str, int] = {}
    seen: set[str] = set()
    for m in re.finditer(r'(?is)<a\s[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', html or ""):
        href, label = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
        url = urljoin(base, href)
        if urlparse(url).netloc != host or url == base or url.lower().endswith((".jpg", ".png", ".jpeg", ".gif")):
            continue
        if SKIP_LINKS.search(label) or SKIP_LINKS.search(urlparse(url).path):
            continue
        if LINK_WORDS.search(label) or LINK_WORDS.search(urlparse(url).path):
            page = re.sub(r"[?&]ComeFromCat=\d+", "", url) if member_first else url    # 메뉴 번호만 다른 같은 페이지
            if page not in seen:
                seen.add(page)
                out.append(url)
                rank[url] = link_rank(f"{label} {urlparse(url).path}")
        if len(out) >= limit and not member_first:
            break
    return sorted(out, key=rank.__getitem__)[:limit] if member_first else out


# 가족·부부 '회원권'이 있다는 말. 'family members'(식구)나 'family golf'(행사)는 아니다
FAMILY_LINE = re.compile(r"\b(?:famil(?:y|ies)|couples?|joint|household)\s+(?:[a-z&/-]+\s+){0,2}(?:memberships?|subscriptions?|packages?|categor(?:y|ies))\b"
                         r"|\b(?:memberships?|subscriptions?|packages?)\s*(?:for|[-–—:|])\s*(?:the\s+|your\s+|whole\s+|entire\s+)*(?:famil(?:y|ies)|couples?)\b", re.I)


def family_line(text: str) -> str:
    """가족·부부 회원권을 말하는 문장 하나(사교 회원 이야기는 뺀다). 없으면 빈 글."""
    for line in text.splitlines():
        for s in re.split(r"(?<=[.!?])\s+", line):
            m = FAMILY_LINE.search(s)
            if m and not re.search(r"\bsocial\b", s, re.I):
                return re.sub(r"\s+", " ", s[max(0, m.start() - 60): m.end() + 110]).strip(" |")
    return ""


FEE_WORDS = r"\$|member|fee|joining|subscri|green|rate|couple|family|junior|season|annual|per "
BARE_PRICE = re.compile(r"(?<![\d$,./:-])(?!(?:19|20)\d\d\b)\d{3,4}(?:\.\d\d)?(?![\d,/:-])")     # $ 없이 적은 요금('7 days 2130'). 연도·전화·거리 표기는 뺀다


def focus_golf(text: str, limit: int) -> str:
    """회원 종류가 많은 골프장 글: 금액이 든 줄과 바로 앞뒤 줄을 먼저 고르고, 자리가 남으면 회원·요금 단어가 든 줄을 더해 원래 순서로 잇는다."""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= limit:
        return text
    lines, picked, size, seen = text.splitlines(), set(), 0, set()
    priced = lambda s: bool(MONEY.search(s)) or (len(s) <= 100 and bool(BARE_PRICE.search(s)))   # noqa: E731
    for want in (priced, re.compile(FEE_WORDS, re.I).search):
        for i, line in enumerate(lines):
            if not want(line):
                continue
            for k in range(max(0, i - 1), min(len(lines), i + 2)):
                if k in picked or lines[k] in seen:
                    continue
                if size + len(lines[k]) + 1 > limit:
                    return "\n".join(lines[j] for j in sorted(picked))
                picked.add(k)
                seen.add(lines[k])
                size += len(lines[k]) + 1
    return "\n".join(lines[j] for j in sorted(picked))


def focus(text: str, limit: int) -> str:
    """긴 글에서 금액·요금 단어가 있는 줄을 우선 남긴다."""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= limit:
        return text
    keep = re.compile(FEE_WORDS, re.I)
    lines = text.splitlines()
    picked: list[str] = []
    size = 0
    for i, line in enumerate(lines):
        if keep.search(line):
            for seg in lines[max(0, i - 1): i + 2]:
                if seg not in picked:
                    picked.append(seg)
                    size += len(seg) + 1
        if size >= limit:
            break
    return "\n".join(picked)[:limit]


def collect_text(client: httpx.Client, fac: dict, contact: dict | None = None) -> tuple[str, list[str]]:
    """시설 한 곳의 공식 페이지 글을 모은다 → (글, 읽은 주소들). contact 를 주면 페이지에 적힌 전화·메일을 담아 준다."""
    pages = list(fac.get("pages") or [])
    chunks, used = [], []
    home_html = ""
    member_first = fac.get("kind") in ("golf", "sailing")
    golf = fac.get("kind") == "golf"
    pick, page_chars, facility_chars = (focus_golf, GOLF_PAGE_CHARS, GOLF_FACILITY_CHARS) if golf else (focus, PAGE_CHARS, FACILITY_CHARS)

    def read(url: str) -> tuple[str, str]:
        text, html = fetch_page(client, url)
        if golf and html:
            text = golf_text(text, html)
            if contact is not None:
                contact.update({k: v for k, v in contact_of(html).items() if k not in contact})
        return text, html

    if not pages and fac.get("home"):
        text, home_html = read(fac["home"])
        if text:
            chunks.append(f"[{fac['home']}]\n{pick(text, page_chars // 2)}")
            used.append(fac["home"])
        pages = discover_links(home_html, fac["home"], member_first=member_first)
    explicit = bool(fac.get("pages"))
    for url in pages[:4]:
        text, _ = read(url)
        if text:
            chunks.append(f"[{url}]\n{pick(text, page_chars)}")
            used.append(url)
        time.sleep(0.4)
    if explicit and not chunks and fac.get("home"):  # 적어 둔 페이지 주소가 바뀌었으면 홈페이지에서 다시 찾는다
        text, home_html = read(fac["home"])
        if text:
            chunks.append(f"[{fac['home']}]\n{pick(text, page_chars // 2)}")
            used.append(fac["home"])
        for url in discover_links(home_html, fac["home"], member_first=member_first)[:2]:
            text, _ = read(url)
            if text:
                chunks.append(f"[{url}]\n{pick(text, page_chars)}")
                used.append(url)
            time.sleep(0.4)
    return "\n\n".join(chunks)[:facility_chars], used


# ── 검증 ────────────────────────────────────────────────

def amount_in_text(amount: float, text: str) -> bool:
    """금액이 페이지 글에 그 숫자 그대로 있는지(1,325 · 1325 · 1,325.00 등)."""
    variants = {f"{amount:,.0f}", f"{amount:.0f}", f"{amount:,.2f}", f"{amount:.2f}"}
    if abs(amount - round(amount)) > 1e-9:
        variants -= {f"{amount:,.0f}", f"{amount:.0f}"}
    for v in variants:
        if re.search(rf"(?<![\d,.]){re.escape(v)}(?![\d])", text):
            return True
    return False


def clean_fees(fees: list[dict], text: str) -> list[dict]:
    out, seen = [], set()
    for f in fees or []:
        try:
            amount = float(f["amount"])
        except (KeyError, TypeError, ValueError):
            continue
        kind = f.get("kind") if f.get("kind") in FEE_KINDS else "other"
        period = f.get("period") if f.get("period") in PERIODS else "year"
        if not (3 <= amount <= 300000) or not amount_in_text(amount, text):
            log.info("leisure: dropped unverifiable fee %s %.2f", f.get("label"), amount)
            continue
        key = (kind, f.get("label", ""), amount, period)
        if key in seen:
            continue
        seen.add(key)
        out.append({"label": str(f.get("label", ""))[:60], "kind": kind, "amount": round(amount, 2), "period": period,
                    "quote": str(f.get("quote", ""))[:100]})
    return out


PRIMARY_LABEL = re.compile(r"full|unlimited|7.?day|seven|standard|playing|18|adult|single|individual|open|regular", re.I)
# 'Senior (Adult)' 는 요트 클럽에서 성인 정회원이라는 뜻이라 뺀다(골프의 senior 는 고령 회원)
GROUP_LABEL = re.compile(r"family|couple|joint|junior|student|youth|social|corporate|country|9.?hole|week.?day|midweek|off.?peak|intermediate|senior(?!s?\s*\(?\s*adult)|ladies|veteran|renew|returning", re.I)
RENEWAL = re.compile(r"renew|returning|existing member", re.I)
SPECIAL_GREEN = re.compile(r"special|(?:mon|tues|wednes|thurs|fri)day|twilight|guest|junior|promo|offer", re.I)   # 행사·동반·주니어 요금은 방문자 요금의 대표가 아니다


NOT_PLAYING = re.compile(r"\bhandicap\b|\baffiliat|non[- ]?playing", re.I)      # 골프를 치는 회원권이 아니라 핸디캡·제휴 등록
WHOLE_JOINING = re.compile(r"\$\s?(\d[\d,]*(?:\.\d{2})?)\s+(?:joining|entrance|entry)\s+fee\s+(?:less|minus|after)\b", re.I)
ADMIN_FEE = re.compile(r"application|administration|\badmin\b|nomination|deposit", re.I)
JOIN_NAME = re.compile(r"join|entrance|entry", re.I)


def normalize_primary(fees: list[dict], facility_kind: str) -> list[dict]:
    """한 종류(adult·couple·family·joining·greenfee)에는 대표 1개만 남기고 나머지는 other 로 내린다(이름은 그대로).
    - 골프 외 시설에는 greenfee 종류가 없으므로 other 로.
    - adult 대표: 이름이 풀·언리미티드·7일 등 '정규'이면서 주니어·가족·위크데이 등이 아닌 것 중 가장 비싼 것(없으면 가장 비싼 것).
    - joining 대표: 주니어·법인이 아닌 것 중 가장 비싼 것(보통 정규 18홀 회원의 입회비. 사교·9홀 등은 더 싸다). 가족·부부 회원권의 입회비는 joining_family 로 따로 둔다.
    - couple·family 대표: 재가입(renewing) 요금이 아닌 것 중 가장 싼 것. greenfee 대표: 행사·동반 요금이 아닌 첫 번째(없으면 대표 없음)."""
    out = [dict(f) for f in fees]
    for f in out:  # 입회비를 other 로 내려 둔 이전 값도 다시 후보로
        if f["kind"] == "other" and f["period"] in ("once", "year") and re.search(r"joining|entrance|entry fee", f["label"], re.I):
            f["kind"] = "joining"
        if f["kind"] == "joining" and re.search(r"famil|couple|joint", f["label"], re.I):
            f["kind"] = "joining_family"
    if facility_kind != "golf":
        for f in out:
            if f["kind"] in ("greenfee18", "greenfee9"):
                f["kind"] = "other"
    else:
        for f in out:
            if f["kind"] == "adult" and (NOT_PLAYING.search(f["label"]) or (f["period"] in ("year", "season") and f["amount"] < 300)):
                f["kind"] = "other"             # 연 $300이 안 되는 것은 핸디캡 등록·제휴 회원이거나 공공 코스에서 활동하는 클럽의 회비라, 라운드가 들어 있는 연회비가 아니다
            elif f["kind"] == "joining":
                whole = WHOLE_JOINING.search(f.get("quote") or "")
                if whole:                       # "$300 (that's a $500 Joining Fee less the $200 Application Fee)" → 전체 입회비는 500
                    f["amount"] = float(whole.group(1).replace(",", ""))
                elif ADMIN_FEE.search(f["label"]) and not JOIN_NAME.search(f["label"]):
                    f["kind"] = "other"
    def demote_except(kind: str, keep: dict | None) -> None:
        for f in out:
            if f["kind"] == kind and f is not keep:
                f["kind"] = "other"
    adults = [f for f in out if f["kind"] == "adult" and f["period"] in ("year", "season")]
    if adults:
        regular = [f for f in adults if PRIMARY_LABEL.search(f["label"]) and not GROUP_LABEL.search(f["label"])] or \
                  [f for f in adults if not GROUP_LABEL.search(f["label"])] or adults
        demote_except("adult", max(regular, key=lambda f: f["amount"]))
    joins = [f for f in out if f["kind"] == "joining"]
    if joins:
        indiv = [f for f in joins if not re.search(r"junior|corporate|business", f["label"], re.I)] or joins
        demote_except("joining", max(indiv, key=lambda f: f["amount"]))
    fam_joins = [f for f in out if f["kind"] == "joining_family"]
    if fam_joins:
        demote_except("joining_family", max([f for f in fam_joins if re.search(r"famil", f["label"], re.I)] or fam_joins, key=lambda f: f["amount"]))
    for k in ("couple", "family"):
        demote = [f for f in out if f["kind"] == k and re.search(r"social", f["label"], re.I)]   # 사교(비플레이) 커플·가족 회원은 연회비 비교 대상이 아니다
        for f in demote:
            f["kind"] = "other"
        group = [f for f in out if f["kind"] == k]
        if len(group) > 1:
            demote_except(k, min([f for f in group if not RENEWAL.search(f["label"])] or group, key=lambda f: f["amount"]))
    for k in ("greenfee18", "greenfee9"):
        demote_except(k, next((f for f in out if f["kind"] == k and not SPECIAL_GREEN.search(f["label"])), None))
    return out


CATEGORIES = [re.compile(p, re.I) for p in (r"\bfull\b|\b7[ -]?days?\b|\bseven[ -]day", r"\b[56][ -]?days?\b|\b(?:five|six)[ -]day|week[ -]?days?\b|mid[ -]?week|\bsunday", r"off[ -]?peak",
                                              r"\b(?:9|nine)[ -]?holes?\b", r"intermediate|\bunder[ -]?(?:2|3)\d\b|\b(?:19|2\d|3\d)\s?[-–]\s?\d\d\b", r"\bjuniors?\b|\bunder[ -]?(?:1\d|20)\b", r"\bstudents?\b",
                                              r"\bsocial\b", r"\bcorporate\b", r"\bcountry\b", r"\bveterans?\b|\bseniors?\b")]
JOIN_WORDS = re.compile(r"join(?:ing|er'?s?)?\s+(?:fee|cost)|entrance\s+fee|entry\s+fee|admission\s+fee|application\s+fee|nomination\s+fee|initiation|one[ -]off\s+(?:fee|payment|entry|joining)", re.I)
NO_JOIN = re.compile(r"\b(?:no|nil|zero)\s+(?:joining|entrance|entry)\s+fees?\b|\b(?:joining|entrance|entry)\s+fees?\s*(?:is|are|[:|–-])?\s*(?:nil|none|waived|free|\$0(?![\d.,]))", re.I)


JOIN_LINE = re.compile(r"\b(?:joining|joiner'?s|entrance)\s+fees?\b", re.I)
ASK_US = re.compile(r"\bPOA\b|\bprice on (?:application|request)\b|\b(?:phone|call|e-?mail|contact)\b[^.\n]{0,40}\bto discuss\b[^.\n]{0,60}\bmembership", re.I)


def joining_line(text: str) -> str:
    """입회비가 있다고 적은 문장 하나('입회비 없음'은 뺀다). 금액이 적혀 있지 않을 때 화면이 '있음 · 금액 문의'라고 적는 근거.
    바로 옆이나 다음 줄에 금액이 있으면 적힌 금액을 못 읽은 것이므로 뺀다."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for s in re.split(r"(?<=[.!?])\s+", line):
            m = JOIN_LINE.search(s)
            if m and not NO_JOIN.search(s):
                if MONEY.search(s[max(0, m.start() - 12): m.end() + 40]) or re.match(r"\W*\d", (lines[i + 1:] or [""])[0]):
                    continue
                return re.sub(r"\s+", " ", s[max(0, m.start() - 60): m.end() + 90]).strip(" |")
    return ""


def page_says(fees: list[dict], text: str) -> dict[str, str]:
    """금액이 없는 칸을 '모름'과 구분한다(골프). 회원 종류를 여럿 적어 둔 요금표에서만 '없음'이라고 본다. 모르면 적지 않는다.
    - family: fee(금액 있음) · ask(회원권은 있는데 금액은 안 적힘, family_quote 가 그 문장) · none(요금표에 가족·부부 회원권이 없음)
    - joining: zero(입회비가 없다고 적힘) · none(요금표에 입회비 이야기가 없음) · ask(입회비는 있는데 금액이 안 적힘, joining_quote 가 그 문장)
    - adult: ask(요금은 문의하라고 적힘)"""
    says: dict[str, str] = {}
    fees = [f for f in fees if f.get("source") not in ("web", "manual")]
    parts = re.split(r"(?m)^\[(https?://[^\]\s]+)\]$", text)
    pages = [body for url, body in zip(parts[1::2], parts[2::2]) if re.search(r"member|categor|subscri|join", urlparse(url).path, re.I)]
    adult = any(f["kind"] == "adult" for f in fees)
    listed = adult and len({f["label"] for f in fees if f["period"] in ("year", "season")}) >= 3
    listed = listed or any(sum(1 for c in CATEGORIES if c.search(p)) >= 4 for p in pages)
    line = family_line(text)
    if any(f["kind"] in ("family", "couple") and f["period"] in ("year", "season") for f in fees):
        says["family"] = "fee"
    elif line:
        says["family"], says["family_quote"] = "ask", line
    elif listed:
        says["family"] = "none"
    if not any(f["kind"] == "joining" for f in fees) and adult and listed:
        nil = next((s for s in re.split(r"(?<=[.!?])\s+|\n", text) if NO_JOIN.search(s) and not GROUP_LABEL.search(s)), "")
        if nil or not JOIN_WORDS.search(text):
            says["joining"] = "zero" if nil else "none"
    if "joining" not in says and not any(f["kind"] == "joining" for f in fees) and (line := joining_line(text)):
        says["joining"], says["joining_quote"] = "ask", line
    if not adult and ASK_US.search("\n".join(pages)):
        says["adult"] = "ask"
    return says


def without_web(fac: dict) -> dict:
    """검색 결과로 채운 값(요금·판단·가입 상태)을 뺀 시설. 수집기가 읽은 값끼리만 견주고, 다시 채울 때도 늘 같은 데서 시작한다."""
    web = fac.get("web") or {}
    fac = {**fac, "fees": [f for f in fac.get("fees", []) if f.get("source") != "web"]}
    fac.pop("web", None)
    if web.get("says"):
        fac["says"] = {k: v for k, v in (fac.get("says") or {}).items() if k not in web["says"]}
    if web.get("status"):
        fac["status"], fac["status_quote"] = "unknown", ""
    return fac


def fill_from_web(fac: dict, web: dict | None) -> dict:
    """공식 페이지를 수집기가 읽지 못한 칸만, 웹 검색에 나온 그 페이지의 값(leisure-manual.json 의 web)으로 채운다.
    값마다 source=web 과 본 날짜를 붙여 화면이 '검색으로 본 값'이라고 적는다. 대표 요금이 다 읽히면 통째로 저절로 빠진다.
    요금(fees) 말고 판단(says)·가입 상태(status, status_quote)·메모(note, note_en)도 적을 수 있고, 수집기가 읽은 판단이 있으면 그쪽을 쓴다."""
    fac, web = without_web(fac), web or {}
    have = {f["kind"] for f in fac["fees"]}
    add = [{**f, "source": "web"} for f in web.get("fees", []) if f["kind"] == "other" or f["kind"] not in have]
    if not web or not (any(f["kind"] in (*WATCH_KINDS, "hire", "tour") for f in add) if web.get("fees") else "adult" not in have):
        return fac
    fac["fees"] = fac["fees"] + add
    mark = {k: web[k] for k in ("date", "url", "note", "note_en") if web.get(k)}
    says = {k: v for k, v in (web.get("says") or {}).items() if k not in (fac.get("says") or {})}
    if says:
        fac["says"], mark["says"] = {**(fac.get("says") or {}), **says}, sorted(says)
    if web.get("status") in STATUS and fac.get("status") in (None, "", "unknown"):
        fac["status"], fac["status_quote"], mark["status"] = web["status"], web.get("status_quote", ""), True
    return {**fac, "web": mark}


def merge_manual(fac: dict, manual: dict) -> dict:
    """data/leisure-manual.json 의 평점·직접 확인한 요금·메모를 덮어쓴다(수동 값이 우선)."""
    m = manual.get(fac["id"])
    if fac.get("web") or (m or {}).get("web"):
        fac = fill_from_web(fac, (m or {}).get("web"))
    if not m:
        return fac
    if m.get("says"):        # 요금을 공개하지 않는 곳 등, 사람이 공식 페이지 문장을 보고 적은 것. 수집기가 읽은 판단이 있으면 그쪽을 쓴다
        fac["says"] = {**m["says"], **(fac.get("says") or {})}
    if m.get("hide"):
        fac["hide"] = True
    if m.get("rating"):
        fac["rating"] = m["rating"]
    if m.get("ages"):
        fac["ages"] = m["ages"]      # 적합 연령 태그 직접 지정 (baby 0~4 · kid 5~12 · teen 13~17 · adult · family 가족 함께)
    if m.get("indoor") is not None:
        fac["indoor"] = m["indoor"]
    if m.get("note"):
        fac["note"] = m["note"]
    if m.get("status") in STATUS:
        fac["status"] = m["status"]
    if m.get("fees") and m.get("replace_fees"):   # 자동 수집값이 엉뚱할 때(예: 수영장 페이지의 헬스장 요금) 수집한 요금을 모두 버리고 직접 넣은 값만 쓴다
        fac["fees"] = [{**f, "source": "manual"} for f in m["fees"]]
        fac["checked"] = m.get("checked", "")
    elif m.get("replace_fees"):
        fac["fees"] = []
        fac["checked"] = m.get("checked", fac.get("checked", ""))
    elif m.get("fees"):
        mine = {(f["kind"], f.get("label", "")) for f in m["fees"]}
        fac["fees"] = [f for f in fac.get("fees", []) if (f["kind"], f.get("label", "")) not in mine] + \
                      [{**f, "source": "manual"} for f in m["fees"]]
        fac["checked"] = m.get("checked", "")  # 직접 넣은 요금은 확인일을 적어야 확인일로 표시(없으면 "확인 전")
    return fac


# ── 좌표 ────────────────────────────────────────────────

def in_auckland(lat: float, lon: float) -> bool:
    return BBOX[0] <= lat <= BBOX[1] and BBOX[2] <= lon <= BBOX[3]


def geocode(client: httpx.Client, query: str, bounded: bool = False) -> list[float] | None:
    params = {"q": query, "format": "json", "limit": 1, "countrycodes": "nz"}
    if bounded:  # 오클랜드 안에서만 찾기 (왼쪽,위,오른쪽,아래)
        params.update({"viewbox": f"{BBOX[2]},{BBOX[1]},{BBOX[3]},{BBOX[0]}", "bounded": 1})
    try:
        r = client.get(NOMINATIM, params=params)
    except httpx.HTTPError as e:
        log.warning("geocode failed %s: %s", query, e)
        return None
    time.sleep(1.1)  # Nominatim 사용 정책: 초당 1회
    if r.status_code != 200 or not r.json():
        return None
    row = r.json()[0]
    lat, lon = float(row["lat"]), float(row["lon"])
    return [round(lat, 5), round(lon, 5)] if in_auckland(lat, lon) else None


def locate(client: httpx.Client, s: dict) -> list[float] | None:
    """좌표 찾기: 적어 둔 geo → 주소(geo2) → 이름만(오클랜드 안에서)."""
    tries = [(s.get("geo") or f"{s['name']}, Auckland", False)]
    if s.get("geo2"):
        tries.append((s["geo2"], False))
    tries.append((re.sub(r"\s*\(.*?\)", "", s["name"]), True))
    for q, bounded in tries:
        ll = geocode(client, q, bounded)
        if ll:
            return ll
    return None


# ── AI 추출 ─────────────────────────────────────────────

def extract(llm, batch: list[tuple[dict, str]]) -> dict[str, dict]:
    user = "\n\n=====\n\n".join(f"[id] {f['id']}\n[이름] {f['name']}\n[종류] {f['kind']}\n{text}" for f, text in batch)
    out = llm.json_call(task="summary", system=SYSTEM, user=user, schema=SCHEMA, max_tokens=24000)
    return {row.get("id"): row for row in out.get("items", [])}


WATCH_KINDS = ("adult", "couple", "family", "joining", "joining_family", "greenfee18")


def text_hash(text: str) -> str:
    """페이지 글의 지문. 같으면 AI 로 다시 읽지 않는다(공백·대소문자 차이는 무시)."""
    return hashlib.sha1(re.sub(r"\s+", " ", text).strip().lower().encode("utf-8")).hexdigest()[:16]


def clean_note(note: str, text: str, today: str) -> str:
    """AI 메모 앞의 'NNNN년 기준'은 지난해보다 오래된 요금표에만 붙인다. 글에 없는 연도이거나 지금 요금표면 그 말만 뺀다."""
    m = re.match(r"\s*((?:19|20)\d\d)(?:\s*/\s*(?:20)?\d\d)?년 기준[\s,.:·-]*", note)
    if m and (m.group(1) not in text or int(m.group(1)) >= int(today[:4]) - 1):
        note = note[m.end():]
    if re.fullmatch(r"[\d\s/~–-]+(?:년도?|시즌|기준|적용|\s)*\.?", note) and int(max(re.findall(r"20\d\d", note) or ["0"])) >= int(today[:4]) - 1:
        return ""          # 지금 '2026/2027 시즌'이라고만 적은 메모는 시즌 칸과 겹친다. 오래된 해는 남긴다
    return note.strip()[:80]


def fee_map(fees: list[dict]) -> dict[str, float]:
    return {f["kind"]: f["amount"] for f in fees if f["kind"] in WATCH_KINDS and f.get("period") in ("year", "season", "once", "round")}


def _flat(s: str | None) -> str:
    """비교용 글: 띄어쓰기·줄바꿈·표 칸막이(|)·대소문자 차이를 없앤다."""
    return re.sub(r"[\s|]+", " ", s or "").strip().lower()


def still_there(fee: dict, text: str) -> bool:
    """이전에 근거로 적어 둔 문장과 금액이 지금 글에도 그대로 있는지. (근거 문장은 100자에서 잘려 있어 바로 뒤 80자까지 금액을 찾는다)"""
    q, t = _flat(fee.get("quote")), _flat(text)
    i = t.find(q) if len(q) >= 4 else -1
    while i >= 0:
        if amount_in_text(fee["amount"], t[i:i + len(q) + 80]):
            return True
        i = t.find(q, i + 1)
    return False


CLOSED_WORDS = re.compile(r"clos|\bfull\b|not (?:currently |presently )?(?:be )?(?:accept|tak|open|avail)|no (?:new|longer|vacanc)|unable to|suspend|paus|on hold|capacity", re.I)
OPEN_WORDS = re.compile(r"\bopen|accept|welcom|\bjoin|appl(?:y|ic)|regist|sign[\s-]*up|enrol|availab|interested|encourag|vacanc|\bspaces?\b|new members?|enquir|\bbecom\w*|invit", re.I)
WAIT_WORDS = re.compile(r"wait(?:ing)?[\s-]*list|wait to join|register (?:your |an )?interest|expressions? of interest", re.I)
# 일부 회원만 이야기하는 문장(주니어·평일·9홀 등)과, 그래도 성인 정회원까지 말한다고 볼 수 있는 말
SOME_ONLY = re.compile(r"\b(?:junior|youth|student|child(?:ren)?|weekday|mid[\s-]?week|(?:9|nine)[\s-]hole|off[\s-]peak|social|country|corporate)s?\b", re.I)
ADULT_WORDS = re.compile(r"\b(?:adults?|full[\s-]+(?:playing|member\w*|golf\w*|seven|7|and)|senior|all (?:member\w*|categor\w*|new)|new members?)\b", re.I)
ONE_KIND = re.compile(r"\bthis (?:category|membership|option|type|class|tier)\b", re.I)


def _words(s: str | None) -> str:
    """문장 비교용: 글자와 숫자만 남긴다(따옴표 모양·줄표·띄어쓰기 차이 무시)."""
    return re.sub(r"[^a-z0-9가-힣]+", " ", (s or "").lower()).strip()


WAITLIST_OPEN = re.compile(r"wait(?:ing)?[\s-]*list\b[^.!?]{0,30}\bopen\b|\bjoin (?:our|the) wait(?:ing)?[\s-]*list", re.I)


def clean_status(row: dict, text: str) -> tuple[str, str]:
    """가입 상태도 요금처럼 근거 문장이 공식 페이지에 실제로 있을 때만 쓴다. (상태, 근거 문장)"""
    st, q = row.get("status"), re.sub(r"\s+", " ", str(row.get("status_quote") or "")).strip()[:160]
    if st not in STATUS or st == "unknown" or len(_words(q)) < 8 or _words(q) not in _words(text):
        return "unknown", ""
    if st == "open" and WAITLIST_OPEN.search(q) and not re.search(r"\b(?:no|not|without)\b[^.!?]{0,30}wait", q, re.I):   # '대기 명단을 받기 시작했다'는 바로 가입이 아니다
        st = "waitlist"
    need = {"closed": CLOSED_WORDS, "waitlist": WAIT_WORDS}.get(st)
    if need and (not need.search(q) or (SOME_ONLY.search(q) and not ADULT_WORDS.search(q))):   # 주니어·평일 회원만 마감인 문장은 정회원 가입 상태가 아니다
        return "unknown", ""
    if st == "open" and (not OPEN_WORDS.search(q) or (WAIT_WORDS.search(q) and not re.search(r"\bno\s+wait", q, re.I))):   # '2027 Membership & Subscriptions' 같은 제목이나 '관심 등록을 남기세요'는 가입을 받는다는 근거가 아니다
        return "unknown", ""
    if need and ONE_KIND.search(q) and "adult" not in whose(text, q, row.get("fees") or []):
        return "unknown", ""
    return st, q


def whose(text: str, quote: str, fees: list[dict]) -> set[str]:
    """'This category is now full.'처럼 회원 종류 하나에 붙은 문장이 어느 종류 이야기인지: 그 문장 바로 앞에 나온 회원 종류 이름으로 찾는다."""
    t, q, out = f" {_words(text)} ", f" {_words(quote)} ", set()
    names = [(f" {_words(f.get('label'))} ", str(f.get("kind"))) for f in fees if f.get("period") == "year" and _words(f.get("label"))]
    at = t.find(q)
    while at >= 0:
        # 끝나는 자리가 가장 가까운 이름, 같으면 더 긴 이름('Off Peak Full Playing' 안의 'Full Playing'에 속지 않게)
        near = max(((pos + len(n), len(n), k) for n, k in names if (pos := t.rfind(n, 0, at + len(q))) >= 0), default=None)
        if near:
            out.add(near[2])
        at = t.find(q, at + 1)
    return out


def around(text: str, quote: str) -> str:
    """근거 문장이 페이지에 나온 곳마다 앞뒤 글(실행 기록용). 어느 회원 종류 이야기인지 사람이 확인할 수 있게 남긴다."""
    flat, q = re.sub(r"\s+", " ", text), re.sub(r"\s+", " ", quote).strip()
    spots = [m.start() for m in re.finditer(re.escape(q), flat, re.I)][:6] if q else []
    return " ⋯ ".join(flat[max(0, i - 160): i + len(q) + 60] for i in spots) or "(글에서 찾지 못함)"


def settle_status(before: dict, status: str, quote: str, text: str, same_page: bool) -> tuple[str, str]:
    """이전 상태의 근거 문장이 지금 글에도 있으면 이전 판단을 지킨다(읽을 때마다 상태가 오락가락하지 않게).
    다만 '가입 가능'이던 곳의 바뀐 글에 마감·대기 문장이 새로 확인되면 그쪽을 따른다."""
    old, oq = clean_status(before, text)   # 이전 근거 문장이 지금 글에도 있고 지금 규칙에도 맞을 때만
    if oq and (same_page or old != "open" or status not in ("waitlist", "closed")):
        return old, oq
    return status, quote


def _line(f: dict) -> tuple[str, float]:
    return _flat(f.get("label")), f["amount"]


def carry_over(old: list[dict], new: list[dict], text: str, same_page: bool) -> list[dict]:
    """다시 읽을 때 AI 가 빠뜨리거나 다르게 고른 탓에 이미 확인한 요금이 사라지거나 바뀌지 않게 한다.
    - 글이 그대로면: 금액이 그 글에 실제로 있는 이전 값은 그대로 두고, 전에 없던 종류만 더한다.
    - 글이 바뀌었으면: 새로 읽은 값을 쓰고, 빠진 대표 요금은 근거 문장이 새 글에도 남아 있을 때만 이어서 둔다."""
    kept = [f for f in old if f.get("source") == "manual" or amount_in_text(f["amount"], text)]
    base, extra = (kept, new) if same_page else (new, [f for f in old if f["kind"] in WATCH_KINDS and still_there(f, text)])
    have, lines = {f["kind"] for f in base}, {_line(f) for f in base}
    return base + [f for f in extra if f["kind"] != "other" and f["kind"] not in have and _line(f) not in lines]


def remember_last(before: dict, fac: dict) -> None:
    """공식 페이지에서 더는 확인되지 않는 대표 요금은 그냥 지우지 않고 '이전에 확인한 값'(last)으로 날짜와 함께 남긴다.
    화면은 지금 값과 구분해 보여 준다. 다시 확인되면 last 에서 뺀다."""
    now = {f["kind"] for f in fac["fees"]}
    last = {k: v for k, v in (before.get("last") or {}).items() if k not in now}
    for f in before.get("fees", []):
        if f["kind"] in WATCH_KINDS and f["kind"] not in now and f.get("source") != "manual" and before.get("checked"):
            last[f["kind"]] = {"label": f["label"], "amount": f["amount"], "period": f["period"], "date": before["checked"]}
    for k, v in list(last.items()):      # 같은 줄이 지금 페이지에 그대로 있는데 이번에만 '기타'로 고른 것이면 이전 값이 아니다 → 종류를 되돌린다
        twin = next((f for f in fac["fees"] if f["kind"] == "other" and _line(f) == _line(v)), None)
        if twin is not None:
            twin["kind"] = k
            del last[k]
    fac.pop("last", None)
    if last:
        fac["last"] = last


def moved(prev: dict, fac: dict) -> bool:
    """읽는 사이트가 바뀌었는지. 옛 주소에 남은 복사본과 새 공식 페이지의 금액 차이는 요금 변경이 아니다."""
    a, b = ({urlparse(u).netloc.removeprefix("www.") for u in x.get("src") or []} for x in (prev, fac))
    return bool(a and b) and not a & b


def detect_changes(prev: dict, fac: dict, today: str, text: str = "", same_page: bool = False) -> list[dict]:
    """이전에 확인된 값(연회비·입회비 등)과 가입 상태가 바뀌었으면 변경 기록으로. 처음 읽은 값은 변경이 아니다.
    글이 그대로이거나, 이전 금액의 줄이 새 글에도 남아 있으면(AI 가 다른 회원 종류를 대표로 고른 것) 변경으로 적지 않는다."""
    if not prev.get("checked") or same_page or moved(prev, fac):
        return []
    out = []
    old, new = fee_map(prev.get("fees", [])), fee_map(fac.get("fees", []))
    lines = {_line(f) for f in fac.get("fees", [])}
    kept = {f["kind"] for f in prev.get("fees", []) if f["kind"] in WATCH_KINDS and (_line(f) in lines or still_there(f, text))}
    for k in WATCH_KINDS:
        if k in old and k in new and k not in kept and abs(old[k] - new[k]) >= 1:
            out.append({"date": today, "id": fac["id"], "name": fac["name"], "field": k, "old": old[k], "new": new[k]})
    ps, ns = prev.get("status", "unknown"), fac.get("status", "unknown")
    if ps != ns and "unknown" not in (ps, ns) and prev.get("status_quote") and fac.get("status_quote"):   # 양쪽 다 근거 문장이 확인된 때만
        out.append({"date": today, "id": fac["id"], "name": fac["name"], "field": "status", "old": ps, "new": ns})
    return out


OSM_RULE = re.compile(r"^(?:(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?(?:,(?:Mo|Tu|We|Th|Fr|Sa|Su|PH)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?)* )?"
                      r"(?:off|closed|\d{2}:\d{2}-\d{2}:\d{2}(?:,\d{2}:\d{2}-\d{2}:\d{2})*)$")


def valid_osm_hours(v: str, text: str) -> bool:
    """AI 가 만든 opening_hours 가 형식에 맞고, 그 안의 시각이 원문에 실제로 있는지(6:00 ↔ 6am 등 표기 차이 허용) 확인한다."""
    rules = [r.strip() for r in v.split(";") if r.strip()]
    if not rules or not all(OSM_RULE.match(r) for r in rules):
        return False
    low = text.lower()
    for hh, mm in set(re.findall(r"(\d{2}):(\d{2})", v)):
        h, m = int(hh), int(mm)
        if h in (0, 24) and m == 0:
            continue  # 자정은 'midnight' 등으로 적혀 숫자가 없을 수 있다
        h12 = h % 12 or 12
        forms = [f"{h}:{mm}", f"{h}.{mm}", f"{hh}:{mm}", f"{h12}:{mm}", f"{h12}.{mm}"] + ([f"{h12}am", f"{h12} am", f"{h12}pm", f"{h12} pm", f"{h12}a.m", f"{h12}p.m"] if m == 0 else [])
        if not any(f in low for f in forms):
            return False
    return True


def needs_fill(prev: dict, osm_hours: set[str], today: str) -> int:
    """방문 정보를 다시 읽을 우선순위: 2=아직 못 읽음, 1=운영 시간이 없어 30일 만에 재시도, 0=필요 없음."""
    if "details" not in prev:
        return 2
    d = prev.get("details") or {}
    if d.get("hours_osm") or prev["id"] in osm_hours:
        return 0
    tried = prev.get("details_tried") or prev.get("checked") or ""
    if tried and date.fromisoformat(today).toordinal() - date.fromisoformat(tried).toordinal() < FILL_RETRY_DAYS:
        return 0
    return 1


def clean_details(d: dict | None, text: str) -> dict:
    """AI 가 뽑은 방문 정보에서 빈 값을 빼고 길이를 맞춘다. 운영 시간은 원문에 숫자가 실제로 있을 때만 남긴다."""
    out = {}
    for k in DETAIL_KEYS:
        v = str((d or {}).get(k) or "").strip()
        if not v or (k == "booking" and (v not in BOOKING or v == "unknown")):
            continue
        if k in ("parking", "bring", "busy") and not re.search(r"[가-힣]", v):
            continue  # 한국어로 정리되지 않은 원문 문장은 카드에 그대로 싣지 않는다
        if k == "hours":
            nums = re.findall(r"\d{1,2}(?:[:.]\d{2})?", v)
            if not nums or sum(1 for n in nums if n in text) < min(2, len(nums)):
                continue
        if k == "hours_osm" and not valid_osm_hours(v, text):
            continue
        out[k] = v[:80]
    return out


def fee_hints(client: httpx.Client, fac: dict, text: str, used: list[str]) -> str:
    """요금을 못 읽었을 때 사람이 페이지 주소를 고칠 수 있게 남기는 단서: 읽은 주소, 글 속 금액, 홈페이지의 회원·요금 링크."""
    money = [m.strip() for m in re.findall(r"[^\n$]{0,40}\$\s?\d[\d,.]*", text)][:10]
    links = discover_links(fetch_page(client, fac["home"])[1], fac["home"], 30) if fac.get("home") else []
    head = " | 읽은 글 " + re.sub(r"\s+", " ", text)[:1500] if fac.get("kind") == "golf" else ""
    return f"읽은 주소 {used} | 글 속 금액 {money or '없음'} | 홈페이지 링크 {links}{head}"


def fixed_fields(s: dict) -> dict:
    """손으로 적는 목록에서 그대로 옮기는 값. 요금을 다시 읽지 않는 실행에서도 이름·주소·연락처를 고치면 바로 반영된다."""
    return {"name": s["name"], "area": s.get("area", ""), "home": s.get("home") or "",
            "gmaps": "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{s['name']} Auckland"),
            **{k: s[k] for k in ("tel", "mail") if s.get(k)}}


def build(src: dict, manual: dict, old: dict, client: httpx.Client, get_llm, today: str, only: set[str] | None = None,
          seed_hashes: bool = False, refresh_details: bool = False, fill: int = 0, osm_hours: set[str] | None = None,
          force: bool = False) -> dict:
    """get_llm(batches) → AI 클라이언트 또는 None(예산·키 없음). 바뀐 페이지가 있을 때만 호출한다.
    흐름: 페이지 글 받기(AI 없음) → 지문이 이전과 같으면 건너뜀 → 바뀐 시설만 AI 로 읽기."""
    old_by_id = {f["id"]: f for f in old.get("facilities", [])}
    geocache: dict[str, list[float] | None] = dict(old.get("geocache", {}))
    facilities: list[dict] = []
    todo: list[tuple[dict, str, list[str], str]] = []
    prevs: dict[str, dict] = {}
    unchanged = 0
    # --fill N: 방문 정보를 아직 못 읽었거나 운영 시간이 없는 곳 N곳만 다시 읽는다(우선순위 높은 곳부터)
    fill_ids: set[str] = set()
    if fill:
        ranked = sorted(((needs_fill(old_by_id[s["id"]], osm_hours or set(), today), s["id"]) for s in src["facilities"]
                         if s["id"] in old_by_id and not s.get("no_fees") and (s.get("home") or s.get("pages"))
                         and not (manual.get(s["id"]) or {}).get("replace_fees")), reverse=True)
        fill_ids = {i for p, i in ranked[:fill] if p > 0}
        log.info("leisure fill: %d place(s) to (re)read for visit info / hours", len(fill_ids))
        only = fill_ids or {"__none__"}  # 다시 읽을 곳이 없으면 페이지도 받지 않는다(AI 0회)
    for s in src["facilities"]:
        if only and s["id"] not in only:
            if s["id"] in old_by_id:
                facilities.append(merge_manual({**old_by_id[s["id"]], **fixed_fields(s)}, manual))
            continue
        prev = old_by_id.get(s["id"], {})
        prevs[s["id"]] = prev
        geo = s.get("geo") or f"{s['name']}, Auckland"
        if s.get("ll"):           # 좌표를 직접 적은 곳(OSM 등에서 확인한 값)은 조회하지 않는다
            geocache[geo] = list(s["ll"])
        elif s.get("chain"):      # 지점이 여러 곳인 체인은 한 점으로 찍지 않는다 (지도에는 장소 레이어로)
            geocache.setdefault(geo, None)
        elif not geocache.get(geo):  # 못 찾은 곳(null)은 다음 실행에서 다시 시도
            geocache[geo] = locate(client, s)
        prev = without_web(prev) if prev else prev   # 검색으로 채운 값은 읽은 값이 아니다
        prevs[s["id"]] = prev
        fac = {"id": s["id"], "kind": s["kind"], **fixed_fields(s), "ll": geocache.get(geo),
               "fees": prev.get("fees", []), "status": prev.get("status", "unknown"), "season": prev.get("season", ""),
               "note": s.get("note") or prev.get("note", ""), "checked": prev.get("checked", ""), "src": prev.get("src", []),
               "text_hash": prev.get("text_hash", ""), "ages": s.get("ages"), "indoor": s.get("indoor"),
               "free": s.get("free") or None, "chain": s.get("chain") or None, "brand": s.get("brand")}
        for k in ("details", "details_tried", "last", "status_quote", "unread", "says", "tel", "mail"):
            if k in prev and k not in fac:
                fac[k] = prev[k]
        if s.get("season"):
            fac["season"] = s["season"]   # 여름 한정 등 운영 기간 (손으로 적은 값)
        if s.get("note"):
            fac["note"] = s["note"]
        facilities.append(fac)
        if s.get("no_fees") or not (s.get("home") or s.get("pages")):
            continue          # 요금이 없는 곳(걷기 코스 등)과 공식 페이지가 없는 곳은 AI 로 읽지 않는다
        if (manual.get(s["id"]) or {}).get("replace_fees"):
            continue          # 요금을 직접 확인해 적어 둔 곳은 AI 로 읽을 필요가 없다
        contact: dict[str, str] = {}
        text, used = collect_text(client, s, contact)
        for k in ("tel", "mail"):
            if contact.get(k) and not s.get(k):
                fac[k] = contact[k]
        if not text:
            continue
        h = text_hash(text)
        if prev.get("text_hash") == h and prev.get("fees") and not force and not (refresh_details and "details" not in prev) and s["id"] not in fill_ids:
            fac["checked"] = today        # 페이지가 그대로라 이전에 읽은 값이 여전히 유효
            if fac["kind"] == "golf":
                fac["says"] = page_says(fac["fees"], text)
            fac.pop("unread", None)
            unchanged += 1
        elif seed_hashes and prev.get("fees") and not prev.get("text_hash"):
            fac["text_hash"] = h          # 이미 읽어 둔 값의 지문만 기록(AI 없음) — 다음부터 바뀐 페이지만 AI 로
            unchanged += 1
        else:
            todo.append((fac, text, used, h))
    log.info("leisure: %d page(s) unchanged (no AI), %d to read", unchanged, len(todo))
    llm = get_llm(-(-len(todo) // BATCH)) if todo else None
    changes: list[dict] = []
    own_note = {s["id"] for s in src["facilities"] if s.get("note")}   # 손으로 적은 메모는 그대로 둔다
    if llm is not None and todo:
        chunks = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
        results: list[tuple[list, dict]] = []
        for attempt in range(2):  # 실패한 묶음은 잠시 쉬었다 한 번 더
            failed = []
            for n, chunk in enumerate(chunks, 1):
                try:
                    results.append((chunk, extract(llm, [(f, t) for f, t, _, _ in chunk])))
                except Exception as e:  # noqa: BLE001 — 실패하면 이전 값을 그대로 둔다(지문도 안 남겨 다음에 다시 시도)
                    log.warning("leisure AI failed for batch %d (try %d): %s", n, attempt + 1, str(e)[:200])
                    failed.append(chunk)
            if not failed:
                break
            chunks = failed
            time.sleep(90)
        for chunk, rows in results:
            for fac, text, used, h in chunk:
                row = rows.get(fac["id"])
                if row is None:
                    continue
                before = {**fac, "fees": list(fac.get("fees", []))}
                same = bool(before["fees"]) and before.get("text_hash") == h   # 운영 시간 등을 채우려고 같은 글을 다시 읽은 경우
                fees = carry_over(before["fees"], normalize_primary(clean_fees(row.get("fees", []), text), fac["kind"]), text, same)
                fac["details"] = clean_details(row.get("details"), text)   # 빈 dict 라도 남겨 '이미 읽음'을 표시
                fac["details_tried"] = today
                status, squote = clean_status(row, text)
                if row.get("status") in ("closed", "waitlist") or (status == "unknown" and row.get("status") not in (None, "", "unknown")):
                    log.info("leisure: %s 가입 상태 %s → %s “%s” | 앞뒤 글: %s", fac["id"], row["status"], status,
                             str(row.get("status_quote") or "")[:160], around(text, str(row.get("status_quote") or "")))
                fac["status"], fac["status_quote"] = settle_status(before, status, squote, text, same)
                if fac["kind"] == "golf":
                    fac["says"] = page_says(fees, text)
                if before["fees"] and not fees:
                    fac["unread"] = today     # 화면이 지금 값과 구분해 '이전 값'으로 보여 준다
                    log.warning("leisure: %s 바뀐 페이지에서 요금을 하나도 못 읽음 — 이전 값과 이전 확인일을 그대로 둠 (%s)", fac["id"], fee_hints(client, fac, text, used))
                    changes += detect_changes(before, fac, today, text, same)     # 요금은 그대로 두었으니 가입 상태만 견준다
                    continue                  # 확인하지 못했으니 확인일·지문을 새로 찍지 않는다
                fac.pop("unread", None)
                if not fees or (fac["kind"] == "golf" and not any(f["kind"] == "adult" for f in fees)):
                    log.info("leisure: %s 연회비를 찾지 못함 (%s)", fac["id"], fee_hints(client, fac, text, used))
                elif fac["kind"] == "golf" and not any(f["kind"] == "joining" for f in fees) and JOIN_WORDS.search(text):
                    at = JOIN_WORDS.search(text).start()
                    log.info("leisure: %s 입회비 금액을 찾지 못함 “%s”", fac["id"], re.sub(r"\s+", " ", text[max(0, at - 160): at + 240]))
                fac["fees"] = fees
                if fac["id"] not in own_note:
                    fac["note"] = clean_note(str(row.get("note") or ""), text, today)    # 메모도 지금 글에서 다시 쓴다(지난 일정이 계속 남지 않게)
                fac["season"] = before["season"] if same and before["season"] else str(row.get("season", ""))[:60]
                fac["checked"] = today
                fac["src"] = used
                fac["text_hash"] = h      # 요금이 없어도 지문은 남겨, 같은 페이지를 또 AI 로 읽지 않게
                remember_last(before, fac)
                changes += detect_changes(before, fac, today, text, same)
    for f in facilities:  # 이전 실행 값도 같은 규칙으로 정리(여러 번 적용해도 결과가 같다)
        f["fees"] = normalize_primary(f.get("fees", []), f["kind"])
    facilities = [merge_manual(f, manual) for f in facilities]
    for f in facilities:
        if (f.get("web") or {}).get("note") and f["id"] not in own_note:
            f["note"] = ""            # 같은 내용을 두 번 적지 않게, 직접 확인해 적은 메모만 보여 준다
    facilities = [f for f in facilities if not f.get("hide")]
    cutoff = date.fromisoformat(today).toordinal() - 400
    history = [c for c in old.get("changes", []) if date.fromisoformat(c["date"]).toordinal() >= cutoff] + changes
    return {"updated_at": today, "source": "각 시설 공식 사이트(바뀐 페이지만 AI로 요금표 추출 후 금액 검증), 좌표 OpenStreetMap",
            "facilities": facilities, "changes": history[-80:], "new_changes": changes, "geocache": geocache}


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def describe_change(c: dict) -> str:
    if c["field"] == "status":
        names = {"open": "가입 가능", "waitlist": "대기 명단", "closed": "신규 마감"}
        return f"{c['name']}: 가입 상태 {names.get(c['old'], c['old'])} → {names.get(c['new'], c['new'])}"
    label = {"adult": "성인 연회비", "couple": "커플 연회비", "family": "가족 연회비", "joining": "입회비", "joining_family": "가족 입회비", "greenfee18": "방문자 18홀"}.get(c["field"], c["field"])
    return f"{c['name']}: {label} ${c['old']:,.0f} → ${c['new']:,.0f}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--ignore-cap", action="store_true", help="AI 공용 예산 무시")
    ap.add_argument("--seed-hashes", action="store_true", help="이미 읽어 둔 값의 페이지 지문만 기록(AI 없음)")
    ap.add_argument("--fill", type=int, default=0, help="방문 정보·운영 시간이 빈 시설 N곳만 다시 읽기(매일 소량 자동 재시도)")
    ap.add_argument("--force", action="store_true", help="페이지가 그대로여도 AI 로 다시 읽는다(--only 와 함께). 확인해 둔 값은 지우지 않고 빠진 종류만 더한다")
    ap.add_argument("--details", action="store_true", help="방문 정보(예약·주차·준비물·운영 시간)를 아직 안 읽은 시설을 한 번 더 AI 로 읽는다")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "trafilatura"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    cfg = load_config()
    src, manual, old = load_json(SRC, {"facilities": []}), load_json(MANUAL, {}), load_json(OUT, {})
    manual = {k: v for k, v in manual.items() if not k.startswith("_")}
    only = set(filter(None, args.only.split(","))) or None
    today = date.today().isoformat()
    state: dict = {"llm": None}

    def get_llm(batches: int):
        """바뀐 페이지가 있을 때만 AI 를 준비한다. 예산이 모자라면 None(다음 실행에서 이어서)."""
        if args.no_ai or batches <= 0:
            return None
        try:
            from budget import allowance, describe, nz_today
            from llm import make_llm
            from usage import used_today

            data_dir = ROOT / cfg["output"]["data_dir"]
            day = nz_today()
            left, info = allowance("daily-brief", used_today(data_dir, day), int(cfg["llm"].get("guaranteed", 7)), day)
            log.info("%s", describe("daily-brief", left, info))
            # 데일리 브리프 몫 보호: 오늘 브리핑이 아직 정상으로 나오지 않았으면 레저는 AI 를 쓰지 않는다 (--ignore-cap 은 예외)
            brief = load_json(data_dir / f"{day}.json", None)
            if not args.ignore_cap and (not brief or (brief.get("meta") or {}).get("degraded")):
                log.warning("오늘(%s) 브리핑이 아직 정상 생성 전이라 레저 AI 읽기를 미룹니다 (브리핑 몫 보호)", day)
                return None
            if left < batches and not args.ignore_cap:
                log.warning("AI 예산 부족(남은 %d회, 필요 %d회) — 바뀐 페이지 읽기는 다음 실행으로 미룸 (--ignore-cap 으로 무시)", left, batches)
                return None
            state["llm"] = make_llm(cfg)
            state["llm"].max_requests = batches * 2  # 실패한 묶음 재시도 여유
            # 브리프용 실행 제한(15분)을 그대로 쓰면 묶음이 많은 날 몇 개만 읽고 멈춘다 → 레저는 따로 40분
            if hasattr(state["llm"], "deadline"):
                state["llm"].deadline = float(cfg.get("leisure", {}).get("run_deadline_seconds", 2400))
            return state["llm"]
        except Exception as e:  # noqa: BLE001
            log.warning("AI 를 쓸 수 없어 바뀐 페이지 읽기를 건너뜁니다: %s", e)
            return None

    ua = cfg["fetch"]["user_agent"]
    with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": ua}) as client:
        osm = load_json(OUT.parent / "leisure-osm.json", {}).get("facilities", {})
        osm_hours = {k for k, v in osm.items() if isinstance(v, dict) and v.get("hours")}
        out = build(src, manual, old, client, get_llm, today, only, args.seed_hashes, args.details, args.fill, osm_hours, args.force)
    new_changes = out.pop("new_changes", [])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    priced = sum(1 for f in out["facilities"] if f["fees"])
    log.info("leisure: %d facilities, %d with fees, %d located, %d change(s)", len(out["facilities"]), priced,
             sum(1 for f in out["facilities"] if f["ll"]), len(new_changes))
    llm = state["llm"]
    if llm is not None and llm.requests:
        from budget import nz_today
        from usage import record

        record(ROOT / cfg["output"]["data_dir"], nz_today(), llm.requests, cfg, kind="side")
    if new_changes:
        try:
            from notify import notify_text

            notify_text("레저 요금·가입 상태 변경", "\n".join(["🏌️ 레저 변경"] + [f"- {describe_change(c)}" for c in new_changes] + [cfg["output"]["app_url"]]), cfg)
        except Exception as e:  # noqa: BLE001
            log.warning("leisure notify failed: %s", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
