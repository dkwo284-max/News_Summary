"""선별: 섹션별 중요도(1~10)와 4축 점수를 매기고, 탭 묶음마다 지면을 구성한다.

1) 후보 모으기(AI 없음): 피드별 몫 + 최신순 (키워드 가산 없음, 스포츠·연예만 뒤로)
2) AI 채점: 한국·뉴질랜드를 따로 1회씩. 출력은 짧은 키로 압축하고, 넘치면(MAX_TOKENS) 반으로 나눠 다시 보낸다.
   중요도 s(1~10) + 4축 a=[관련, 범위, 새로움, 쓸모](각 0~3) → 정렬 점수 priority(0~100).
   이슈 묶기(같은 사건·후속 기사)도 같은 호출의 same_as 로 처리한다(llm.regroup_call 로 별도 호출을 되살릴 수 있음).
3) 지면 구성(AI 없음): 탭 묶음마다 한 번에 고른다 — priority − 비슷한 기사 감점 + 아직 안 다룬 생활 주제 가산,
   출처·사건사고·날씨 상한, 섹션 최소 칸은 기준 점수를 넘을 때만.
AI 가 없거나(--no-llm) 실패하면 규칙(출처 수·최신·생활 주제 키워드, 사건·재난 가산 없음)으로 채점한다.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from collections import Counter, defaultdict
from datetime import datetime, timezone

from common import ROOT, Article, Source, log
from dedupe import dedupe

FAILED = False  # 이번 실행에서 AI 선별이 실패해 휴리스틱으로 대체된 묶음이 있었는지 (main.py 가 degraded 판단에 사용)
MIN_SCORE = 3  # 이 점수 미만(스포츠 결과·가십 등)은 자리가 남아도 싣지 않음

# 선별 응답은 기사 수(400건 안팎)만큼 길어서, 키를 한 글자로 줄이고 참/거짓 4개는 글자 묶음(f)으로 합쳐 출력 토큰을 절반 아래로 줄인다.
# (예전 형식은 기사당 약 100토큰 → 460건이 넘으면 48,000토큰 한도를 넘겨 선별 전체가 규칙으로 대체됐다.)
AKL_TOPIC_CODES = ("none", "health", "education", "safety", "property", "local", "life")


def _rank_schema(region: str) -> dict:
    props: dict = {
        "i": {"type": "string"},                                   # 기사 id (목록 줄 맨 앞)
        "s": {"type": "integer"},                                  # 중요도 1~10
        "a": {"type": "array", "items": {"type": "integer"}},      # 4축 [관련, 범위, 새로움, 쓸모] 각 0~3
        "d": {"type": "string"},                                   # same_as: 같은 이슈 대표 기사 id, 없으면 ""
        "f": {"type": "string"},                                   # 표시 글자 묶음 (i·a·j·w)
        "c": {"type": "string", "enum": list(CATEGORIES if region == "nz" else KR_CATEGORIES)},
        "k": {"type": "string", "enum": list(KINDS)},
        "o": {"type": "string", "enum": list(TONES)},
    }
    if region == "nz":
        props["t"] = {"type": "string", "enum": list(AKL_TOPIC_CODES)}
        props["x"] = {"type": "integer"}                           # 이민 레이더 0~10
    return {
        "type": "object",
        "properties": {"r": {"type": "array", "items": {
            "type": "object", "properties": props, "required": list(props), "additionalProperties": False}}},
        "required": ["r"],
        "additionalProperties": False,
    }


def _rows(out: dict) -> list[dict]:
    """AI 응답 → 예전 키 이름의 행 목록. 압축 형식(r: i·s·a·d·f·c·t·k·o·x)과 예전 형식(scores: id·score…)을 모두 받는다."""
    if isinstance(out.get("scores"), list):
        return [r for r in out["scores"] if isinstance(r, dict)]
    rows = []
    for r in out.get("r") or []:
        if not isinstance(r, dict) or "i" not in r:
            continue
        flags = str(r.get("f") or "").lower()
        topic = str(r.get("t") or "").lower()
        rows.append({
            "id": str(r["i"]).strip(), "score": r.get("s", 0), "axes": r.get("a") or [],
            "same_as": str(r.get("d") or "").strip(), "immigration": "i" in flags, "auckland": "a" in flags,
            "junk": "j" in flags, "nz_related": "w" not in flags, "category": r.get("c", ""),
            "akl_topic": "" if topic == "none" else topic, "kind": r.get("k", ""), "tone": r.get("o", ""),
            "radar": r.get("x", 0),
        })
    return rows


KR_CRITERIA = """한국 독자 기준으로 중요도를 매기세요.
- 높음: 전국적 영향, 다수 언론이 보도한 사건, 정책·제도 변화, 경제 지표·시장 급변, 대형 사고·재난
- 낮음: 단순 홍보·행사 안내, 지역 단신, 같은 내용의 반복 기사, 칼럼·사설, 낚시성 제목
- 해외(국제) 기사: 전쟁·외교·주요국 선거·무역·세계 금리처럼 한국·뉴질랜드에도 파급이 큰 것은 6~9점, 해외 단순 사건사고·가십은 1~3점.
- 기술·과학 기사: AI·반도체·빅테크·우주·의학 연구의 큰 진전, 기술 규제·정책은 6~9점, 신제품 홍보·게임·단순 리뷰·코인 시세는 1~3점."""

KR_CATEGORY_RULE = """- category: [KR] 기사 분류 — "politics"(정치: 국회·정당·대통령실·선거·한국 정부의 외교·안보), "economy"(경제: 금리·물가·증시·기업·고용),
  "realestate"(부동산: 집값·아파트값·전월세·분양·청약·부동산 대책·주택담보대출 규제·주택 공급·재건축·부동산 세금),
  "society"(사회: 사건사고·법원·교육·복지·날씨·노동), "entertainment"(연예·방송·스포츠 스타), "world"(국제: 외국 정부·전쟁·해외 경제·해외 사건),
  "tech"(기술·과학: AI·반도체·IT 기업·통신·우주·의학 연구). 실린 피드와 상관없이 내용으로 정하세요.
  한국 주택·부동산 시장이 기사의 중심이면 금리·세금 이야기가 섞여도 "realestate"."""

KIND_RULE = """- kind: 기사 성격 — "incident"(범죄·사고·화재·실종·재난 피해 같은 사건사고 단건), "weather"(날씨·기상 특보·폭염·호우 예보), 그 외 "other".
  치안 대책·범죄 통계 추세·재난 대응 정책은 "other".
  "weather" 는 기상 예보·특보·경보(MetService 경보·주의보, 폭염·호우·강풍 예보) 기사만. 홍수·산사태로 도로가 끊기는 등
  실제 피해 보도는 "incident". 경제 전망(forecast)·'위기를 견디다(weather)' 같은 비유는 "other"."""

TONE_RULE = """- tone: 독자가 읽고 느낄 기사 논조 —
  "positive"(좋은 소식: 새 시설·도로·노선 개장·개통, 새 일자리·투자, 수상·성과·기록, 구조 성공·회복, 지원·혜택 확대,
  생활비·금리 하락, 지역 행사·축제, 공동체·학교·주민의 선행과 성취),
  "negative"(나쁜 소식: 범죄·사고·사망·화재·재난 피해, 감원·폐업·파산, 추문·소송·파업, 경보·위험, 가격·요금 인상, 대기·적체 악화),
  그 외 발표·일정·분석·논쟁은 "neutral". 확신이 없으면 "neutral"."""


def _nz_criteria(cfg: dict) -> str:
    w = cfg["weights"]
    high = "\n".join(f"  - {t['topic']}: {', '.join(t['keywords'][:8])}" for t in w["high"] if t.get("boost", True))
    calm = [t["topic"] for t in w["high"] if not t.get("boost", True)]
    low = "\n".join(f"  - {t['topic']}: {', '.join(t['keywords'][:6])}" for t in w["low"])
    calm_rule = (f"\n- {'·'.join(calm)}: 단건 사건·사고는 4~5점. 치안 추세·경찰 대책, 대피·휴교·도로 통제·전국 경보처럼"
                 f"\n  생활에 직접 영향이 있는 재난만 6~8점 (자극적인 사건이라고 점수를 올리지 마세요).") if calm else ""
    return f"""뉴질랜드 이민을 준비하는 한국인 관점에서 중요도를 매기세요.
- 가중치 높음 (7~10점 후보):
{high}{calm_rule}
- 가중치 낮음 (1~3점):
{low}
- 그 외 일반 뉴스는 사회적 파급력에 따라 4~6점.
- 모금 호소·개인 투병기처럼 독자 생활과 무관한 개인 이야기, 뉴질랜드와 직접 관련 없는 해외 뉴스는 1~3점.
- 지역 공동체·학교·주민의 성과(수상·개장·개통·자원봉사·구조 성공·지역 행사)처럼 뉴질랜드·오클랜드 생활에
  반가운 소식은 4~6점 (사회적 파급이 작아도 싣는다).
- 교육 기사는 초등·중간학교(primary/intermediate) 관련(교육과정·교사·학교 급식·학군·안전·학부모 안내)을 7~9점,
  대학·유학생·특정 고등학교 개별 소식은 3~5점으로.
