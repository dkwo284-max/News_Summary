"""요약: 지역(kr / nz)별로 AI 를 한 번씩 호출해 한국어 제목·3줄 요약·이민자 관점·태그·섹션별 한 줄 브리핑을 만든다.

원문 본문은 요약 입력으로만 잠깐 쓰고 저장하지 않는다(저작권).
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import httpx

from common import Article, log

MAX_LINE = 80
NO_LLM_NOTE = "(AI 요약 없이 RSS 원문 설명을 그대로 표시)"

TAG_VOCAB = "비자, 이민, 영주권, 고용, 임금, 주거, 렌트, 금리, 물가, 환율, 교육, 의료, 치안, 날씨, 재난, 교통, 경제, 증시, 부동산, 정치, 사회, 사건사고, 연예, 방송, 스포츠, 기술"

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "briefings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"section": {"type": "string"}, "briefing": {"type": "string"}, "briefing_en": {"type": "string"}},
                "required": ["section", "briefing", "briefing_en"],
                "additionalProperties": False,
            },
        },
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "title_ko": {"type": "string"},
                    "summary_ko": {"type": "array", "items": {"type": "string"}},
                    "why_it_matters": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "number": {"type": "string"},
                    "number_label": {"type": "string"},
                    "title_en": {"type": "string"},
                    "summary_en": {"type": "array", "items": {"type": "string"}},
                    "why_en": {"type": "string"},
                    "number_label_en": {"type": "string"},
                },
                "required": ["id", "title_ko", "summary_ko", "why_it_matters", "tags", "number", "number_label", "title_en", "summary_en", "why_en", "number_label_en"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["briefings", "items"],
    "additionalProperties": False,
}


def _system_prompt(region: str, sections: dict[str, str], profile: str = "") -> str:
    reader = f"독자: {profile}\n" if profile and region == "nz" else ""
    why = (
        "- why_it_matters: 이 독자에게 이 기사가 갖는 의미를 한 문장(60자 이내)으로. 비자·취업·영주권 관련이면 "
        "독자의 다음 단계(졸업 후 비자, 취업비자, 영주권 등)에 어떤 영향인지 구체적으로. 직접 관련이 적으면 "
        "오클랜드 생활·비용·안전 측면의 함의를. 추측성 단정은 피하세요."
        if region == "nz"
        else "- why_it_matters: 빈 문자열(\"\")로 두세요."
    )
    place = (
        "- 지역 표기(오클랜드 치안): 주택 침입·주택강도(home invasion)·침입 절도(burglary)·무장 강도 같은 주거지 범죄 기사는 "
        "summary_ko 첫 줄에 발생 지역(동네·구역 이름, 예: '마누레와', '노스쇼어 브라운스 베이')을 반드시 넣으세요. "
        "기사에 지역이 없으면 '지역 미공개'라고 쓰고, 지어내지 마세요. 피해자·용의자의 인종·국적은 기사에 적혀 있어도 요약에 쓰지 마세요."
        if region == "nz"
        else ""
    )
    sec_list = ", ".join(f"{k}({v})" for k, v in sections.items())
    return f"""당신은 한국어 아침 뉴스 브리핑 편집자입니다. 이번 묶음의 섹션: {sec_list}.
{reader}
각 기사에 대해 다음을 작성하세요.
- title_ko: 자연스러운 한국어 제목 (영어 기사는 번역, 40자 이내, 낚시성 표현 제거)
- summary_ko: 정확히 3줄. 각 줄은 80자 이내의 완결된 문장. 핵심 사실 → 배경/수치 → 전망/영향 순서.
  [같은 이슈의 관련 기사]가 있으면 그 흐름까지 아울러 이슈 전체를 요약하세요(제목에 없는 사실은 만들지 말 것).
{why}
{place}
- tags: 1~3개. 가능하면 다음 중에서: {TAG_VOCAB}
- number / number_label: 기사에서 가장 중요한 수치 하나(단위 포함, 12자 이내. 예: "2.25%", "주 650달러", "3만 2천 명")와
  그 수치가 무엇인지(14자 이내. 예: "기준금리", "오클랜드 중위 렌트"). 기사에 뚜렷한 수치가 없으면 둘 다 빈 문자열("")로 두세요.
