"""선별: 섹션별 중요도(1~10)를 매기고 상위 N건을 고른다.

AI(기본 Gemini 무료 등급)가 있으면 한국·뉴질랜드 후보를 한 번에 채점한다 — 보통 요청 1회(llm.combined_rank).
이슈 묶기(같은 사건·후속 기사)도 같은 호출의 same_as 로 처리해 별도 묶기 호출을 하지 않는다(llm.regroup_call 로 되살릴 수 있음).
없거나(--no-llm) 실패하면 키워드·출처수 기반 휴리스틱.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from collections import defaultdict
from datetime import datetime, timezone

from common import ROOT, Article, log
from dedupe import dedupe

FAILED = False  # 이번 실행에서 AI 선별이 실패해 휴리스틱으로 대체된 묶음이 있었는지 (main.py 가 degraded 판단에 사용)
MIN_SCORE = 3  # 이 점수 미만(스포츠 결과·가십 등)은 자리가 남아도 싣지 않음

RANK_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "score": {"type": "integer"},
                    "immigration": {"type": "boolean"},
                    "auckland": {"type": "boolean"},
                    "same_as": {"type": "string"},
                    "junk": {"type": "boolean"},
                    "radar": {"type": "integer"},
                    "category": {"type": "string"},
                    "nz_related": {"type": "boolean"},
                    "akl_topic": {"type": "string"},
                    "kind": {"type": "string"},
                    "tone": {"type": "string", "enum": ["positive", "neutral", "negative"]},
                },
                "required": ["id", "score", "immigration", "auckland", "same_as", "junk", "radar", "category", "nz_related", "akl_topic", "kind", "tone"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scores"],
    "additionalProperties": False,
}

KR_CRITERIA = """한국 독자 기준으로 중요도를 매기세요.
- 높음: 전국적 영향, 다수 언론이 보도한 사건, 정책·제도 변화, 경제 지표·시장 급변, 대형 사고·재난
- 낮음: 단순 홍보·행사 안내, 지역 단신, 같은 내용의 반복 기사, 칼럼·사설, 낚시성 제목
- 해외(국제) 기사: 전쟁·외교·주요국 선거·무역·세계 금리처럼 한국·뉴질랜드에도 파급이 큰 것은 6~9점, 해외 단순 사건사고·가십은 1~3점.
- 기술·과학 기사: AI·반도체·빅테크·우주·의학 연구의 큰 진전, 기술 규제·정책은 6~9점, 신제품 홍보·게임·단순 리뷰·코인 시세는 1~3점."""

KR_CATEGORY_RULE = """- category: [KR] 기사 분류 — "politics"(정치: 국회·정당·대통령실·선거·한국 정부의 외교·안보), "economy"(경제: 금리·물가·증시·부동산·기업·고용),
  "society"(사회: 사건사고·법원·교육·복지·날씨·노동), "entertainment"(연예·방송·스포츠 스타), "world"(국제: 외국 정부·전쟁·해외 경제·해외 사건),
  "tech"(기술·과학: AI·반도체·IT 기업·통신·우주·의학 연구). 실린 피드와 상관없이 내용으로 정하세요."""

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
    high = "\n".join(f"  - {t['topic']}: {', '.join(t['keywords'][:8])}" for t in w["high"])
    low = "\n".join(f"  - {t['topic']}: {', '.join(t['keywords'][:6])}" for t in w["low"])
    return f"""뉴질랜드 이민을 준비하는 한국인 관점에서 중요도를 매기세요.
- 가중치 높음 (7~10점 후보):
{high}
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