- 오클랜드에 사는 초등학생 자녀 가족에게 실용적인 오클랜드 소식(병원·GP·응급실 대기, 학교·학군, 동네 치안·범죄 추세,
  집값·렌트·주택 공급)은 5~8점. 동네 범죄 단건 사건은 4~5점, 지역 치안 추세·경찰 대책은 6~8점."""


AUCKLAND_RULE = """- auckland: 오클랜드 지역 소식이면 true — 오클랜드 시의회·교통(AT)·지역 개발, 오클랜드 안에서 일어난 사건사고,
  오클랜드 병원·학교, 오클랜드 날씨·재해 등. 정부 정책·전국 경제·전국 통계처럼 나라 전체에 해당하는 소식은
  오클랜드가 언급돼도 false. 다른 지역(웰링턴, 크라이스트처치 등) 소식도 false."""


JUNK_RULE = """- junk: 다음이면 true (해당 기사는 싣지 않음) — 모금 호소(Givealittle 등)·개인 투병기, 부동산 매물·분양·집 구경 소개,
  광고·협찬·할인/이벤트 홍보, 상품 추천·쇼핑 정보. 사회 문제(병원 인력난, 주거비 등)를 다룬 보도는 개인 사례가 나와도 false.
  지역 공동체·학교·주민의 성과와 선행, 새 시설 개장, 구조·회복 소식처럼 독자가 반길 지역 소식도 false."""


def _radar_rule(cfg: dict) -> str:
    profile = cfg.get("profile", {}).get("summary", "")
    return f"""- radar: 아래 독자에게 '이민 레이더'로 알려줄 가치(0~10 정수). 이민·비자와 무관하면 0.
  독자: {profile}
  기준: 독자의 다음 단계(졸업 후 취업비자, 취업비자, 영주권, 시민권)에 직접 영향을 주는 정책 변경·처리 지연·수수료·
  규정 해석은 8~10, 관련 통계·고용시장은 5~7, 신규 학생비자·관광비자·계절근로·타국 이민정책은 0~3.
  총선 정당별 이민·취업비자·영주권 공약, 연정 협상·새 정부의 이민 정책 방향은 7~9 (독자의 다음 단계에 영향).
  이민자가 등장할 뿐 이민 제도와 무관한 기사(범죄·재판·사고, 개인 사연·오피니언, 집값·치안·일반 정치·선거 결과)는 0~2.
  개별 이민 사건(추방 결정·난민 신청 악용·이민 법무사 비위)은 제도 변화가 아니므로 3~5."""


CATEGORY_RULE = """- category: 뉴질랜드 기사 분류 — "education"(교육: 초등·중간학교(primary/intermediate) 정책·교사·교육과정·학교 급식·
  학군·ERO·유아교육. 대학·유학생 기사도 education 이지만 중요도는 낮게), "politics"(정치: 총선·정당·국회·장관·연정·여론조사),
  "economy"(경제: 금리·물가·집값·고용·임금·기업·환율·세금·예산), "society"(그 외 사회: 사건사고·의료·날씨·교통·복지 등)."""


AKL_TOPIC_RULE = """- akl_topic: auckland 이 true 인 기사의 주제 — "health"(의료: 오클랜드 병원·GP·응급실·의료 인력·대기·감염병),
  "education"(교육: 오클랜드 초등·중간학교·학군(school zone)·학교 안전·유치원. 대학 소식도 education),
  "safety"(치안: 범죄·경찰·강도·램레이드·폭행·화재·큰 교통사고·실종 등 사건사고),
  "property"(부동산: 집값·렌트·주택 공급·재개발·용도지역(Unitary Plan)·건축 허가·임대 규정),
  "local"(동네: 시의회·지역 위원회(local board) 결정, Auckland Transport 교통 변경·도로 공사·노선 조정, 행사·축제·공연·전시·도서관,
  한인·이민자 커뮤니티 소식),
  "life"(그 외 생활: 물가·날씨·상권·환경·일반 사회 등). 스포츠 경기·구단 소식은 health·education 이 아니라 life.
  auckland 가 false 면 빈 문자열 ""."""


NZ_RELATED_RULE = """- nz_related: 뉴질랜드 안의 일이거나 뉴질랜드 정부·주민에게 직접 영향이 있으면 true.
  호주·피지·미국 등 다른 나라의 학교·사건·정책 소식이면 false (해당 기사는 싣지 않음)."""


AXES_RULE = """- 4축(a): [관련, 범위, 새로움, 쓸모] 네 정수, 각 0~3. 중요도(s)와 따로 매기세요.
  관련 = {reader}의 생활·돈·비자·자녀 교육·안전과 얼마나 직접 이어지나 (0 무관, 1 간접, 2 관련, 3 직접 영향)
  범위 = 영향받는 사람 규모 (0 개인·단건, 1 한 동네·한 기관, 2 한 도시·한 업계, 3 전국·국제)
  새로움 = 새 결정·발표·수치·사건인가 (0 재탕·반복 보도, 1 조금 새로움, 2 새 소식, 3 처음 나온 큰 변화)
  쓸모 = 독자가 알면 할 수 있는 일이 있나 (0 없음, 1 참고, 2 일정·신청·대비에 도움, 3 마감·시행일·바로 행동 필요)"""

SAME_AS_RULE = """- same_as: 목록의 다른 항목과 같은 사건이거나 같은 이슈의 후속·관련 기사이면(예: 같은 병원 인력난을 다룬 여러 기사,
  같은 기상 악화의 지역별 피해, 같은 비자 정책을 다룬 국내외 보도, 같은 인물의 사연, 같은 사건의 추적·체포·기소·재판 단계처럼
  장소·인물이 같은 사건사고 보도) 그 묶음에서 가장 대표적인 기사의 id,
  아니면 빈 문자열 "". 대표 기사 자신은 "". 한 묶음의 모든 기사는 같은 대표 id 를 가리키게 하세요(묶음이 둘로 갈라지지 않게).
  중요도가 높아 상위에 오를 만한 기사끼리는 특히 빠짐없이 묶으세요."""

KEYS_RULE = {
    "nz": """출력: r 배열에 목록의 기사마다 정확히 한 항목. 키는 짧게 줄인 이름입니다 —
i=id(줄 맨 앞 문자열 그대로), s=중요도(1~10), a=4축, d=same_as(대표 기사 id, 없으면 ""), c=category,
t=akl_topic(오클랜드 소식이 아니면 "none"), k=kind, o=tone, x=radar(0~10),
f=표시 글자를 이어 붙인 문자열(해당 없으면 ""): "i"=immigration 이 true, "a"=auckland 가 true, "j"=junk 가 true, "w"=nz_related 가 false.""",
    "kr": """출력: r 배열에 목록의 기사마다 정확히 한 항목. 키는 짧게 줄인 이름입니다 —