그리고 각 섹션마다 그 섹션 기사들을 아우르는 '오늘의 한 줄 브리핑'을 60자 이내 한 문장으로 쓰세요
(briefings 배열에 section 키와 함께, 기사가 있는 섹션만).
영어판(앱의 English 화면용, 같은 사실만): title_en(자연스러운 영어 제목 90자 이내. 원문이 영어면 원제목을 다듬어 쓰고, 한국 기사는 번역),
summary_en(summary_ko 3줄과 같은 내용의 영어 3줄, 각 150자 이내), why_en(why_it_matters 의 영어, 비어 있으면 ""),
number_label_en(number_label 의 영어, 비어 있으면 ""), briefings 의 briefing_en(그 섹션 한 줄 브리핑의 영어 한 문장, 120자 이내).
한국 고유명사는 영어로 통용되는 표기(예: 이재명 → Lee Jae-myung, 국민의힘 → People Power Party)를 쓰세요.
규칙: 주어진 제목·설명·본문 발췌에 있는 사실만 사용하고, 없는 수치나 인용을 만들지 마세요.
입력의 모든 id 를 한 번씩 반환하세요."""


# ── 본문 발췌 ───────────────────────────────────────────────

def _extract_one(client: httpx.Client, a: Article, limit: int) -> None:
    if "news.google.com" in a.url:  # 리다이렉트가 JS 기반이라 본문 추출 불가 → RSS 정보만 사용
        return
    try:
        import trafilatura

        r = client.get(a.url)
        r.raise_for_status()
        text = trafilatura.extract(r.text, include_comments=False, include_tables=False) or ""
        a.excerpt = re.sub(r"\s+", " ", text)[:limit]
    except Exception as e:  # noqa: BLE001
        log.debug("excerpt failed %s: %s", a.url, e)


def attach_excerpts(chosen: dict[str, list[Article]], cfg: dict) -> None:
    fcfg = cfg["fetch"]
    if not fcfg.get("extract_body", True):
        return
    articles = [a for items in chosen.values() for a in items]
    with httpx.Client(timeout=fcfg["timeout_seconds"], headers={"User-Agent": fcfg["user_agent"]}, follow_redirects=True) as client:
        with ThreadPoolExecutor(max_workers=8) as pool:
            # 한국 기사는 영향 분석·위치 추출을 하지 않아 짧은 발췌로 충분하다 (입력 글자 수 절감)
            kr = {a.id for k, items in chosen.items() if cfg["sections"].get(k, {}).get("region") == "kr" for a in items}
            list(pool.map(lambda a: _extract_one(client, a, fcfg.get("body_chars_kr", 800) if a.id in kr else fcfg.get("body_chars", 1500)), articles))
    log.info("excerpts: %d/%d articles", sum(1 for a in articles if a.excerpt), len(articles))


# ── 후처리 ─────────────────────────────────────────────────

def clamp_line(s: str, limit: int = MAX_LINE) -> str:
    s = re.sub(r"\s+", " ", s).strip().lstrip("-•·").strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+|(?<=다\.)\s*", text)
    return [p.strip() for p in parts if p and p.strip()]


# 카드의 '고른 이유' 한 줄: AI 4축 [관련, 범위, 새로움, 쓸모](각 0~3) 중 강한 축 최대 2개 (AI 요청 없음).
# 중요도·보도 언론사 수는 카드 윗줄에 이미 있으므로 여기서는 '왜 이 기사인지'만.
PICK_PHRASES = (
    ("내 생활과 직결", "Directly affects you", "생활과 관련", "Relevant to you"),
    ("많은 사람에게 영향", "Affects many people", "여러 사람에게 영향", "Affects a fair number of people"),
    ("새로 나온 발표·결정", "New announcement or decision", "새로운 전개", "New development"),
    ("할 일·기한이 있음", "Something to act on", "알아두면 쓸모", "Useful to know"),
)


def pick_reason(a: Article) -> tuple[str, str]:
    """('고른 이유' 한국어, 영어). 4축이 없거나(규칙 선별) 두드러진 축이 없으면 빈 문자열."""
    ko, en = [], []
    if a.radar_score >= 7:
        ko.append(f"이민 관련도 {a.radar_score}/10")
        en.append(f"Immigration relevance {a.radar_score}/10")
    axes = list(a.axes or [])
    if len(axes) == 4:
        for i in sorted(range(4), key=lambda i: (-axes[i], i)):
            if axes[i] < 2 or len(ko) >= 2:
                break
            k3, e3, k2, e2 = PICK_PHRASES[i]
            ko.append(k3 if axes[i] >= 3 else k2)
            en.append(e3 if axes[i] >= 3 else e2)
    return " · ".join(ko), " · ".join(en)


def _item_dict(a: Article, *, title_ko: str, summary: list[str], why: str, tags: list[str], region: str, figure: tuple[str, str] = ("", ""),
               en: dict | None = None) -> dict:
    lines = [clamp_line(s) for s in summary if s and s.strip()][:3] or [clamp_line(a.title)]
    item = {
        "id": a.id,
        "title_ko": title_ko.strip() or a.title,
        "summary_ko": lines,
        "tags": [t.strip() for t in tags if t.strip()][:3],
        "importance": int(max(1, min(10, round(a.score or 1)))),
        "sources": [s.to_dict() for s in a.sources],
        "original_title": a.title,
        "published_at": a.published.isoformat(timespec="minutes") if a.published else None,
    }
    if region == "nz":
        item["why_it_matters"] = clamp_line(why or "", 120)
    num, label = (str(x or "").strip() for x in figure)
    if num and label and re.search(r"\d", num) and len(num) <= 16:  # 오늘의 숫자: 숫자가 들어 있고 짧을 때만
        item["figure"] = {"v": num, "l": clamp_line(label, 20)}
    if a.radar_score:
        item["radar"] = int(a.radar_score)  # 이민 레이더 관련도 (중요 알림 판단용)
    if a.tone in ("positive", "neutral", "negative"):
        item["tone"] = a.tone  # 논조: positive 면 화면에 '좋은 소식' 표시
    if len(a.axes or []) == 4:
        item["axes"] = [int(x) for x in a.axes]   # AI 4축 [관련, 범위, 새로움, 쓸모] — 복구(다시 요약)·성적표용
    pk, pe = pick_reason(a)
    if pk:
        item["pick"], item["pick_en"] = pk, pe   # 카드의 '고른 이유' (영어 화면은 pick_en)
    # 영어판(English 화면): 화면이 xxx_en 을 xxx 대신 쓴다
    en = en or {}
    t_en = str(en.get("title") or "").strip()
    s_en = [clamp_line(x, 170) for x in (en.get("summary") or []) if str(x).strip()][:3]
    if t_en:
        item["title_en"] = clamp_line(t_en, 110)
    if s_en:
        item["summary_en"] = s_en
    if region == "nz" and str(en.get("why") or "").strip():
        item["why_it_matters_en"] = clamp_line(en["why"], 180)
    if "figure" in item and str(en.get("label") or "").strip():
        item["figure"]["l_en"] = clamp_line(en["label"], 30)
    return item


def offline_item(a: Article, region: str, cfg: dict) -> dict:
    sentences = [x for x in (_split_sentences(a.description) if a.description else []) if len(x) >= 8]
    tags = []
    if region == "nz":
        from rank import _kw_hits

        for t in cfg["weights"]["high"]:
            if _kw_hits(f"{a.title} {a.description}", t["keywords"]):
                tags.append(t["topic"].split("/")[0].split("·")[0])
    return _item_dict(
        a,
        title_ko=a.title,
        summary=sentences[:3] or [a.title],
        why=NO_LLM_NOTE if region == "nz" else "",
        tags=tags,
        region=region,
        en={"title": a.title, "summary": sentences[:3]} if region != "kr" else None,   # 뉴질랜드 기사는 원문이 영어
    )


def _input_block(a: Article, keys: list[str]) -> str:
    parts = [f"[id] {a.id}", f"[섹션] {', '.join(keys)}", f"[출처] {', '.join(s.name for s in a.sources)}", f"[제목] {a.title}"]
    if a.published:
        parts.append(f"[시각] {a.published.isoformat(timespec='minutes')}")
    if a.description:
        parts.append(f"[설명] {a.description}")
    if a.related:
        parts.append("[같은 이슈의 관련 기사] " + " / ".join(a.related[:5]))
    if a.excerpt:
        parts.append(f"[본문 발췌] {a.excerpt}")
    return "\n".join(parts)


def _offline_sections(keys: list[str], chosen: dict[str, list[Article]], cfg: dict, briefing: str, error: str | None = None) -> dict:
    out = {}
    for k in keys:
        sec = cfg["sections"][k]
        items = chosen.get(k, [])
        out[k] = {"label": sec["label"], "briefing": briefing if items else "오늘은 이 섹션에 새 소식이 없습니다.",
                  "items": [offline_item(a, sec["region"], cfg) for a in items]}
        if error and items:
            out[k]["error"] = error
    return out


def summarize_region(region: str, keys: list[str], chosen: dict[str, list[Article]], cfg: dict, llm) -> dict[str, dict]:
    """한 지역의 여러 섹션을 AI 요청 1회로 요약한다."""
    if llm is None:
        return _offline_sections(keys, chosen, cfg, NO_LLM_NOTE)

    # 같은 기사가 여러 섹션(예: 뉴질랜드 + 이민 레이더)에 있으면 한 번만 보낸다
    unique: dict[str, tuple[Article, list[str]]] = {}
    for k in keys:
        for a in chosen.get(k, []):
            unique.setdefault(a.id, (a, []))[1].append(k)
    if not unique:
        return _offline_sections(keys, chosen, cfg, "")

    labels = {k: cfg["sections"][k]["label"] for k in keys}
    # 탭(섹션 묶음)별로 따로 요청한다: 한 묶음이 과부하(503)·시간 초과로 실패해도 다른 탭은 요약된 채로 남고,
    # 복구도 실패한 탭만 다시 한다. 묶음은 config llm.summary_groups (없으면 지역 전체를 기사 수로 나눔).
    pairs = list(unique.values())
    groups = [[k for k in g if k in keys] for g in cfg.get("llm", {}).get("summary_groups", [])]
    groups = [g for g in groups if g]
    rest = [k for k in keys if not any(k in g for g in groups)]
    if rest and groups:
        groups.append(rest)
    chunks = []
    if not groups:  # 묶음 설정이 없으면 기사 수 기준(summary_chunk)으로 나눈다
        size = max(1, int(cfg.get("llm", {}).get("summary_chunk", 24)))
        n = -(-len(pairs) // size)
        per = -(-len(pairs) // n)
        chunks = [pairs[i:i + per] for i in range(0, len(pairs), per)]
    for g in groups:
        seen: dict[str, tuple[Article, list[str]]] = {}
        for k in g:
            for a in chosen.get(k, []):
                seen.setdefault(a.id, (a, []))[1].append(k)
        if seen:
            chunks.append(list(seen.values()))
    rows: dict = {}
    briefings: dict[str, str] = {}
    briefings_en: dict[str, str] = {}
    failed_ids: set[str] = set()
    last_err = ""
    for chunk in chunks:
        ks = [k for k in keys if any(k in sec_keys for _, sec_keys in chunk)]
        user = "\n\n---\n\n".join(_input_block(a, sk) for a, sk in chunk)
        try:
            out = llm.json_call(task="summary", system=_system_prompt(region, {k: labels[k] for k in ks}, cfg.get("profile", {}).get("summary", "")), user=user,
                                schema=SUMMARY_SCHEMA, max_tokens=32000)
        except Exception as e:  # noqa: BLE001 — 실패해도 원문 정보로 페이지는 생성
            log.error("summary AI failed for %s tab %s (%d articles): %s", region, ",".join(ks), len(chunk), e)
            failed_ids.update(a.id for a, _ in chunk)
            last_err = str(e)[:300]
            continue
        rows.update({row.get("id"): row for row in out.get("items", [])})
        for bq in out.get("briefings", []):
            sec, text = bq.get("section"), bq.get("briefing", "")
            if text and not briefings.get(sec):
                briefings[sec] = text
                if str(bq.get("briefing_en") or "").strip():
                    briefings_en[sec] = bq["briefing_en"]
    failed_ids -= set(rows)   # 다른 탭에서 이미 요약된 기사는 실패로 보지 않는다
    if len(failed_ids) == len(pairs):
        return _offline_sections(keys, chosen, cfg, "요약 생성에 실패해 원문 정보를 표시합니다.", last_err)

    result = {}
    for k in keys:
        sec_region = cfg["sections"][k]["region"]
        items = []
        for a in chosen.get(k, []):  # 선별 순서(중요도순) 유지
            row = rows.get(a.id)
            if row is None:
                log.warning("summary missing for %s/%s", k, a.id)
                items.append(offline_item(a, sec_region, cfg))
                continue
            items.append(_item_dict(a, title_ko=row.get("title_ko", ""), summary=row.get("summary_ko", []),
                                    why=row.get("why_it_matters", ""), tags=row.get("tags", []), region=sec_region,
                                    figure=(row.get("number", ""), row.get("number_label", "")),
                                    en={"title": row.get("title_en", ""), "summary": row.get("summary_en", []), "why": row.get("why_en", ""), "label": row.get("number_label_en", "")}))
        briefing = clamp_line(briefings.get(k, ""), 100) if items else "오늘은 이 섹션에 새 소식이 없습니다."
        result[k] = {"label": labels[k], "briefing": briefing, "items": items}
        if items and briefings_en.get(k):
            result[k]["briefing_en"] = clamp_line(briefings_en[k], 150)
        if any(a.id in failed_ids for a in chosen.get(k, [])):  # 일부 기사만 실패: 요약된 기사는 그대로 두고 섹션을 복구 대상으로 표시
            result[k]["error"] = last_err
            if not result[k]["briefing"]:
                result[k]["briefing"] = "일부 기사의 요약 생성에 실패해 원문 정보를 표시합니다."
    return result


def group_rank(key: str, cfg: dict) -> int:
    """summary_groups 에서 이 섹션이 속한 묶음의 순번(앞일수록 먼저 요약). 없으면 맨 뒤."""
    for i, g in enumerate(cfg.get("llm", {}).get("summary_groups", [])):
        if key in g:
            return i
    return 999


def region_rank(region: str, keys: list[str], cfg: dict) -> int:
    return min((group_rank(k, cfg) for k in keys), default=999)


def summarize_all(chosen: dict[str, list[Article]], cfg: dict, llm) -> dict[str, dict]:
    by_region: dict[str, list[str]] = {}
    for k, sec in cfg["sections"].items():
        if sec.get("pool"):  # 묶음 섹션은 출력하지 않음 (카테고리 섹션으로 나뉨)
            continue
        by_region.setdefault(sec["region"], []).append(k)
    result: dict[str, dict] = {}
    for region, keys in sorted(by_region.items(), key=lambda kv: region_rank(kv[0], kv[1], cfg)):  # 순차 실행: 무료 등급 분당 한도 보호. 순서는 llm.summary_groups
        result.update(summarize_region(region, keys, chosen, cfg, llm))
    return {k: result[k] for k in cfg["sections"] if k in result}