def _system_prompt(cfg: dict, region: str) -> str:
    criteria = KR_CRITERIA if region == "kr" else _nz_criteria(cfg)
    return f"""당신은 뉴스 편집자입니다. 주어진 기사 목록의 각 항목에 1~10 정수 중요도를 매깁니다.
{criteria}
- immigration: 비자·이민·영주권·시민권·이민 정책/통계와 직접 관련 있으면 true, 아니면 false.
{AUCKLAND_RULE if region == "nz" else '- auckland: 항상 false.'}
{JUNK_RULE}
{_radar_rule(cfg) if region == "nz" else '- radar: 항상 0.'}
{CATEGORY_RULE if region == "nz" else KR_CATEGORY_RULE}
{KIND_RULE}
{TONE_RULE}
{NZ_RELATED_RULE if region == "nz" else '- nz_related: 항상 true.'}
{AKL_TOPIC_RULE if region == "nz" else '- akl_topic: 항상 빈 문자열 "".'}
- same_as: 목록의 다른 항목과 같은 사건이거나 같은 이슈의 후속·관련 기사이면(예: 같은 병원 인력난을 다룬 여러 기사,
  같은 기상 악화의 지역별 피해, 같은 비자 정책을 다룬 국내외 보도, 같은 인물의 사연, 같은 사건의 추적·체포·기소·재판 단계처럼
  장소·인물이 같은 사건사고 보도) 그 묶음에서 가장 대표적인 기사의 id,
  아니면 빈 문자열 "". 대표 기사 자신은 "".
목록의 모든 id 에 대해 정확히 한 번씩 점수를 반환하세요."""


SAME_AS_RULE = """- same_as: 목록의 다른 항목과 같은 사건이거나 같은 이슈의 후속·관련 기사이면(예: 같은 병원 인력난을 다룬 여러 기사,
  같은 기상 악화의 지역별 피해, 같은 비자 정책을 다룬 국내외 보도, 같은 인물의 사연, 같은 사건의 추적·체포·기소·재판 단계처럼
  장소·인물이 같은 사건사고 보도) 그 묶음에서 가장 대표적인 기사의 id,
  아니면 빈 문자열 "". 대표 기사 자신은 "". 한 묶음의 모든 기사는 같은 대표 id 를 가리키게 하세요(묶음이 둘로 갈라지지 않게).
  중요도가 높아 상위에 오를 만한 기사끼리는 특히 빠짐없이 묶으세요. 서로 다른 지역([KR]/[NZ]) 기사끼리는 묶지 않습니다."""