i=id(줄 맨 앞 문자열 그대로), s=중요도(1~10), a=4축, d=same_as(대표 기사 id, 없으면 ""), c=category, k=kind, o=tone,
f=표시 글자(해당 없으면 ""): "j"=junk 가 true.""",
}


def _system_prompt(cfg: dict, region: str) -> str:
    """지역별 선별 프롬프트 (한국·뉴질랜드를 따로 1회씩 보낸다 — 한쪽이 실패해도 다른 쪽은 AI 선별)."""
    nz = region == "nz"
    reader = "뉴질랜드 오클랜드로 이주를 준비하는 한국인 가족(초등학생 자녀)" if nz else "한국 독자"
    rules = [
        _nz_criteria(cfg) if nz else KR_CRITERIA,
        AXES_RULE.format(reader=reader),
        "- immigration: 비자·이민·영주권·시민권·이민 정책/통계와 직접 관련 있으면 true." if nz else "",
        AUCKLAND_RULE if nz else "",
        JUNK_RULE,
        _radar_rule(cfg) if nz else "",
        CATEGORY_RULE if nz else KR_CATEGORY_RULE,
        AKL_TOPIC_RULE if nz else "",
        NZ_RELATED_RULE if nz else "",
        KIND_RULE,
        TONE_RULE,
        SAME_AS_RULE,
    ]
    body = "\n".join(r for r in rules if r)
    return f"""당신은 뉴스 편집자입니다. 기사 목록(줄마다 'id | 출처 | 제목 — 설명')의 각 기사에 1~10 정수 중요도와 4축 점수를 매기고 분류합니다.
{body}
{KEYS_RULE[region]}
목록의 모든 id 에 대해 정확히 한 번씩 반환하세요."""


def _line(a: Article) -> str:
    desc = f" — {a.description[:160]}" if a.description else ""
    n = len(a.sources)
    return f"{a.id} | {a.source}{f' 외 {n-1}곳' if n > 1 else ''} | {a.title}{desc}"


# ── 휴리스틱 ────────────────────────────────────────────────

_APOS = str.maketrans({"’": "'", "‘": "'", "ʼ": "'", "`": "'", "´": "'"})


def _kw_hits(text: str, keywords: list[str]) -> int:
    """단어 단위로 맞는 키워드 수. 둥근 따옴표(Hawke’s Bay)도 곧은 따옴표 키워드(Hawke's Bay)와 맞춘다."""
    text = text.translate(_APOS).lower()
    return sum(1 for k in keywords if re.search(r"(?<![a-z])" + re.escape(str(k).translate(_APOS).lower()) + r"(?![a-z])", text))


def heuristic_score(a: Article, cfg: dict, region: str, now: datetime) -> tuple[int, bool]:
    text = f"{a.title} {a.description}"
    score = 4.0 + min(len(a.sources) - 1, 3)  # 여러 곳이 보도하면 가산
    if a.published:
        age_h = (now - a.published).total_seconds() / 3600
        score += 1 if age_h < 12 else 0
    immigration = False
    if region == "nz":
        for i, topic in enumerate(cfg["weights"]["high"]):
            hits = _kw_hits(text, topic["keywords"])
            if hits:
                if topic.get("boost", True):   # 치안·기상재해(boost: false)는 가산하지 않는다 — 규칙 선별이 사건·재난 기사로 쏠리지 않게
                    score += 2 + min(hits, 2)
                if i == 0:
                    immigration = True
        for topic in cfg["weights"]["low"]:
            if _kw_hits(text, topic["keywords"]):
                score -= 3
    return max(1, min(10, round(score))), immigration


def radar_gate(a: Article, cfg: dict) -> bool:
    """이민 레이더 관문: INZ 공식 기사이거나, 제목·설명에 이민 제도 낱말(profile.radar_gate)이 있어야 통과.
    관문 목록이 없으면 모두 통과(예전 동작)."""
    gate = cfg.get("profile", {}).get("radar_gate")
    if not gate or a.source == "Immigration New Zealand" or "immigration.govt.nz" in (a.publisher_domain or a.url or ""):
        return True
    return _kw_hits(f"{a.title} {a.description}", gate) > 0


def _marker_hits(text: str, words: list[str]) -> bool:
    """지명·인물 단서 맞추기: 대문자 약어(US·UK·EU·ICE·NZ)는 대소문자 구분, 나머지는 _kw_hits 와 같은 단어 단위
    (한국어·중국어는 부분 문자열)."""
    for w in words:
        w = str(w)
        if re.fullmatch(r"[A-Z][A-Z.]*", w):
            if re.search(r"(?<![A-Za-z])" + re.escape(w) + r"(?![A-Za-z])", text):
                return True
        elif _kw_hits(text, [w]):
            return True
    return False


WORLD_PATH = re.compile(r"/(world|world-news|international)(/|-)", re.I)
# 뉴질랜드·오클랜드 탭에서는 RNZ 태평양 데스크(/news/pacific/) 기사도 해외로 본다 (통가·피지 소식). 뉴질랜드 단서가 있으면 유지.
NZ_TAB_FOREIGN_PATH = re.compile(r"/(world|world-news|international|pacific)(/|-)", re.I)


def foreign_story(a: Article, cfg: dict) -> bool:
    """뉴질랜드와 무관한 해외 기사인지 (이민 레이더 전용).
    - 제목에 해외 지명·인물(profile.radar_foreign_markers)이 있고 뉴질랜드 단서(radar_nz_markers)가 없거나
    - 제목에 단서가 전혀 없고 설명에만 해외 단서가 있으며 뉴질랜드 단서가 없거나
    - 언론사 세계면 주소(/world/, /world-news/)인데 제목에 뉴질랜드 단서가 없으면 True."""
    prof = cfg.get("profile", {})
    nz, fx = prof.get("radar_nz_markers") or [], prof.get("radar_foreign_markers") or []
    if not fx or a.source == "Immigration New Zealand":
        return False
    title, desc = a.title or "", a.description or ""
    nz_title = _marker_hits(title, nz)
    if nz_title:
        return False
    if _marker_hits(title, fx):
        return True
    if WORLD_PATH.search(a.url or ""):
        return True
    return bool(desc) and _marker_hits(desc, fx) and not _marker_hits(desc, nz)


def foreign_news(a: Article, cfg: dict) -> bool:
    """뉴질랜드·오클랜드 탭용 해외 기사 판별 (예: 'Sydney man charged…', 'Congo schools run Ebola checks…', 'Nvidia cuts…').
    AI 선별이 실패한 날(규칙 선별)에도 걸러지도록 채점 전에 적용한다. foreign_places 에는 나라·도시, 일부 국적 낱말
    (Canadian·American 등), 해외 정치인·글로벌 기업 이름이 들어 있다.
    제목에 해외 지명(foreign_places)이 있거나 언론사 세계면 주소(/world/)인데, 제목·설명 어디에도 뉴질랜드 단서
    (profile.radar_nz_markers + 지역·오클랜드 지명)가 없으면 True. 'Australian'·'British' 같은 국적 낱말은 보지 않는다
    ('Australian charged after … seized in Auckland', 'British backpacker missing in Tongariro' 는 뉴질랜드 소식)."""
    places = cfg.get("foreign_places") or []
    if not places:
        return False
    nz = [*(cfg.get("profile", {}).get("radar_nz_markers") or []), *cfg.get("other_region_keywords", []), *cfg.get("auckland_keywords", [])]
    title, desc = a.title or "", a.description or ""
    if _marker_hits(title, nz) or (desc and _marker_hits(desc, nz)):
        return False
    return _marker_hits(title, places) or bool(NZ_TAB_FOREIGN_PATH.search(a.url or ""))


def heuristic_radar(a: Article, cfg: dict) -> int:
    """AI 없이: 독자 프로필 키워드로 이민 레이더 관련도(0~10). 관문을 못 넘으면 0 —
    이민 전용 피드(커뮤니티 매체)에 섞여 온 집값·치안 기사가 기본 5점으로 레이더에 오르지 않게."""
    prof = cfg.get("profile", {})
    text = f"{a.title} {a.description}"
    if not radar_gate(a, cfg) or foreign_story(a, cfg):
        return 0
    # AI 판단이 없을 때는 제목에 이민 제도 낱말이 있어야 한다 (설명에만 'migration'·'immigrant'가 스친
    # 집값·대마초·직장 내 성추행 기사가 이민 전용 피드 기본 5점으로 레이더에 오르던 문제)
    if not radar_gate(replace(a, description=""), cfg):
        return 0
    high = _kw_hits(text, prof.get("radar_high", []))
    low = _kw_hits(text, prof.get("radar_low", []))
    if high:
        return min(10, 7 + high) - (2 if low else 0)
    if low:
        return 2
    return 5 if a.is_immigration or a.section == "nz_immigration" else 0


def cap_radar(a: Article, cfg: dict, score: int) -> int:
    """AI 가 관심 밖 주제(신규 학생비자·관광비자·행사 안내 등)를 높게 매겨도, 제목에 radar_low 키워드만 있고
    radar_high 키워드가 없으면 3점 이하로 제한한다."""
    prof = cfg.get("profile", {})
    if foreign_story(a, cfg):
        return 0               # 해외 기사(독일 정치·뉴욕 사건 등)는 AI 가 높게 매겨도 레이더에 싣지 않음
    if not radar_gate(a, cfg):
        return min(score, 2)   # 이민 제도 낱말이 없으면 AI 가 높게 매겨도 레이더에 싣지 않음
    if _kw_hits(a.title, prof.get("radar_low", [])) and not _kw_hits(a.title, prof.get("radar_high", [])):
        return min(score, 3)
    return score


def excluded_reason(a: Article, cfg: dict) -> str | None:
    """config 의 exclude 목록(제목 키워드·출처)에 걸리면 이유를 돌려준다."""
    ex = cfg.get("exclude", {})
    if a.source in set(ex.get("sources", [])):
        return f"source:{a.source}"
    title = a.title.lower()
    for k in ex.get("title_keywords", []):
        kl = k.lower()
        if re.fullmatch(r"[a-z0-9 \-']+", kl):  # 영어는 단어 단위
            if re.search(r"(?<![a-z0-9])" + re.escape(kl) + r"(?![a-z0-9])", title):
                return f"keyword:{k}"
        elif kl in title:
            return f"keyword:{k}"
    return None


def is_nz_source(a: Article, cfg: dict) -> bool:
    """뉴질랜드 언론·기관 기사인지: 도메인이 .nz 로 끝나거나 nz_sources.extra_domains 에 있으면 True."""
    rule = cfg.get("nz_sources", {})
    if a.feed_id and a.feed_id in {f["id"] for f in cfg.get("feeds", []) if f.get("nz_source")}:
        return True  # 이민 자문사·법무법인 전용 피드 (해외 도메인이지만 피드 자체가 뉴질랜드 글만 걸러 받음)
    d = a.publisher_domain.lower()
    if not d:
        return False  # 출처 도메인을 알 수 없으면 제외 (해외 재가공 기사 방지)
    if any(d == s.lstrip(".") or d.endswith(s) for s in rule.get("domain_suffixes", [".nz"])):
        return True
    return any(d == x or d.endswith("." + x) for x in rule.get("extra_domains", []))


def apply_exclusions(articles: list[Article], cfg: dict) -> list[Article]:
    kept, dropped, foreign = [], [], []
    nz_sections = {k for k, s in cfg["sections"].items() if s["region"] == "nz"}
    for a in articles:
        if a.pinned:
            kept.append(a)     # 이민성 공식 발표는 제목 낱말로 빼지 않는다
            continue
        if a.section in nz_sections and cfg.get("nz_sources", {}).get("enabled", True) and not is_nz_source(a, cfg):
            foreign.append(a)  # 뉴질랜드 탭·오클랜드·이민 레이더는 뉴질랜드 언론사 기사만
            continue
        (dropped if excluded_reason(a, cfg) else kept).append(a)
    if foreign:
        doms = sorted({a.publisher_domain or "?" for a in foreign})
        log.info("excluded %d non-NZ-source article(s) from NZ sections (%s)", len(foreign), ", ".join(doms[:12]))
    if dropped:
        log.info("excluded %d article(s) by keyword/source (e.g. %s)", len(dropped), "; ".join(d.title[:40] for d in dropped[:3]))
    return kept


CATEGORIES = ("society", "education", "economy", "politics")


def heuristic_category(a: Article, cfg: dict) -> str:
    """AI 없이: nz_categories 키워드로 분류 (교육 → 정치 → 경제 순으로 먼저 맞는 것, 없으면 사회)."""
    cats = cfg.get("nz_categories", {})
    for cat in ("education", "politics", "economy"):
        if _kw_hits(a.title, cats.get(cat, [])):
            return cat
    return "society"


KR_CATEGORIES = ("politics", "economy", "realestate", "society", "entertainment", "world", "tech")
KINDS = ("incident", "weather", "other")
INCIDENT_KW = ["crash", "killed", "dies", "died", "dead", "death", "police", "arrested", "charged", "stabbing", "shooting", "fire",
               "missing", "assault", "robbery", "burglary", "homicide", "murder", "ram raid", "injured", "collision",
               "사고", "숨져", "숨진", "사망", "체포", "구속", "화재", "실종", "살인", "흉기", "폭행", "추락", "부상"]
# 날씨 기사는 뉴스 목록 대신 날씨 카드로 가므로, 'weather the storm'·'economic forecast' 같은 비유에 걸리지 않게 좁게 잡는다
WEATHER_KW = ["MetService", "heavy rain", "heatwave", "heat wave", "thunderstorm", "thunderstorms", "snowfall", "heavy snow", "snow",
              "gale", "gales", "tornado", "weather warning", "weather warnings", "rain warning", "rain warnings", "wind warning",
              "wind warnings", "rain watch", "wind watch", "thunderstorm watch", "orange warning", "red warning", "weather forecast",
              "weather watch", "weather alert", "weather alerts",
              "날씨", "호우", "폭염", "한파", "폭설", "태풍", "특보", "강풍", "무더위"]
WEATHER_HEAD = re.compile(r"^\s*weather\b", re.I)   # 'Weather: Orange wind and rain warnings…', 'Weather live: …'


def heuristic_kind(a: Article) -> str:
    if WEATHER_HEAD.match(a.title or "") or _kw_hits(a.title, WEATHER_KW) or any(k in a.title for k in WEATHER_KW if not k.isascii()):
        return "weather"
    if _kw_hits(a.title, INCIDENT_KW) or any(k in a.title for k in INCIDENT_KW if not k.isascii()):
        return "incident"
    return "other"


TONES = ("positive", "neutral", "negative")
POSITIVE_KW = ["opens", "opened", "opening", "reopens", "reopened", "launches", "launched", "unveils", "unveiled", "celebrates",
               "celebration", "festival", "award", "awards", "awarded", "wins", "winner", "winners", "champion", "champions", "medal",
               "record-breaking", "success", "successful", "rescued", "reunited", "recovery", "recovers", "boost", "boosts", "new jobs",
               "upgrade", "upgraded", "milestone", "volunteers", "donates", "donated", "scholarship", "breakthrough", "cheaper",
               "price drop", "prices fall", "rate cut", "rates cut", "welcomes", "welcomed", "thriving", "first-ever", "hero", "heroes",
               "kindness", "honoured", "honored", "praised", "makes history", "free entry",
               "개장", "개통", "개관", "수상", "우승", "구조돼", "회복", "지원 확대", "인하", "축제", "선정", "흑자", "호조"]
NEGATIVE_KW = ["cuts", "job cuts", "job losses", "layoffs", "redundancies", "redundancy", "closure", "closes", "shut", "shuts",
               "collapse", "collapses", "liquidation", "receivership", "voluntary administration", "strike", "strikes", "scandal",
               "fraud", "scam", "warning", "warnings", "crisis", "shortage", "shortages", "outbreak", "flooding", "evacuated",
               "evacuate", "drowned", "sentenced", "jailed", "guilty", "lawsuit", "sued", "price hike", "fears",
               "감원", "폐업", "파산", "파업", "논란", "의혹", "사기", "인상", "급락", "적자", "경보", "피해"]


def heuristic_tone(a: Article) -> str:
    """AI 없이: 제목 낱말로 논조를 추정한다. 좋은·나쁜 낱말이 함께 있으면 neutral (확신이 없으면 neutral)."""
    t = a.title or ""
    ko = lambda kws: any(k in t for k in kws if not k.isascii())
    neg = _kw_hits(t, NEGATIVE_KW) or _kw_hits(t, INCIDENT_KW) or ko(NEGATIVE_KW) or ko(INCIDENT_KW)
    pos = _kw_hits(t, POSITIVE_KW) or ko(POSITIVE_KW)
    if pos and not neg:
        return "positive"
    if neg and not pos:
        return "negative"
    return "neutral"


AKL_TOPICS = ("life", "health", "education", "safety", "property", "local")
# 스포츠 경기·구단 기사가 의료·교육 섹션으로 잘못 들어가는 것 막기 (예: Auckland FC)
SPORT_KW = ["rugby", "All Blacks", "cricket", "netball", "Black Caps", "Super Rugby", "NRL", "Warriors", "Auckland FC", "football", "soccer",
            "A-League", "Blues", "Phoenix", "Breakers", "golf", "tennis", "Black Ferns", "Silver Ferns", "match", "fixture", "season opener"]


def heuristic_akl_topic(a: Article, cfg: dict) -> str:
    """AI 없이: akl_topics 키워드로 분류 (치안 → 의료 → 교육 → 부동산 순으로 먼저 맞는 것, 없으면 생활)."""
    topics = cfg.get("akl_topics", {})
    for t in ("safety", "health", "education", "property", "local"):
        if _kw_hits(a.title, topics.get(t, [])):
            return t
    return "life"


def fix_sport(a: Article, topic: str) -> str:
    """스포츠 기사가 의료·교육으로 분류됐으면 생활로."""
    return "life" if topic in ("health", "education") and _kw_hits(a.title, SPORT_KW) else topic


def section_topic(a: Article, pool: str, cfg: dict) -> str:
    """묶음(nz_national / nz_auckland)에서 나눌 때 쓰는 분류. 2차 묶기에서 탭이 바뀌어 분류가 맞지 않으면 키워드로 다시 정한다."""
    if pool == "nz_auckland":
        return fix_sport(a, a.akl_topic if a.akl_topic in AKL_TOPICS else heuristic_akl_topic(a, cfg))
    return a.category if a.category in CATEGORIES else heuristic_category(a, cfg)


def not_auckland(a: Article, cfg: dict) -> bool:
    """제목에 다른 지역 이름만 있고 오클랜드 지명이 없으면 오클랜드 소식이 아님 (AI 오분류 보정)."""
    return bool(_kw_hits(a.title, cfg.get("other_region_keywords", []))) and not _kw_hits(a.title, cfg.get("auckland_keywords", ["Auckland"]))


def heuristic_auckland(a: Article, cfg: dict) -> bool:
    """AI 없이: 오클랜드 피드에서 왔거나 제목에 오클랜드 지명이 있으면 오클랜드 소식."""
    if not_auckland(a, cfg):
        return False
    return a.section == "nz_auckland" or bool(_kw_hits(a.title, cfg.get("auckland_keywords", ["Auckland"])))


# ── 채점 ────────────────────────────────────────────────────

RULES_FLOOR, RULES_SLOPE = 20.0, 4.5   # 규칙 채점의 정렬 점수 = 20 + 4.5×점수 (최대 65) — AI 가 빠뜨린 기사가 AI 판단 기사를 앞지르지 않게
AXES_DEFAULT = {"relevance": 6, "reach": 3, "novelty": 3, "usefulness": 3}
AXES_NAMES = ("relevance", "reach", "novelty", "usefulness")
STATS: dict = {}   # 이번 실행의 선별 단계별 기록 (select 가 채우고 main.py 가 스냅샷·로그에 쓴다)
OVERFLOW = re.compile(r"MAX_TOKENS|max_tokens|invalid JSON", re.I)
RANK_MAX_TOKENS = 48000   # 출력 상한 — 모델의 생각(thinking) 토큰도 여기에 포함되므로 기사 수와 상관없이 넉넉히 (압축 응답은 기사당 약 50토큰)


def _axes_weights(cfg: dict) -> list[float]:
    w = {**AXES_DEFAULT, **((cfg.get("scoring") or {}).get("axes") or {})}
    return [float(w[k]) for k in AXES_NAMES]


def priority_of(score: float, axes: list[int], cfg: dict) -> float:
    """정렬 점수 0~100 = 중요도×10 + Σ 가중치×(축 − 1.5). 축이 보통이면 중요도 그대로, 모두 3이거나 0이면 ±22.5점(기본 가중치).
    하루 기사 절반이 같은 7점이어도 관련·범위·새로움·쓸모로 순서가 갈린다 — 동점을 출처 수·키워드 순서로 가르지 않는다."""
    base = 10.0 * float(score)
    if len(axes) == 4:
        base += sum(w * (x - 1.5) for w, x in zip(_axes_weights(cfg), axes))
    return round(max(0.0, min(100.0, base)), 1)


def _clean_axes(raw) -> list[int]:
    try:
        axes = [max(0, min(3, int(x))) for x in (raw or [])]
    except (TypeError, ValueError):
        return []
    return axes if len(axes) == 4 else []


def _heuristic_fill(a: Article, cfg: dict, region: str, now: datetime) -> None:
    a.score, a.is_immigration = heuristic_score(a, cfg, region, now)
    a.is_auckland = region == "nz" and heuristic_auckland(a, cfg)
    a.radar_score = heuristic_radar(a, cfg) if region == "nz" else 0
    a.category = heuristic_category(a, cfg) if region == "nz" else ""
    a.akl_topic = heuristic_akl_topic(a, cfg) if region == "nz" else ""
    a.kind = heuristic_kind(a)
    a.tone = heuristic_tone(a)
    a.axes = []
    a.priority = round(RULES_FLOOR + RULES_SLOPE * a.score, 1)
    a.scored_by = "rules"


def _apply_row(a: Article, row: dict, cfg: dict, region: str, known_ids) -> None:
    a.score = max(1, min(10, int(row["score"])))
    a.is_immigration = bool(row.get("immigration")) and region == "nz"
    a.is_auckland = bool(row.get("auckland")) and region == "nz" and not not_auckland(a, cfg)
    same = row.get("same_as") or ""
    a.same_as = same if same in known_ids and same != a.id else ""
    a.junk = bool(row.get("junk"))
    cat = (row.get("category") or "").lower()
    a.category = (cat if cat in CATEGORIES else heuristic_category(a, cfg)) if region == "nz" else (cat if cat in KR_CATEGORIES else "")
    kind = (row.get("kind") or "").lower()
    a.kind = kind if kind in KINDS else heuristic_kind(a)
    tone = (row.get("tone") or "").lower()
    a.tone = tone if tone in TONES else heuristic_tone(a)
    topic = (row.get("akl_topic") or "").lower()
    a.akl_topic = (topic if topic in AKL_TOPICS else heuristic_akl_topic(a, cfg)) if region == "nz" else ""
    a.radar_score = cap_radar(a, cfg, max(0, min(10, int(row.get("radar") or 0)))) if region == "nz" else 0
    if region == "nz" and row.get("nz_related") is False:
        a.junk = True  # 뉴질랜드와 무관한 해외 기사
    if a.junk:
        a.score = 0  # MIN_SCORE 미만 → 싣지 않음
    a.axes = _clean_axes(row.get("axes"))
    a.priority = priority_of(a.score, a.axes, cfg) if a.score else 0.0
    a.scored_by = "ai"


def score_regions(by_region: dict[str, list[Article]], cfg: dict, llm, now: datetime) -> None:
    """뉴질랜드·한국 후보를 지역마다 따로 채점한다(지역당 요청 1회, 뉴질랜드 먼저).
    한쪽이 실패해도 다른 쪽은 AI 판단이 남고, 응답이 짧아 과부하·시간 초과에도 덜 걸린다."""
    for region in sorted((r for r, items in by_region.items() if items), key=lambda r: r != "nz"):
        score_articles(by_region[region], cfg, region, llm, now)


def _rank_chunk(chunk: list[Article], system: str, schema: dict, llm, known: dict, st: dict, depth: int = 0) -> dict[str, dict]:
    """한 묶음을 채점한다. 출력 한도 초과(MAX_TOKENS)·잘린 JSON 이면 반으로 나눠 다시 보낸다(최대 3단계, 남은 요청이 있을 때만).
    나눈 반쪽 하나가 실패해도 다른 반쪽의 점수는 살린다. 나눌 수 없으면 예외를 그대로 올린다(호출한 쪽이 규칙으로 대체)."""
    global FAILED
    user = "기사 목록 (id | 출처 | 제목 — 설명):\n" + "\n".join(_line(a) for a in chunk)
    try:
        out = llm.json_call(task="rank", system=system, user=user, schema=schema, max_tokens=RANK_MAX_TOKENS)
    except Exception as e:  # noqa: BLE001
        left = getattr(llm, "max_requests", 99) - getattr(llm, "requests", 0)
        if not (OVERFLOW.search(str(e)) and len(chunk) >= 40 and depth < 3 and left >= 2):
            raise
        st["split"] = st.get("split", 0) + 1
        log.warning("rank output too long for %d items (%s) — splitting in two", len(chunk), str(e)[:60])
        got: dict[str, dict] = {}
        half = len(chunk) // 2
        for part in (chunk[:half], chunk[half:]):
            try:
                got.update(_rank_chunk(part, system, schema, llm, known, st, depth + 1))
            except Exception as e2:  # noqa: BLE001
                FAILED = True
                st["failed"] = str(e2)[:200]
                log.warning("rank AI failed for %d items (%s); rules for those", len(part), e2)
        return got
    st["calls"] = st.get("calls", 0) + 1
    return {r["id"]: r for r in _rows(out) if r.get("id") in known}


def score_articles(items: list[Article], cfg: dict, region: str, llm, now: datetime) -> None:
    if not items:
        return
    st = STATS.setdefault("rank", {}).setdefault(region, {"items": 0, "ai": 0, "rules": 0, "calls": 0, "split": 0, "failed": ""})
    # 같은 기사가 여러 섹션에 있으면 id 가 같다 → 한 번만 보내고 점수는 모두에 적용
    by_id: dict[str, list[Article]] = defaultdict(list)
    for a in items:
        by_id[a.id].append(a)
    unique = [group[0] for group in by_id.values()]
    st["items"] += len(unique)
    scored: dict[str, dict] = {}
    if llm is not None:
        global FAILED
        system, schema = _system_prompt(cfg, region), _rank_schema(region)
        batch = max(20, int(cfg["llm"].get("rank_batch_size", 450)))
        for start in range(0, len(unique), batch):
            chunk = unique[start:start + batch]
            try:
                scored.update(_rank_chunk(chunk, system, schema, llm, by_id, st))
            except Exception as e:  # noqa: BLE001 — 선별 실패 시 규칙으로 대체
                FAILED = True
                st["failed"] = str(e)[:200]
                log.warning("rank AI failed for %s (%s); falling back to rules for %d items", region, e, len(chunk))
    for rep in unique:
        row = scored.get(rep.id)
        for a in by_id[rep.id]:
            if row is None:  # 모델이 빠뜨린 항목·실패한 묶음·AI 없음은 규칙
                _heuristic_fill(a, cfg, region, now)
            else:
                _apply_row(a, row, cfg, region, by_id)
    n_ai = sum(1 for rep in unique if rep.id in scored)
    st["ai"] += n_ai
    st["rules"] += len(unique) - n_ai
    if llm is not None and scored and n_ai < len(unique):
        log.info("rank %s: AI left out %d of %d item(s) — rules used for those", region, len(unique) - n_ai, len(unique))


def low_topic(a: Article, cfg: dict) -> bool:
    """스포츠 결과·연예 가십처럼 weights.low 주제 (뉴질랜드 기사만)."""
    text = f"{a.title} {a.description}"
    return any(_kw_hits(text, t["keywords"]) for t in (cfg.get("weights") or {}).get("low", []))


def _preselect(items: list[Article], limit: int, reserved_feeds: set[str] = frozenset(),
               relevance=None, low=None) -> list[Article]:
    """비용 상한: AI 에 보낼 후보를 candidate_limit 건으로 줄인다 — 키워드 관련도가 아니라 피드별 몫 + 최신순.
    1) 여러 언론사가 함께 보도한 기사(출처 2곳 이상)를 먼저 (많이 보도될수록, 최신일수록 앞)
    2) 나머지는 피드마다 돌아가며 가장 최신 기사부터 한 건씩 → 사건·재난 같은 특정 키워드가 후보를 독차지하지 않고,
       지역 행사·학교·커뮤니티 소식처럼 키워드가 없는 기사도 AI 가 본다
    3) 스포츠·연예 등 낮은 주제(low)는 자리가 남을 때만
    reserve: true 인 피드(예: 초등학교 교육 피드)의 기사는 한도를 넘어도 피드당 10건까지 더 넣는다.
    relevance 는 예전 호출 호환용: low 가 없으면 관련도 3 이하를 낮은 주제로 본다."""
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    newest = lambda a: a.published or epoch
    pins = [a for a in items if a.pinned]   # 공식 발표는 늘 후보에
    items, limit = [a for a in items if not a.pinned], limit - len(pins)
    if low is not None:
        lowset = {id(a) for a in items if low(a)}
    else:
        lowset = {id(a) for a in items if relevance is not None and relevance(a) <= 3}
    main = [a for a in items if id(a) not in lowset]
    order = sorted((a for a in main if len(a.sources) >= 2), key=lambda a: (len(a.sources), newest(a)), reverse=True)
    queues: dict[str, list[Article]] = {}
    for a in sorted((a for a in main if len(a.sources) < 2), key=newest, reverse=True):
        queues.setdefault(a.feed_id, []).append(a)
    while any(queues.values()):
        for q in queues.values():
            if q:
                order.append(q.pop(0))
    order += sorted((a for a in items if id(a) in lowset), key=newest, reverse=True)
    picked = pins + order[:limit]
    per_feed: dict[str, int] = defaultdict(int)
    extra = []
    for a in order[limit:]:
        if a.feed_id in reserved_feeds and per_feed[a.feed_id] < 10:
            per_feed[a.feed_id] += 1
            extra.append(a)
    return picked + extra


def merge_same_story(items: list[Article], threshold: int, key_overlap: int = 0, places: re.Pattern | None = None) -> list[Article]:
    """AI 의 same_as 판단 + 제목 유사도로 같은 사건을 하나로 합친다. 대표는 점수·출처 수가 가장 높은 기사.
    key_overlap > 0 이면 제목 핵심 단어가 그만큼 겹치는 기사도 같은 이슈로 본다(별도 이슈 묶기 호출을 쓰지 않을 때의 보강).
    places(오클랜드 동네 이름 정규식)가 있으면 같은 동네의 사건사고 기사끼리 제목 핵심어 2개만 겹쳐도 합친다
    (예: 'Police helicopter tracks woman after … property damage in Avondale' 과 'Woman charged … over Auckland property damage')."""
    from dedupe import _merge, similar

    parent = {id(a): id(a) for a in items}
    by_obj = {id(a): a for a in items}
    by_aid: dict[str, list[Article]] = defaultdict(list)
    for a in items:
        by_aid[a.id].append(a)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(id(a)), find(id(b))
        if ra != rb:
            parent[rb] = ra

    for a in items:
        for b in by_aid.get(a.same_as, []):
            if _keys(a.title) & _keys(b.title):  # 제목에 공통 핵심어가 하나도 없으면 AI 판단이라도 합치지 않음
                union(a, b)
        for b in by_aid[a.id]:  # 같은 URL 이 두 섹션에 있던 경우
            union(a, b)
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            if find(id(a)) != find(id(b)) and (similar(a.title, b.title, threshold)
                                               or (key_overlap and len(_keys(a.title) & _keys(b.title)) >= key_overlap)
                                               or (places is not None and same_place_incident(a, b, places))):
                union(a, b)

    groups: dict[int, list[Article]] = defaultdict(list)
    for a in items:
        groups[find(id(a))].append(by_obj[id(a)])
    reps = []
    for members in groups.values():
        members.sort(key=lambda x: (x.pinned, *_order(x), len(x.sources)), reverse=True)   # 공식 발표가 있으면 그 글이 대표
        rep = members[0]
        for other in members[1:]:
            if other is not rep and other.id != rep.id:
                _merge(rep, other)
                if other.title not in rep.related and other.title != rep.title:
                    rep.related.append(other.title)
            rep.is_immigration |= other.is_immigration
        reps.append(rep)
    return reps


def split_nz(by_section: dict[str, list[Article]], threshold: int, key_overlap: int = 0, places: re.Pattern | None = None) -> None:
    """뉴질랜드/오클랜드 후보를 합쳐 같은 사건을 하나로 묶고, 오클랜드 지역 소식은 오클랜드 탭으로,
    전국 소식은 뉴질랜드 탭으로 다시 나눈다. → 두 탭에 같은 소식이 겹치지 않는다."""
    pool = [*by_section.get("nz_national", []), *by_section.get("nz_auckland", [])]
    reps = merge_same_story(pool, threshold, key_overlap, places)
    nat, akl = [], []
    for a in reps:
        a.section = "nz_auckland" if a.is_auckland else "nz_national"
        (akl if a.is_auckland else nat).append(a)
    log.info("nz split: %d candidates → %d stories (national %d / auckland %d)", len(pool), len(reps), len(nat), len(akl))
    by_section["nz_national"], by_section["nz_auckland"] = nat, akl


GROUP_SCHEMA = {
    "type": "object",
    "properties": {
        "nz_groups": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"ids": {"type": "array", "items": {"type": "string"}}, "tab": {"type": "string"}},
                "required": ["ids", "tab"],
                "additionalProperties": False,
            },
        },
        "radar_groups": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                "required": ["ids"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["nz_groups", "radar_groups"],
    "additionalProperties": False,
}

GROUP_SYSTEM = """당신은 뉴질랜드 뉴스 편집자입니다. 상위 후보 기사들을 '이슈' 단위로 묶습니다.
[A] 뉴질랜드·오클랜드 후보:
- 같은 사건, 같은 이슈의 후속·관련 기사(같은 병원 문제, 같은 기상 악화의 여러 지역 피해, 같은 정책 등)는 한 그룹으로 묶으세요.
- 각 그룹의 tab: 오클랜드 지역 소식(오클랜드 시의회·교통·지역 사건사고·오클랜드 병원/학교·오클랜드 날씨)이면 "auckland",
  전국 단위 소식(정부 정책·전국 경제·전국 날씨·전국 통계)이면 오클랜드가 언급돼도 "national".
- 모든 id 가 정확히 한 그룹에 들어가야 합니다(혼자인 기사는 1개짜리 그룹).
[B] 이민 레이더 후보: 같은 비자·이민 이슈를 다룬 기사(국내외 보도 포함)를 한 그룹으로 묶으세요. 모든 id 를 정확히 한 번씩."""


STOPWORDS = set("""the a an of in on for to and or after as at by with from new zealand zealand's nz auckland auckland's says say said
over into about more its his her their is are be will has have had up out amid first than this that what why how who
not no but was were been being can could would should may might after before off down just now still also year years
day days week weeks today mum dad man woman people""".split())