def _combined_system_prompt(cfg: dict) -> str:
    """한국·뉴질랜드 기사를 한 번에 채점하는 프롬프트. 각 기사 줄 맨 앞의 [KR]/[NZ] 가 적용할 규칙을 정한다."""
    return f"""당신은 뉴스 편집자입니다. 주어진 기사 목록의 각 항목에 1~10 정수 중요도를 매깁니다.
각 줄 맨 앞의 [KR] 또는 [NZ] 는 그 기사의 지역이며, 지역마다 아래 규칙을 따로 적용하세요.

## [KR] 기사
{KR_CRITERIA}
{KR_CATEGORY_RULE}
- auckland 는 false, radar 는 0, nz_related 는 true, akl_topic 은 "" 로 고정.

## [NZ] 기사
{_nz_criteria(cfg)}
{AUCKLAND_RULE}
{_radar_rule(cfg)}
{CATEGORY_RULE}
{NZ_RELATED_RULE}
{AKL_TOPIC_RULE}

## 모든 기사 공통
- immigration: 비자·이민·영주권·시민권·이민 정책/통계와 직접 관련 있으면 true, 아니면 false.
{KIND_RULE}
{TONE_RULE}
{JUNK_RULE}
{SAME_AS_RULE}
목록의 모든 id 에 대해 정확히 한 번씩 점수를 반환하세요."""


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
    """뉴질랜드·오클랜드 탭용 해외 기사 판별 (예: 'Sydney man charged…', 'Melbourne school bus driver dies…').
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
    return _marker_hits(title, places) or bool(WORLD_PATH.search(a.url or ""))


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


KR_CATEGORIES = ("politics", "economy", "society", "entertainment", "world", "tech")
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

def _heuristic_fill(a: Article, cfg: dict, region: str, now: datetime) -> None:
    a.score, a.is_immigration = heuristic_score(a, cfg, region, now)
    a.is_auckland = region == "nz" and heuristic_auckland(a, cfg)
    a.radar_score = heuristic_radar(a, cfg) if region == "nz" else 0
    a.category = heuristic_category(a, cfg) if region == "nz" else ""
    a.akl_topic = heuristic_akl_topic(a, cfg) if region == "nz" else ""
    a.kind = heuristic_kind(a)
    a.tone = heuristic_tone(a)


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


def score_regions(by_region: dict[str, list[Article]], cfg: dict, llm, now: datetime) -> None:
    """한국·뉴질랜드 후보를 한 번에 채점한다(요청 1회). 후보가 rank_batch_size 를 넘으면 그만큼 나눠서 보낸다.
    AI 가 없거나(--no-llm) 실패한 묶음은 휴리스틱. llm.combined_rank: false 면 예전처럼 지역별로 따로 보낸다."""
    regions = [r for r, items in by_region.items() if items]
    if not regions:
        return
    if llm is None or len(regions) == 1 or not cfg["llm"].get("combined_rank", True):
        for region in regions:
            score_articles(by_region[region], cfg, region, llm, now)
        return
    # 같은 기사가 여러 섹션에 있으면 id 가 같다 → 한 번만 보내고 점수는 모두에 적용
    by_id: dict[str, list[tuple[str, Article]]] = defaultdict(list)
    for region in regions:
        for a in by_region[region]:
            by_id[a.id].append((region, a))
    unique = [group[0] for group in by_id.values()]
    system = _combined_system_prompt(cfg)
    batch = int(cfg["llm"].get("rank_batch_size", 420))
    for start in range(0, len(unique), batch):
        chunk = unique[start:start + batch]
        user = "기사 목록 ([지역] id | 출처 | 제목 — 설명):\n" + "\n".join(f"[{region.upper()}] {_line(a)}" for region, a in chunk)
        scored: dict[str, dict] = {}
        try:
            out = llm.json_call(task="rank", system=system, user=user, schema=RANK_SCHEMA, max_tokens=48000)
            for row in out.get("scores", []):
                if row.get("id") in by_id:
                    scored[row["id"]] = row
        except Exception as e:  # noqa: BLE001 — 선별 실패 시 휴리스틱으로 대체
            global FAILED
            FAILED = True
            log.warning("rank AI failed (%s); falling back to heuristic for %d items", e, len(chunk))
        for _, rep in chunk:
            row = scored.get(rep.id)
            for region, a in by_id[rep.id]:
                if row is None:  # 모델이 빠뜨린 항목·실패한 배치는 휴리스틱
                    _heuristic_fill(a, cfg, region, now)
                else:
                    _apply_row(a, row, cfg, region, by_id)


def score_articles(items: list[Article], cfg: dict, region: str, llm, now: datetime) -> None:
    if not items:
        return
    if llm is None:
        for a in items:
            _heuristic_fill(a, cfg, region, now)
        return
    system = _system_prompt(cfg, region)
    # 같은 기사가 여러 섹션에 있으면 id 가 같다 → 한 번만 보내고 점수는 모두에 적용
    by_id: dict[str, list[Article]] = defaultdict(list)
    for a in items:
        by_id[a.id].append(a)
    unique = [group[0] for group in by_id.values()]
    batch = int(cfg["llm"].get("rank_batch_size", 200))
    for start in range(0, len(unique), batch):
        chunk = unique[start:start + batch]
        user = "기사 목록 (id | 출처 | 제목 — 설명):\n" + "\n".join(_line(a) for a in chunk)
        scored: dict[str, dict] = {}
        try:
            out = llm.json_call(task="rank", system=system, user=user, schema=RANK_SCHEMA, max_tokens=32000)
            for row in out.get("scores", []):
                if row.get("id") in by_id:
                    scored[row["id"]] = row
        except Exception as e:  # noqa: BLE001 — 선별 실패 시 휴리스틱으로 대체
            global FAILED
            FAILED = True
            log.warning("rank AI failed (%s); falling back to heuristic for %d items", e, len(chunk))
        for rep in chunk:
            row = scored.get(rep.id)
            for a in by_id[rep.id]:
                if row is None:  # 모델이 빠뜨린 항목·실패한 배치는 휴리스틱
                    _heuristic_fill(a, cfg, region, now)
                else:
                    _apply_row(a, row, cfg, region, by_id)


def _preselect(items: list[Article], limit: int, reserved_feeds: set[str] = frozenset(),
               relevance=None) -> list[Article]:
    """비용 상한: 키워드 관련도(relevance) → 여러 곳이 보도한 기사 → 최신 기사 순으로 candidate_limit 건만 채점.
    관련도로 먼저 거르면 후보를 줄여도 이민·주거·생활비 기사가 밀려나지 않고, 스포츠·연예성 기사가 먼저 빠진다.
    reserve: true 인 피드(예: 초등학교 교육 피드)의 기사는 출처가 1곳이어도 밀려나지 않게 항상 포함."""
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    ranked = sorted(items, key=lambda a: (relevance(a) if relevance else 0, len(a.sources), a.published or epoch), reverse=True)
    picked = ranked[:limit]
    per_feed: dict[str, int] = defaultdict(int)
    extra = []
    for a in ranked[limit:]:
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
        members.sort(key=lambda x: (x.score, len(x.sources)), reverse=True)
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
                       key=lambda x: (x[0].score, len(x[0].sources)), reverse=True)
        added = []
        for a, k in cands:
            if have >= want:
                break
            if _ids(a) & used:
                continue
            if cap is not None and sum(len(chosen[g]) for g in group_keys) >= cap:
                # 같은 섹션에서 바꾸면 그 섹션 칸 수는 그대로라 최소 칸 제한에 걸리지 않는다
                victims = [(v.score, len(v.sources), vk, v) for vk in keys for v in chosen[vk]
                           if v.tone != "positive" and v.score < 8 and len(chosen[vk]) + (vk == k) > min_keep]
                if victims:
                    _, _, vk, v = min(victims, key=lambda x: (x[0], x[1]))
                    chosen[vk].remove(v)
                    log.info("good news: '%s' (%s, %d점) → '%s' (%s, %d점)", v.title[:50], vk, v.score, a.title[:50], k, a.score)
            chosen[k].append(a)
            chosen[k].sort(key=lambda x: (x.score, len(x.sources)), reverse=True)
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
        members.sort(key=lambda x: (x.score, len(x.sources)), reverse=True)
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
    window = lambda items, n: sorted(items, key=lambda a: (a.score, len(a.sources)), reverse=True)[: n * 2]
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


def _top(items: list[Article], n: int) -> list[Article]:
    ranked = sorted(items, key=lambda a: (a.score, len(a.sources)), reverse=True)
    return _diverse([a for a in ranked if a.score >= MIN_SCORE], n)


KIND_CAPS: dict[str, int] = {}   # config diversity.kind_caps (select 에서 설정) — 예: 사건사고 2건·날씨 1건
KIND_EXEMPT: set[str] = set()    # 쏠림 제한을 안 받는 섹션 (예: 오클랜드 치안)


def _pick(items: list[Article], n: int, key: str) -> list[Article]:
    """순위대로 n 건 후보: 같은 출처는 MAX_PER_SOURCE 건, 같은 성격(사건사고·날씨)은 KIND_CAPS 건까지.
    제한 때문에 3건도 못 채우면 그때만 밀린 기사로 채운다(빈 섹션 방지)."""
    ranked = sorted((a for a in items if a.score >= MIN_SCORE), key=lambda a: (a.score, len(a.sources)), reverse=True)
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


def _top_radar(items: list[Article], n: int, min_radar: int) -> list[Article]:
    """이민 레이더: 독자 프로필 관련도 우선, 같으면 중요도. 같은 출처는 하루 최대 MAX_PER_SOURCE 건."""
    ranked = sorted(items, key=lambda a: (a.radar_score, a.score, len(a.sources)), reverse=True)
    return _diverse([a for a in ranked if a.radar_score >= min_radar and a.score >= MIN_SCORE and not a.junk], n)


def _ids(a: Article) -> set[str]:
    return {a.id, *a.merged_ids}


def select(articles: list[Article], cfg: dict, llm=None, now: datetime | None = None, recent: dict | None = None) -> dict[str, list[Article]]:
    global FAILED, MAX_PER_SOURCE, KIND_CAPS, KIND_EXEMPT
    FAILED = False
    div = cfg.get("diversity") or {}
    MAX_PER_SOURCE = int(div.get("max_per_source", 2))
    KIND_CAPS = {k: int(v) for k, v in (div.get("kind_caps") or {}).items()}
    KIND_EXEMPT = set(div.get("kind_cap_exempt") or [])
    now = now or datetime.now(timezone.utc)
    sections = cfg["sections"]
    articles = apply_exclusions(articles, cfg)  # 개인 사연·매물·광고성 기사 (키워드·출처)
    nz_pools = {k for k, s in sections.items() if s.get("pool") and s["region"] == "nz"}
    # 뉴질랜드·오클랜드 탭: 해외 기사(시드니·멜버른 사건 등)와 지난 며칠 브리핑에 이미 실린 기사는 채점 전에 뺀다
    foreign = [a for a in articles if a.section in nz_pools and foreign_news(a, cfg)]
    foreign_ids = {id(a) for a in foreign}
    repeat = [a for a in articles if recent and a.section in nz_pools and id(a) not in foreign_ids and recent_repeat(a, recent)]
    if foreign or repeat:
        drop = {id(a) for a in foreign + repeat}
        articles = [a for a in articles if id(a) not in drop]
        if foreign:
            log.info("dropped %d foreign story(ies) from NZ/Auckland (e.g. %s)", len(foreign), "; ".join(a.title[:40] for a in foreign[:3]))
        if repeat:
            log.info("dropped %d story(ies) already in recent briefs (e.g. %s)", len(repeat), "; ".join(a.title[:40] for a in repeat[:3]))
    by_section: dict[str, list[Article]] = defaultdict(list)
    for a in articles:
        by_section[a.section].append(a)

    # 섹션별 후보를 추린 뒤, 같은 지역(kr/nz) 후보를 한꺼번에 채점해 요청 수를 최소화
    by_region: dict[str, list[Article]] = defaultdict(list)
    for key, sec in sections.items():
        if sec.get("from"):  # 카테고리 섹션(nz_society 등)은 묶음(nz_national)에서 나중에 나눔
            continue
        reserved = {f["id"] for f in cfg.get("feeds", []) if f.get("reserve") and f["section"] == key}
        relevance = lambda a, region=sec["region"]: heuristic_score(a, cfg, region, now)[0]
        by_section[key] = _preselect(by_section.get(key, []), sec.get("candidate_limit", 80), reserved, relevance)
        by_region[sec["region"]].extend(by_section[key])
    score_regions(by_region, cfg, llm, now)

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
    from dedupe import similar

    slots = cfg.get("slots") or {}
    slot_groups = [g for g in slots.get("groups", []) if g.get("sections")]
    slot_of = {k for g in slot_groups for k in g["sections"]}
    # 날씨 특보 섹션(weather: true)이 있으면 날씨 기사는 뉴스 목록 대신 그 섹션으로 → 화면의 날씨 카드에 한 줄로
    weather_routed = any(s.get("weather") for s in sections.values())
    pools: dict[str, list[Article]] = {}   # 섹션별 후보 (좋은 소식 보충용)
    kr_used: list[Article] = []  # 한국: 같은 기사가 여러 카테고리(예: 경제·정치)에 나오지 않게, 앞 카테고리 우선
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
        if sec["region"] == "kr":
            used_ids = set().union(*(_ids(x) for x in kr_used)) if kr_used else set()
            items = [a for a in items if not (_ids(a) & used_ids)
                     and not any(similar(a.title, x.title, threshold) for x in kr_used)]
        grouped = key in slot_of
        chosen[key] = _pick(items, sec.get("max_n", sec["top_n"] + 2) if grouped else sec["top_n"], key)
        if sec["region"] == "kr":
            kr_used.extend(chosen[key])
    # 칸 나누기: 묶음(slots.groups)마다 그날 중요도로 섹션별 건수를 정한다
    for g in slot_groups:
        keys = [k for k in g["sections"] if k in chosen]
        if not keys:
            continue
        total = int(g.get("total", sum(sections[k]["top_n"] for k in keys)))
        alloc = allocate({k: chosen[k] for k in keys}, total, int(g.get("min", slots.get("min_per_section", 2))),
                         {k: int(sections[k].get("max_n", sections[k]["top_n"] + 2)) for k in keys},
                         int(slots.get("filler_min_score", 5)))
        for k in keys:
            chosen[k] = chosen[k][:alloc[k]]
        log.info("slots %s: %s (total %d)", "/".join(keys), " ".join(f"{k.split('_', 1)[1]}={alloc[k]}" for k in keys), sum(alloc.values()))
    ensure_good_news(chosen, pools, cfg)
    # 묶음 섹션(nz_national)은 출력하지 않지만, 로그·점검용으로 카테고리 섹션들의 합을 담아 둔다
    for key, sec in sections.items():
        if sec.get("pool"):
            chosen[key] = [a for k, s in sections.items() if s.get("from") == key for a in chosen.get(k, [])]
    chosen = {k: chosen[k] for k in sections}
    for key, items in chosen.items():
        log.info("selected %-17s %d", key, len(items))
    return chosen


def _clone_to(a: Article, section: str) -> Article:
    return replace(a, section=section, extra_sources=list(a.extra_sources), related=list(a.related),
                   merged_ids=list(a.merged_ids))