def _keys(title: str) -> set[str]:
    """제목의 핵심 단어. 영어: 4글자 이상·불용어 제외·앞 5글자로 어형 통일(delays/delayed → delay).
    한국어: 2글자 이상 어절의 앞 2글자(조사 차이 무시)."""
    t = title.lower()
    en = {w[:5] for w in re.findall(r"[a-z]{4,}", t) if w not in STOPWORDS}
    ko = {w[:2] for w in re.findall(r"[가-힣]{2,}", t)}
    return en | ko


# ── 같은 동네 사건 묶기 · 지난 브리핑과 겹치는 기사 거르기 ─────────────────

GENERIC_PLACES = {"auckland", "auckland council", "auckland transport", "tāmaki makaurau", "eden park", "crl", "city rail link",
                  "starship", "waitematā", "north shore", "manukau"}   # 너무 넓어 같은 사건 판단에 쓰지 않는 이름
_PLACES_RE: dict[str, re.Pattern | None] = {}


def akl_places(cfg: dict) -> re.Pattern | None:
    """오클랜드 동네 이름 정규식 (대소문자 구분): config areas.suburbs·auckland_keywords
    + 인구조사 지역(SA2) 이름(data_dir/census-akl.json 이 있으면, 'Avondale West (Auckland)' → 'Avondale')."""
    data_dir = str(cfg.get("output", {}).get("data_dir", ""))
    if data_dir in _PLACES_RE:
        return _PLACES_RE[data_dir]
    names = {str(n) for n in (cfg.get("areas", {}) or {}).get("suburbs", {}) or {}} | {str(n) for n in cfg.get("auckland_keywords", [])}
    try:
        census = json.loads((ROOT / data_dir / "census-akl.json").read_text(encoding="utf-8")) if data_dir else {}
        for f in census.get("features", []):
            n = re.sub(r"\s*\([^)]*\)\s*$", "", str((f.get("properties") or {}).get("n", "")))
            n = re.sub(r"(\s+(North|South|East|West|Central|Inner|Outer|Upper|Lower))+$", "", n).strip()
            if n and not re.search(r"[-0-9]|Inlet|Island|Oceanic|Water", n):
                names.add(n)
    except Exception as e:  # noqa: BLE001 — 없으면 config 목록만
        log.debug("census places unavailable: %s", e)
    names = sorted({n for n in names if len(n) >= 4 and n.lower() not in GENERIC_PLACES}, key=len, reverse=True)
    rx = re.compile(r"(?<![A-Za-zāēīōū])(" + "|".join(re.escape(n) for n in names) + r")(?![A-Za-zāēīōū])") if names else None
    _PLACES_RE[data_dir] = rx
    return rx


def same_place_incident(a: Article, b: Article, places: re.Pattern) -> bool:
    """둘 다 사건사고이고, 제목·설명에 같은 오클랜드 동네가 나오며, 동네 이름 말고도 제목 핵심어가 2개 이상 겹치면 같은 사건."""
    if a.kind != "incident" or b.kind != "incident":
        return False
    shared = set(places.findall(f"{a.title} {a.description}")) & set(places.findall(f"{b.title} {b.description}"))
    if not shared:
        return False
    place_keys = set().union(*(_keys(p) for p in shared))
    return len((_keys(a.title) - place_keys) & (_keys(b.title) - place_keys)) >= 2


def load_recent(data_dir, today: str, cfg: dict) -> dict | None:
    """지난 dedupe.recent_days 일(오늘 제외) 브리핑에 실린 뉴질랜드·오클랜드·이민 기사의 URL·제목.
    같은 기사가 다음 날 다시 실리지 않게 select(recent=...) 에 넘긴다. 0 이면 끔."""
    from datetime import date, timedelta
    from pathlib import Path

    from dedupe import normalize_title, normalize_url

    days = int(cfg.get("dedupe", {}).get("recent_days", 3))
    if days <= 0:
        return None
    nz = {k for k, s in cfg["sections"].items() if s.get("region") == "nz"}
    urls, titles = set(), []
    t = date.fromisoformat(today)
    for back in range(1, days + 1):
        try:
            old = json.loads((Path(data_dir) / f"{(t - timedelta(days=back)).isoformat()}.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for k, sec in (old.get("sections") or {}).items():
            if k not in nz:
                continue
            for it in sec.get("items", []):
                urls.update(normalize_url(x.get("url", "")) for x in it.get("sources", []) if x.get("url"))
                title = it.get("original_title") or it.get("title_ko") or ""
                if title:
                    titles.append((normalize_title(title), _keys(title)))
        for it in (old.get("extras") or {}).get("weather_alerts") or []:
            urls.update(normalize_url(x.get("url", "")) for x in it.get("sources", []) if x.get("url"))
    return {"urls": urls, "titles": titles} if urls or titles else None


def recent_repeat(a: Article, recent: dict) -> bool:
    """지난 브리핑에 이미 실린 기사인지: 같은 URL, 거의 같은 제목(어순 무시 80% 이상),
    또는 제목 핵심어 4개 이상이 겹치고 짧은 쪽 핵심어의 80% 이상이 겹치면 True. 서로 다른 사고(지역·도로만 다른 제목)는 남긴다."""
    from rapidfuzz import fuzz

    from dedupe import normalize_title, normalize_url

    if {normalize_url(x.url) for x in a.sources if x.url} & recent["urls"]:
        return True
    t, ka = normalize_title(a.title), _keys(a.title)
    for pt, pk in recent["titles"]:
        if fuzz.token_sort_ratio(t, pt) >= 80:
            return True
        n = len(ka & pk)
        if n >= 4 and n >= 0.8 * min(len(ka), len(pk)):
            return True
    return False


def ensure_good_news(chosen: dict[str, list[Article]], pools: dict[str, list[Article]], cfg: dict) -> None:
    """탭마다 좋은 소식(tone=positive)을 good_news.min_per_tab 건까지 보장한다.
    점수 good_news.min_score 이상인 좋은 소식을 같은 탭 후보에서 끌어올리고, 탭이 꽉 찼으면 그 탭에서 점수가 가장 낮은
    좋은 소식 아닌 기사(중요도 8 미만, 섹션 최소 칸은 지킴)와 바꾼다. tabs 에 없는 섹션(예: 오클랜드 치안)은 건드리지 않는다."""
    gn = cfg.get("good_news") or {}
    want, min_score = int(gn.get("min_per_tab", 0)), int(gn.get("min_score", 4))
    if want <= 0:
        return
    slots = cfg.get("slots") or {}
    min_keep = int(slots.get("min_per_section", 2))
    for keys in gn.get("tabs", []):
        keys = [k for k in keys if k in chosen]
        if not keys:
            continue
        have = sum(1 for k in keys for a in chosen[k] if a.tone == "positive")
        if have >= want:
            continue
        group = next((g for g in slots.get("groups", []) if set(keys) <= set(g.get("sections", []))), None)
        cap = int(group["total"]) if group and group.get("total") else None
        group_keys = [k for k in (group["sections"] if group else keys) if k in chosen]
        used = set().union(set(), *(_ids(a) for k in group_keys for a in chosen[k]))
        cands = sorted(((a, k) for k in keys for a in pools.get(k, [])
                        if a.tone == "positive" and a.score >= min_score and not a.junk and not (_ids(a) & used)),
                       key=lambda x: _order(x[0]), reverse=True)
        added = []
        for a, k in cands:
            if have >= want:
                break
            if _ids(a) & used:
                continue
            if cap is not None and sum(len(chosen[g]) for g in group_keys) >= cap:
                # 같은 섹션에서 바꾸면 그 섹션 칸 수는 그대로라 최소 칸 제한에 걸리지 않는다
                victims = [(_order(v), vk, v) for vk in keys for v in chosen[vk]
                           if v.tone != "positive" and v.score < 8 and len(chosen[vk]) + (vk == k) > _min_n(cfg, vk, min_keep)]
                if victims:
                    _, vk, v = min(victims, key=lambda x: x[0])
                    chosen[vk].remove(v)
                    log.info("good news: '%s' (%s, %d점) → '%s' (%s, %d점)", v.title[:50], vk, v.score, a.title[:50], k, a.score)
            chosen[k].append(a)
            chosen[k].sort(key=_order, reverse=True)
            used |= _ids(a)
            have += 1
            added.append(k)
        log.info("good news %s: %d건 (보충 %d)", "/".join(keys), have, len(added))


def _apply_groups(items: list[Article], groups: list[dict], tab_key: str | None, min_shared: int = 2,
                  cfg: dict | None = None) -> list[Article]:
    """AI 가 묶은 그룹대로 기사를 합친다. 그룹에 없는 기사는 그대로 둔다.

    AI 가 무관한 기사를 묶는 경우가 있어서, 이미 받아들인 기사들과 제목 핵심 단어를 min_shared 개 이상
    공유하거나 1차 채점에서 same_as 로 연결된 기사만 합친다. 나머지는 따로 둔다(잘못 합치는 것보다 중복이 낫다).
    """
    from dedupe import _merge

    by_id = {a.id: a for a in items}
    used, out = set(), []
    for g in groups:
        members = [by_id[i] for i in dict.fromkeys(g.get("ids", [])) if i in by_id and i not in used]
        if not members:
            continue
        members.sort(key=lambda x: (*_order(x), len(x.sources)), reverse=True)
        accepted = [members[0]]
        keys = _keys(members[0].title)
        for m in members[1:]:
            linked = any(m.same_as == x.id or x.same_as == m.id for x in accepted)
            if linked or len(_keys(m.title) & keys) >= min_shared:
                accepted.append(m)
                keys |= _keys(m.title)
        rejected = [m for m in members if m not in accepted]
        if rejected:
            log.info("grouping: kept %d unrelated item(s) separate from '%s'", len(rejected), members[0].title[:60])
        members = accepted
        rep = members[0]
        for other in members[1:]:
            _merge(rep, other)
            rep.is_immigration |= other.is_immigration
            for t in [other.title, *other.related]:
                if t != rep.title and t not in rep.related:
                    rep.related.append(t)
        if tab_key:
            rep.is_auckland = g.get(tab_key) == "auckland" and not (cfg is not None and not_auckland(rep, cfg))
        used.update(m.id for m in members)
        out.append(rep)
    out.extend(a for a in items if a.id not in used)
    return out


def refine_nz(by_section: dict[str, list[Article]], radar: list[Article], cfg: dict, llm) -> list[Article]:
    """상위 후보만 모아 AI 로 이슈 묶기 + 탭 재배정을 한 번 더 한다 (요청 1회). 실패하면 그대로 둔다."""
    sec = cfg["sections"]
    window = lambda items, n: sorted(items, key=_order, reverse=True)[: n * 2]
    nz_items = window(by_section["nz_national"], sec["nz_national"]["top_n"]) + window(by_section["nz_auckland"], sec["nz_auckland"]["top_n"])
    radar_items = sorted(radar, key=lambda a: (a.radar_score, a.score), reverse=True)[: sec["nz_immigration"]["top_n"] * 2]
    if not nz_items and not radar_items:
        return radar
    user = ("[A]\n" + "\n".join(_line(a) for a in nz_items) + "\n\n[B]\n" + "\n".join(_line(a) for a in radar_items))
    try:
        out = llm.json_call(task="rank", system=GROUP_SYSTEM, user=user, schema=GROUP_SCHEMA, max_tokens=16000)
    except Exception as e:  # noqa: BLE001
        log.warning("nz grouping AI failed (%s); keeping first-pass split", e)
        return radar
    window_ids = {a.id for a in nz_items}
    rest = [a for k in ("nz_national", "nz_auckland") for a in by_section[k] if a.id not in window_ids]
    regrouped = _apply_groups(nz_items, out.get("nz_groups", []), "tab", cfg=cfg)
    nat, akl = [], []
    for a in regrouped + rest:
        a.section = "nz_auckland" if a.is_auckland else "nz_national"
        (akl if a.is_auckland else nat).append(a)
    by_section["nz_national"], by_section["nz_auckland"] = nat, akl
    radar_ids = {a.id for a in radar_items}
    # 레이더는 모두 이민 기사라 핵심 단어 1개(예: 학생비자) 공유로 충분
    radar = _apply_groups(radar_items, out.get("radar_groups", []), None, min_shared=1) + [a for a in radar if a.id not in radar_ids]
    log.info("nz grouping: A %d → %d, B %d → %d", len(nz_items), len(regrouped), len(radar_items),
             len(radar) - (len([a for a in radar if a.id not in radar_ids])))
    return radar


RADAR_RECHECK_SCHEMA = {
    "type": "object",
    "properties": {"groups": {"type": "array", "items": {
        "type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}}, "required": ["ids"], "additionalProperties": False}}},
    "required": ["groups"],
    "additionalProperties": False,
}
RADAR_RECHECK_SYSTEM = """당신은 뉴질랜드 이민 뉴스 편집자입니다. 아래는 '이민 레이더'에 실릴 상위 후보 기사입니다.
같은 비자·이민 이슈(같은 정책 발표·같은 제도 변경·같은 사건의 후속 보도)를 다룬 기사들만 한 그룹으로 묶으세요.
주제가 비슷해 보여도 다른 정책·다른 사건이면 따로 두세요(잘못 묶는 것보다 따로 두는 것이 낫습니다).
모든 id 가 정확히 한 그룹에 들어가야 합니다(혼자인 기사는 1개짜리 그룹)."""


def recheck_radar(merged: list[Article], cfg: dict, llm, min_radar: int) -> list[Article]:
    """이민 레이더 상위 후보만 AI 로 한 번 더 '같은 이슈' 확인 (요청 1회, 짧은 목록).
    하루 요청 몫이 넉넉할 때만 한다(요약·인사이트가 먼저). 실패하면 그대로 둔다."""
    lcfg = cfg["llm"]
    top_n = cfg["sections"]["nz_immigration"]["top_n"]
    cands = sorted([a for a in merged if a.radar_score >= min_radar], key=lambda a: (a.radar_score, a.score), reverse=True)[: top_n * 2]
    left = getattr(llm, "max_requests", 0) - getattr(llm, "requests", 0)
    if len(cands) < 2 or left < int(lcfg.get("radar_recheck_min_left", 6)):
        return merged
    try:
        out = llm.json_call(task="rank", system=RADAR_RECHECK_SYSTEM, user="\n".join(_line(a) for a in cands),
                            schema=RADAR_RECHECK_SCHEMA, max_tokens=2000)
    except Exception as e:  # noqa: BLE001
        log.warning("radar recheck AI failed (%s); keeping first-pass grouping", e)
        return merged
    ids = {a.id for a in cands}
    regrouped = _apply_groups(cands, out.get("groups", []), None, min_shared=1)
    log.info("radar recheck: top %d → %d", len(cands), len(regrouped))
    return regrouped + [a for a in merged if a.id not in ids]


MAX_PER_SOURCE = 2   # config diversity.max_per_source 로 바꿈 (select 에서 설정)


def _src_key(a: Article) -> str:
    return (a.source or "").strip().lower()


def _diverse(ranked: list[Article], n: int, cap: int | None = None) -> list[Article]:
    """순위대로 고르되 같은 출처는 cap 건까지. 그래도 n 이 안 차면 그때만 남은 기사로 채운다(빈 섹션 방지)."""
    cap = cap or MAX_PER_SOURCE
    out, cnt, rest = [], {}, []
    for a in ranked:
        k = _src_key(a)
        if k and cnt.get(k, 0) >= cap:
            rest.append(a)
            continue
        cnt[k] = cnt.get(k, 0) + 1
        out.append(a)
        if len(out) >= n:
            return out
    return (out + rest)[:n] if len(out) < min(n, 3) else out


_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


def _order(a: Article) -> tuple[float, datetime]:
    """정렬 기준: 정렬 점수(priority, 없으면 중요도×10) → 최신순. 동점을 출처 수나 후보 목록 순서(예전엔 키워드 관련도)로 가르지 않는다."""
    return (a.priority or 10.0 * a.score, a.published or _EPOCH)


def _top(items: list[Article], n: int) -> list[Article]:
    ranked = sorted(items, key=_order, reverse=True)
    return _diverse([a for a in ranked if a.score >= MIN_SCORE], n)


KIND_CAPS: dict[str, int] = {}   # config diversity.kind_caps (select 에서 설정) — 예: 사건사고 2건·날씨 1건
KIND_EXEMPT: set[str] = set()    # 쏠림 제한을 안 받는 섹션 (예: 오클랜드 치안)


def _pick(items: list[Article], n: int, key: str) -> list[Article]:
    """순위대로 n 건 후보: 같은 출처는 MAX_PER_SOURCE 건, 같은 성격(사건사고·날씨)은 KIND_CAPS 건까지.
    제한 때문에 3건도 못 채우면 그때만 밀린 기사로 채운다(빈 섹션 방지)."""
    ranked = sorted((a for a in items if a.score >= MIN_SCORE), key=_order, reverse=True)
    caps = {} if key in KIND_EXEMPT else KIND_CAPS
    out, src, kinds, rest = [], {}, {}, []
    for a in ranked:
        k, kd = _src_key(a), a.kind or "other"
        if (k and src.get(k, 0) >= MAX_PER_SOURCE) or (kd in caps and kinds.get(kd, 0) >= caps[kd]):
            rest.append(a)
            continue
        src[k] = src.get(k, 0) + 1
        kinds[kd] = kinds.get(kd, 0) + 1
        out.append(a)
        if len(out) >= n:
            return out
    return (out + rest)[:n] if len(out) < min(n, 3) else out


def allocate(cands: dict[str, list[Article]], total: int, min_n: int, max_n: dict[str, int], filler: int) -> dict[str, int]:
    """섹션별 고정 칸 대신 그날 중요도로 칸을 나눈다.
    1) 섹션마다 순위 상위 min_n 건(있으면)은 보장 → 섹션이 비지 않게
    2) 남은 칸(total 까지)은 묶음 전체에서 점수 높은 기사 순으로, 섹션별 max_n 까지. 점수가 filler 미만인 기사로는 채우지 않음."""
    alloc = {k: min(len(v), min_n, max_n.get(k, min_n)) for k, v in cands.items()}
    left = total - sum(alloc.values())
    while left > 0:
        best, best_key = None, None
        for k, v in cands.items():
            i = alloc[k]
            if i >= len(v) or i >= max_n.get(k, len(v)) or v[i].score < filler:
                continue
            cand = (v[i].score, len(v[i].sources), -alloc[k])   # 같으면 칸을 덜 받은 섹션 먼저
            if best is None or cand > best:
                best, best_key = cand, k
        if best_key is None:
            break
        alloc[best_key] += 1
        left -= 1
    return alloc


PIN_MAX = 3   # 이민 레이더에서 이민성 공식 발표에 보장하는 자리 (하루에 새 발표가 이보다 많은 날은 드묾)


def _top_radar(items: list[Article], n: int, min_radar: int) -> list[Article]:
    """이민 레이더: 독자 프로필 관련도 우선, 같으면 정렬 점수·최신순. 같은 출처는 하루 최대 MAX_PER_SOURCE 건.
    이민성 공식 발표(pinned)는 점수와 상관없이 PIN_MAX 건까지 자리를 보장한다 — AI 채점이 실패한 날 규칙 점수가 낮아 빠지던 문제."""
    rank_key = lambda a: (a.radar_score, *_order(a))
    pins = sorted((a for a in items if a.pinned), key=rank_key, reverse=True)[:min(PIN_MAX, n)]
    held = {id(a) for a in pins}
    ranked = sorted((a for a in items if id(a) not in held), key=rank_key, reverse=True)
    rest = _diverse([a for a in ranked if a.radar_score >= min_radar and a.score >= MIN_SCORE and not a.junk], n - len(pins)) if n > len(pins) else []
    return sorted([*pins, *rest], key=rank_key, reverse=True) if pins else rest


def _ids(a: Article) -> set[str]:
    return {a.id, *a.merged_ids}


def _configure(cfg: dict) -> None:
    global MAX_PER_SOURCE, KIND_CAPS, KIND_EXEMPT
    div = cfg.get("diversity") or {}
    MAX_PER_SOURCE = int(div.get("max_per_source", 2))
    KIND_CAPS = {k: int(v) for k, v in (div.get("kind_caps") or {}).items()}
    KIND_EXEMPT = set(div.get("kind_cap_exempt") or [])


def select(articles: list[Article], cfg: dict, llm=None, now: datetime | None = None, recent: dict | None = None) -> dict[str, list[Article]]:
    """후보 준비(AI 없음) → AI 채점(지역별 1회) → 지면 구성(AI 없음).
    채점 직후 후보 전체를 STATS['candidates'] 에 담아 둔다 — main.py 가 스냅샷으로 저장하고,
    replay.py 는 그 스냅샷으로 AI 없이 지면 구성만 다시 돌려 본다(가중치 조정 검증)."""
    global FAILED
    FAILED = False
    STATS.clear()
    _configure(cfg)
    now = now or datetime.now(timezone.utc)
    by_section, by_region = prepare(articles, cfg, now, recent)
    score_regions(by_region, cfg, llm, now)
    STATS["candidates"] = [snap_row(a) for items in by_section.values() for a in items]
    return assemble(by_section, cfg, llm, now)


def prepare(articles: list[Article], cfg: dict, now: datetime, recent: dict | None = None) -> tuple[dict, dict]:
    """채점 전 단계: 제외 규칙 → 해외·지난 브리핑 중복 거르기 → 섹션별 후보 줄이기(피드별 몫 + 최신순).
    돌려주는 것: (섹션별 후보, 지역별 후보). 단계마다 몇 건이 빠졌는지 STATS['funnel'] 에 남긴다."""
    sections = cfg["sections"]
    funnel = STATS.setdefault("funnel", {})
    funnel["input"] = dict(Counter(a.section for a in articles))
    articles = apply_exclusions(articles, cfg)  # 개인 사연·매물·광고성 기사 (키워드·출처), 뉴질랜드 탭은 뉴질랜드 언론사만
    funnel["after_exclusions"] = dict(Counter(a.section for a in articles))
    nz_pools = {k for k, s in sections.items() if s.get("pool") and s["region"] == "nz"}
    # 뉴질랜드·오클랜드 탭: 해외 기사(시드니·멜버른 사건 등)와 지난 며칠 브리핑에 이미 실린 기사는 채점 전에 뺀다
    foreign = [a for a in articles if a.section in nz_pools and foreign_news(a, cfg)]
    foreign_ids = {id(a) for a in foreign}
    repeat = [a for a in articles if recent and a.section in nz_pools and id(a) not in foreign_ids and recent_repeat(a, recent)]
    funnel["foreign"], funnel["repeat"] = len(foreign), len(repeat)
    if foreign or repeat:
        drop = {id(a) for a in foreign + repeat}
        articles = [a for a in articles if id(a) not in drop]
        if foreign:
            log.info("dropped %d foreign story(ies) from NZ/Auckland (e.g. %s)", len(foreign), "; ".join(a.title[:40] for a in foreign[:3]))
        if repeat:
            log.info("dropped %d story(ies) already in recent briefs (e.g. %s)", len(repeat), "; ".join(a.title[:40] for a in repeat[:3]))
    by_section: dict[str, list[Article]] = defaultdict(list)
    for a in articles:
        a.pinned = a.pinned and not (recent and recent_repeat(a, recent))   # 이미 실린 공식 발표는 다음 날부터 보통 기사처럼 순위로
        by_section[a.section].append(a)
    # 섹션별 후보를 추린 뒤 지역(kr/nz)별로 모아 채점 (지역당 요청 1회)
    by_region: dict[str, list[Article]] = defaultdict(list)
    pre = funnel.setdefault("preselect", {})
    for key, sec in sections.items():
        if sec.get("from"):  # 카테고리 섹션(nz_society 등)은 묶음(nz_national)에서 나중에 나눔
            continue
        reserved = {f["id"] for f in cfg.get("feeds", []) if f.get("reserve") and f["section"] == key}
        low = (lambda a: low_topic(a, cfg)) if sec["region"] == "nz" else None
        pool = by_section.get(key, [])
        by_section[key] = _preselect(pool, sec.get("candidate_limit", 80), reserved, low=low)
        if pool:
            pre[key] = {"pool": len(pool), "kept": len(by_section[key])}
        by_region[sec["region"]].extend(by_section[key])
    cut = {k: v["pool"] - v["kept"] for k, v in pre.items() if v["pool"] > v["kept"]}
    if cut:
        log.info("preselect (feed-fair, newest first): cut %s", " ".join(f"{k}={n}/{pre[k]['pool']}" for k, n in cut.items()))
    return by_section, by_region


def snap_row(a: Article) -> dict:
    """스냅샷 한 줄: 다시 채점(원문 정보)과 다시 구성(AI 판단) 모두에 필요한 값."""
    return {"id": a.id, "section": a.section, "title": a.title, "url": a.url, "source": a.source,
            "published": a.published.isoformat() if a.published else None, "description": (a.description or "")[:300],
            "feed_id": a.feed_id, "domain": a.publisher_domain, "extra": [[x.name, x.url] for x in a.extra_sources],
            "merged": list(a.merged_ids), "related": list(a.related)[:5],
            "by": a.scored_by, "score": a.score, "priority": a.priority, "axes": list(a.axes), "imm": a.is_immigration,
            "akl": a.is_auckland, "same_as": a.same_as, "radar": a.radar_score, "junk": a.junk, "category": a.category,
            "kind": a.kind, "akl_topic": a.akl_topic, "tone": a.tone, **({"pin": True} if a.pinned else {})}


def from_snap(row: dict, scored: bool = True) -> Article:
    """스냅샷 한 줄 → Article. scored=False 면 원문 정보만 (다시 채점할 때)."""
    pub = None
    if row.get("published"):
        try:
            pub = datetime.fromisoformat(row["published"])
        except ValueError:
            pub = None
    a = Article(id=row["id"], section=row["section"], title=row.get("title", ""), url=row.get("url", ""), source=row.get("source", ""),
                published=pub, description=row.get("description", ""), feed_id=row.get("feed_id", ""),
                publisher_domain=row.get("domain", ""), extra_sources=[Source(n, u) for n, u in row.get("extra", [])],
                merged_ids=list(row.get("merged") or []), related=list(row.get("related") or []), pinned=bool(row.get("pin")))
    if scored:
        a.score, a.priority, a.axes, a.scored_by = float(row.get("score", 0)), float(row.get("priority", 0)), list(row.get("axes") or []), row.get("by", "")
        a.is_immigration, a.is_auckland, a.same_as = bool(row.get("imm")), bool(row.get("akl")), row.get("same_as", "")
        a.radar_score, a.junk = int(row.get("radar", 0)), bool(row.get("junk"))
        a.category, a.kind, a.akl_topic, a.tone = row.get("category", ""), row.get("kind", ""), row.get("akl_topic", ""), row.get("tone", "")
    return a


def assemble(by_section: dict[str, list[Article]], cfg: dict, llm=None, now: datetime | None = None) -> dict[str, list[Article]]:
    """채점된 후보로 지면을 구성한다 (AI 는 이민 레이더 재확인·묶기 호출을 켠 경우에만)."""
    _configure(cfg)
    sections = cfg["sections"]
    by_section = defaultdict(list, by_section)
    nz_pools = {k for k, s in sections.items() if s.get("pool") and s["region"] == "nz"}
    threshold = cfg["dedupe"]["title_similarity"]
    kr_keys = [k for k, s in sections.items() if s["region"] == "kr" and not s.get("from") and not s.get("pool")]
    by_cat = {sections[k]["kr_category"]: k for k in kr_keys if sections[k].get("kr_category")}
    if by_cat:
        # 한국·세계: 피드가 아니라 AI 분류(category)로 섹션을 정한다 — 경제 피드의 정치 기사, 사회 피드의 해외 기사가 제자리로.
        # 한 묶음에서 같은 사건을 합치므로 같은 소식이 두 섹션(예: 경제·정치)에 실리지 않는다. 분류가 없으면 원래 피드 섹션.
        seen, pool = set(), []
        for k in kr_keys:
            for a in by_section.get(k, []):
                if a.id not in seen:
                    seen.add(a.id)
                    pool.append(a)
        pool = merge_same_story(pool, threshold)
        for k in kr_keys:
            by_section[k] = []
        moved = 0
        for a in pool:
            target = by_cat.get(a.category) or a.section
            if target not in kr_keys:
                target = kr_keys[0]
            moved += target != a.section
            a.section = target
            by_section[target].append(a)
        log.info("kr: %d stories, %d moved to another section by AI category", len(pool), moved)
    else:
        # 한국: 섹션 안에서 AI 가 같은 사건이라고 본 기사 합치기
        for key, sec in sections.items():
            if sec["region"] == "kr":
                by_section[key] = merge_same_story(by_section[key], threshold)
    # 뉴질랜드/오클랜드: 겹치지 않게 다시 나누기
    # 별도 이슈 묶기 호출이 없으면(기본) 제목 핵심 단어가 3개 이상 겹치는 기사도 같은 이슈로 합친다
    overlap = 0 if (llm is not None and cfg["llm"].get("regroup_call", False)) else 3
    if "nz_national" in sections and "nz_auckland" in sections:
        split_nz(by_section, threshold, overlap, akl_places(cfg))

    # 이민 레이더: 이민 전용 피드 + 다른 NZ 섹션에서 이민 관련으로 분류된 기사
    flagged = [a for k in ("nz_national", "nz_auckland") for a in by_section.get(k, []) if a.is_immigration]
    pool = by_section.get("nz_immigration", [])
    for a in pool:
        a.is_immigration = True
    # 같은 비자 이슈를 다룬 국내외 기사 여러 건은 한 장으로 (AI same_as + 제목 유사도)
    merged = merge_same_story(
        dedupe([*pool, *[_clone_to(a, "nz_immigration") for a in flagged]], threshold), threshold, overlap,
    )
    # 2차: 상위 후보만 모아 이슈 묶기·탭 재배정 (AI 요청 1회). 기본은 꺼 둔다 — 같은 이슈는 채점 호출의 same_as 와
    # 제목 핵심어 겹침(merge_same_story)으로 묶는다. llm.regroup_call: true 로 예전처럼 따로 호출할 수 있다.
    if llm is not None and cfg["llm"].get("regroup_call", False) and "nz_national" in sections and "nz_auckland" in sections:
        merged = refine_nz(by_section, merged, cfg, llm)

    elif llm is not None and cfg["llm"].get("radar_recheck", False):
        # 이슈 묶기 호출을 따로 하지 않을 때: 레이더 상위 후보만 짧게 '같은 이슈' 재확인 (같은 정책을 다룬 기사 2장 방지)
        merged = recheck_radar(merged, cfg, llm, int(cfg.get("profile", {}).get("radar_min_score", 5)))

    junk = sum(1 for items in by_section.values() for a in items if a.junk)
    if junk:
        log.info("AI flagged %d personal-story/listing/ad article(s) as junk", junk)

    chosen: dict[str, list[Article]] = {}
    # 이민 레이더를 먼저 고르고, 레이더에 실린 기사는 뉴질랜드/오클랜드 탭에서 뺀다 (탭 간 중복 없음)
    min_radar = int(cfg.get("profile", {}).get("radar_min_score", 5))
    chosen["nz_immigration"] = _top_radar(merged, sections["nz_immigration"]["top_n"], min_radar)
    in_radar = set().union(*(_ids(a) for a in chosen["nz_immigration"])) if chosen["nz_immigration"] else set()

    slots = cfg.get("slots") or {}
    slot_groups = [g for g in slots.get("groups", []) if g.get("sections")]
    # 날씨 특보 섹션(weather: true)이 있으면 날씨 기사는 뉴스 목록 대신 그 섹션으로 → 화면의 날씨 카드에 한 줄로
    weather_routed = any(s.get("weather") for s in sections.values())
    pools: dict[str, list[Article]] = {}   # 섹션별 후보 (지면 구성·좋은 소식 보충용)
    for key, sec in sections.items():
        if key == "nz_immigration" or sec.get("pool"):
            continue
        if sec.get("weather"):
            items = [a for k in ("nz_national", "nz_auckland") for a in by_section.get(k, []) if a.kind == "weather"]
        elif sec.get("from"):  # 뉴질랜드 사회·교육·경제·정치 / 오클랜드 생활·의료·교육·치안·부동산: 묶음에서 분류별로
            want = sec.get("category") or sec.get("topic")
            items = [a for a in by_section.get(sec["from"], []) if section_topic(a, sec["from"], cfg) == want]
            if weather_routed and sec["from"] in nz_pools:
                items = [a for a in items if a.kind != "weather"]
        else:
            items = by_section[key]
        if sec.get("from") in ("nz_national", "nz_auckland") or sec.get("weather"):
            items = [a for a in items if not (_ids(a) & in_radar)]
        pools[key] = items
    # 지면 구성: 탭 묶음(slots.groups)마다 한 번에 — 정렬 점수 − 비슷한 기사 감점 + 아직 안 다룬 생활 주제 가산
    used = set(in_radar)
    kr_titles: list[str] = []   # 한국: 같은 소식이 두 섹션(경제·정치 등)에 나오지 않게
    for g in slot_groups:
        keys = [k for k in g["sections"] if k in pools]
        if not keys:
            continue
        total = int(g.get("total", sum(sections[k]["top_n"] for k in keys)))
        got = assemble_group(keys, pools, total, cfg, used, kr_titles if sections[keys[0]]["region"] == "kr" else None)
        chosen.update(got)
        log.info("slots %s: %s (total %d)", "/".join(keys), " ".join(f"{k.split('_', 1)[1]}={len(got[k])}" for k in keys), sum(len(v) for v in got.values()))
    for key in pools:   # 묶음에 없는 섹션(날씨 특보 등): 순위대로
        if key not in chosen:
            chosen[key] = _pick([a for a in pools[key] if not (_ids(a) & used)], sections[key]["top_n"], key)
            for a in chosen[key]:
                used |= _ids(a)
    ensure_good_news(chosen, pools, cfg)
    # 묶음 섹션(nz_national)은 출력하지 않지만, 로그·점검용으로 카테고리 섹션들의 합을 담아 둔다
    for key, sec in sections.items():
        if sec.get("pool"):
            chosen[key] = [a for k, s in sections.items() if s.get("from") == key for a in chosen.get(k, [])]
    chosen = {k: chosen.get(k, []) for k in sections}
    funnel = STATS.setdefault("funnel", {})
    funnel["sections"] = {k: {"pool": len(pools.get(k, [])), "chosen": len(chosen[k]),
                              "weak": sum(1 for a in pools.get(k, []) if a.score < MIN_SCORE and not a.junk),
                              "junk": sum(1 for a in pools.get(k, []) if a.junk)}
                          for k in sections if k in pools or k == "nz_immigration"}
    STATS["chosen"] = {k: [a.id for a in v] for k, v in chosen.items() if not sections[k].get("pool")}
    # 카드로 합쳐진 기사 id 까지 (성적표의 '높은 점수인데 빠진 기사'에서 같은 이슈로 합쳐진 기사는 빼려고)
    STATS["covered"] = sorted(set().union(*(_ids(a) for k, v in chosen.items() if not sections[k].get("pool") for a in v)))
    for key, items in chosen.items():
        log.info("selected %-17s %d", key, len(items))
    return chosen


def must_topics(sec: dict) -> list[tuple[str, list[str]]]:
    """섹션 설정 must: [{topic, keywords}] → [(주제, 키워드)]."""
    return [(str(t.get("topic", "")), [str(x) for x in t.get("keywords", [])]) for t in sec.get("must") or [] if t.get("keywords")]


def _must_hit(a: Article, topic: tuple[str, list[str]]) -> bool:
    """제목·설명에 필수 주제 키워드가 들어 있는지 (한국어는 부분 문자열, 영어는 단어 단위)."""
    text = f"{a.title} {a.description}"
    kws = topic[1]
    return _kw_hits(text, [k for k in kws if k.isascii()]) or any(k in text for k in kws if not k.isascii())


def _min_n(cfg: dict, key: str, default: int) -> int:
    return int(cfg["sections"].get(key, {}).get("min_n", default))


def reader_topics(cfg: dict) -> list[tuple[str, list[str]]]:
    """지면 구성의 '생활 주제' (assembly.topics): weights.high 의 주제 이름 또는 {topic, keywords}."""
    high = {t["topic"]: t["keywords"] for t in (cfg.get("weights") or {}).get("high", [])}
    out = []
    for t in (cfg.get("assembly") or {}).get("topics", []):
        if isinstance(t, dict) and t.get("keywords"):
            out.append((str(t.get("topic", "")), [str(k) for k in t["keywords"]]))
        elif isinstance(t, str) and t in high:
            out.append((t, [str(k) for k in high[t]]))
    return out


def assemble_group(keys: list[str], pools: dict[str, list[Article]], total: int, cfg: dict, used: set[str],
                   seen_titles: list[str] | None = None) -> dict[str, list[Article]]:
    """한 탭 묶음(예: 오클랜드 6개 섹션, 22칸)을 한 번에 구성한다.
    1) 섹션 최소 칸: i 번째 칸은 중요도 assembly.min_scores[i] 이상일 때만 채운다 (약한 기사로 억지로 채우지 않음;
       섹션 설정 min_n·min_score 로 따로 정할 수 있음 — 예: 치안 3칸).
    2) 남은 칸: 묶음 전체에서 효용이 가장 큰 기사부터 (중요도 filler_min_score 이상). 효용 = 정렬 점수
       − 이미 고른 기사와 제목 핵심어가 겹치면 감점 + 아직 안 다룬 생활 주제(집·학교·일자리·생활비·교통·건강·이민)면 가산
       + 좋은 소식이 모자라면 좋은 소식 가산.
    같은 출처(섹션당 MAX_PER_SOURCE)·사건사고·날씨(KIND_CAPS) 상한은 지킨다(최소 칸이 비면 그때만 상한을 푼다).
    used 는 다른 탭에 이미 실린 기사 id — 고른 기사를 더해 돌려준다."""
    from dedupe import similar

    sections = cfg["sections"]
    slots, asm = cfg.get("slots") or {}, cfg.get("assembly") or {}
    min_default = int(slots.get("min_per_section", 2))
    floors = [float(x) for x in asm.get("min_scores", [4, 5])] or [float(MIN_SCORE)]
    filler = float(slots.get("filler_min_score", 5))
    threshold = cfg["dedupe"]["title_similarity"]
    overlap_keys, penalty = int(asm.get("overlap_keys", 2)), float(asm.get("overlap_penalty", 12))
    topic_bonus, good_bonus = float(asm.get("topic_bonus", 6)), float(asm.get("good_bonus", 4))
    topics = reader_topics(cfg)
    gn = cfg.get("good_news") or {}
    want_good = int(gn.get("min_per_tab", 0)) if any(set(keys) & set(t) for t in gn.get("tabs", [])) else 0
    max_n = {k: int(sections[k].get("max_n", sections[k]["top_n"] + 2)) for k in keys}
    cands = {k: sorted((a for a in pools.get(k, []) if a.score >= MIN_SCORE and not a.junk), key=_order, reverse=True) for k in keys}
    chosen: dict[str, list[Article]] = {k: [] for k in keys}
    src = {k: Counter() for k in keys}
    kinds = {k: Counter() for k in keys}
    picked_keys: list[set[str]] = []
    covered: set[str] = set()
    state = {"good": 0}
    topic_cache: dict[int, set[str]] = {}

    def topics_of(a: Article) -> set[str]:
        if id(a) not in topic_cache:
            text = f"{a.title} {a.description}"
            topic_cache[id(a)] = {name for name, kws in topics if _kw_hits(text, kws)}
        return topic_cache[id(a)]

    def ok(a: Article, k: str, relax: bool = False) -> bool:
        if _ids(a) & used or len(chosen[k]) >= max_n[k]:
            return False
        if seen_titles is not None and any(similar(a.title, t, threshold) for t in seen_titles):
            return False
        if relax:
            return True
        sk = _src_key(a)
        if sk and src[k][sk] >= MAX_PER_SOURCE:
            return False
        caps = {} if k in KIND_EXEMPT else KIND_CAPS
        kd = a.kind or "other"
        return not (kd in caps and kinds[k][kd] >= caps[kd])

    def utility(a: Article) -> float:
        u = a.priority or 10.0 * a.score
        ka = _keys(a.title)
        if any(len(ka & kb) >= overlap_keys for kb in picked_keys):
            u -= penalty
        if topics_of(a) - covered:
            u += topic_bonus
        if want_good and state["good"] < want_good and a.tone == "positive":
            u += good_bonus
        return u

    def take(a: Article, k: str) -> None:
        chosen[k].append(a)
        used.update(_ids(a))
        src[k][_src_key(a)] += 1
        kinds[k][a.kind or "other"] += 1
        picked_keys.append(_keys(a.title))
        covered.update(topics_of(a))
        state["good"] += a.tone == "positive"
        if seen_titles is not None:
            seen_titles.append(a.title)

    # 0) 필수 주제 (섹션 설정 must: [{topic, keywords}]) — 예: 한국 부동산은 '정책 변화'·'가격 동향'을 한 건씩 먼저 싣는다.
    #    해당 주제 기사가 있으면(중요도 min_score 이상) 주제마다 한 칸을 보장하고, 이미 고른 기사가 그 주제를 다루면 건너뛴다.
    for k in keys:
        floor = float(sections[k].get("min_score", floors[0]))
        for topic in must_topics(sections[k]):
            if any(_must_hit(a, topic) for a in chosen[k]):
                continue
            for relax in (False, True):
                pool = [a for a in cands[k] if a.score >= floor and _must_hit(a, topic) and ok(a, k, relax)]
                if pool:
                    take(max(pool, key=lambda a: (utility(a), a.published or _EPOCH)), k)
                    break
    # 1) 섹션 최소 칸 (약한 기사로 억지로 채우지 않음)
    for i in range(max(_min_n(cfg, k, min_default) for k in keys)):
        for k in keys:
            if len(chosen[k]) > i or i >= _min_n(cfg, k, min_default):
                continue
            floor = float(sections[k].get("min_score", floors[min(i, len(floors) - 1)]))
            for relax in (False, True):
                pool = [a for a in cands[k] if a.score >= floor and ok(a, k, relax)]
                if pool:
                    take(max(pool, key=lambda a: (utility(a), a.published or _EPOCH)), k)
                    break
    # 2) 남은 칸: 묶음 전체에서 효용이 큰 기사부터
    while sum(len(v) for v in chosen.values()) < total:
        best, best_k, best_u = None, None, None
        for k in keys:
            for a in cands[k]:
                if a.score < filler or not ok(a, k):
                    continue
                u = (utility(a), a.published or _EPOCH, -len(chosen[k]))
                if best_u is None or u > best_u:
                    best, best_k, best_u = a, k, u
        if best is None:
            break
        take(best, best_k)
    for k in keys:
        chosen[k].sort(key=_order, reverse=True)
    return chosen


def _clone_to(a: Article, section: str) -> Article:
    return replace(a, section=section, extra_sources=list(a.extra_sources), related=list(a.related),
                   merged_ids=list(a.merged_ids))
