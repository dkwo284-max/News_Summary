"""각국 '비상 대비(식량·물·현금 며칠치)' 권고 뉴스 → web/public/data/prep-news.json

- 출처: Google 뉴스 검색 RSS (한국어·영어 검색어 몇 개). 키 없음.
- 거르기: 제목에 '비축·비상용품·현금·72시간' 같은 대비 단어와 '정부·권고·당부·지침' 같은 공식 권고 단어가 함께 있는 기사만.
- 나라 표시: 제목 속 나라·기관 이름(스웨덴·MCF·FEMA·Get Ready 등)으로 국기를 붙인다 — 화면의 '각국 비상 대비 지침' 표와 연결.
- 최근 KEEP_DAYS 일치를 쌓아 두고(새로 받은 기사와 합침), 같은 제목은 하나로.
- 영어 제목은 키가 있으면 하루 1회 AI 로 한국어 제목을 붙이고, 실패하면 영어 그대로.
- 실행: python scripts/prep_news.py   (GitHub Actions: tension.yml 에서 매일)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "public" / "data" / "prep-news.json"
KEEP_DAYS = 45
MAX_ITEMS = 60
UA = "DailyBriefBot/1.0 (personal news digest; https://github.com/dkwo284-max/News_Summary)"


def gn(q: str, lang: str) -> str:
    loc = "hl=ko&gl=KR&ceid=KR:ko" if lang == "ko" else "hl=en-NZ&gl=NZ&ceid=NZ:en"
    return f"https://news.google.com/rss/search?q={quote(q).replace('%20', '+')}&{loc}"


QUERIES = [
    ("ko", "비상식량 OR 생존배낭 OR 비상용품 정부 권고 when:7d"),
    ("ko", "현금 보관 권고 비상 OR 전쟁 대비 when:7d"),
    ("ko", "3일치 식량 OR 72시간 비상 대비 when:7d"),
    ("en", "government advises households emergency supplies 72 hours when:7d"),
    ("en", "stockpile food water cash government advice when:7d"),
    ("en", "central bank keep cash at home emergency when:7d"),
]

PREP_WORDS = re.compile(r"비축|비상식량|비상용품|생존배낭|생존 배낭|비상 ?키트|\d+일치|\d+일분|사흘치|일주일치|72시간|현금 보관|현금을 (?:집에|보관)|물과 식량|식량과 물|"
                        r"\bstockpil\w*|emergency (?:kit|supplies|supply|cash|preparedness)|72 hours|72-hour|(?:three|3|seven|7|ten|10)[- ]days?(?:'|’)? (?:worth|of (?:food|water|supplies))|"
                        r"(?:keep|hold|have) (?:some )?cash|cash (?:at home|reserves?|on hand)|survival (?:guide|kit|handbook|booklet)|go-?bags?|grab bags?|"
                        r"prepare for (?:war|crisis|crises|emergenc\w+|disaster)|self-sufficien\w+", re.I)
OFFICIAL_WORDS = re.compile(r"정부|당국|권고|당부|지침|안내|발표|중앙은행|행정안전부|행안부|민방위|"
                            r"\bgovernment\b|\bgovt\b|\bministry\b|\bminister\b|\badvi[cs]e\w*|\burg\w+|\btold\b|\btells\b|\bguid\w+|\bofficials?\b|"
                            r"central bank|\bagency\b|\bcampaign\b|\bbrochure\b|\bhandbook\b|\bbooklet\b|recommend\w*|civil defen[cs]e", re.I)
NOISE = re.compile(r"\b(recipe|deal|discount|sale|best buy|review|shopping|amazon)\b|할인|최저가|광고|쿠폰|추천템", re.I)

# 제목 → 나라(화면 표의 id). 앞에 있는 것부터.
COUNTRY = [
    ("se", r"스웨덴|Swed(?:en|ish)|\bMSB\b|\bMCF\b|Riksbank"), ("no", r"노르웨이|Norw(?:ay|egian)|\bDSB\b|Norges Bank"),
    ("fi", r"핀란드|Fin(?:land|nish)"), ("dk", r"덴마크|Den(?:mark|ish)|Danes"), ("de", r"독일|German|\bBBK\b|Bundesbank"),
    ("nl", r"네덜란드|Netherlands|Dutch|\bDNB\b"), ("fr", r"프랑스|Fran(?:ce|ç|c)|French|SGDSN"), ("ch", r"스위스|Swi(?:ss|tzerland)"),
    ("pl", r"폴란드|Pol(?:and|ish)"), ("uk", r"영국|\bUK\b|Brit(?:ain|ish|ons|s)\b|\bEngland\b|Be Ready|Nationwide|Bank of England"),
    ("eu", r"\bEU\b|유럽연합|유럽|European (?:Union|Commission|Central Bank)|central banks in Europe|유럽중앙은행|\bECB\b|Brussels"),
    ("jp", r"일본|Japan(?:ese)?"), ("tw", r"대만|타이완|Taiwan(?:ese)?"), ("kr", r"한국|국내|행안부|행정안전부|South Korea|Korean"),
    ("us", r"미국|\bUS\b|\bU\.S\.|America(?:n|ns)?|FEMA"), ("au", r"호주|Austral(?:ia|ian)|Aussies?\b"),
    ("nz", r"뉴질랜드|New Zealand|\bNZ\b|Kiwis|Civil Defence|Get Ready|NEMA"),
]
COUNTRY_RE = [(cid, re.compile(rx)) for cid, rx in COUNTRY]


def countries_of(title: str) -> list[str]:
    return [cid for cid, rx in COUNTRY_RE if rx.search(title)][:3]


def relevant(title: str) -> bool:
    return bool(PREP_WORDS.search(title) and OFFICIAL_WORDS.search(title) and not NOISE.search(title))


def _norm(t: str) -> str:
    return re.sub(r"[\W_]+", "", t.lower())[:60]


def collect(raw_by_query: list[tuple[str, bytes | str]], now: datetime) -> list[dict]:
    """RSS 원문들 → 기사 목록 (거르기·나라 표시)"""
    from fetch import parse_feed
    out = []
    for lang, raw in raw_by_query:
        feed = {"id": f"prep_{lang}", "name": "Google 뉴스", "section": "prep", "google_news": True}
        for a in parse_feed(raw, feed, now, 24 * 8, 60, url="https://news.google.com/"):
            if not relevant(a.title):
                continue
            out.append({"id": a.id, "title": a.title, "url": a.url, "source": a.source, "lang": lang,
                        "date": a.published.astimezone(timezone.utc).date().isoformat() if a.published else now.date().isoformat(),
                        "c": countries_of(a.title)})
    return out


def merge(prev: list[dict], new: list[dict], now: datetime) -> list[dict]:
    cutoff = (now - timedelta(days=KEEP_DAYS)).date().isoformat()
    seen, out = set(), []
    old = {x["id"]: x for x in prev}
    for x in sorted([*new, *prev], key=lambda x: x["date"], reverse=True):
        k = _norm(x["title"])
        if x["date"] < cutoff or k in seen or x["id"] in {y["id"] for y in out}:
            continue
        seen.add(k)
        if x["id"] in old and old[x["id"]].get("title_ko") and not x.get("title_ko"):
            x = {**x, "title_ko": old[x["id"]]["title_ko"]}
        x = {**x, "c": countries_of(x["title"])}   # 나라 규칙을 고치면 쌓아 둔 기사에도 다시 적용
        out.append(x)
    return out[:MAX_ITEMS]


KO_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "i": {"type": "integer"}, "title_ko": {"type": "string"}}, "required": ["i", "title_ko"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False}
KO_SYSTEM = ("너는 뉴스 제목 번역가다. 각 영어 제목을 자연스러운 한국어 제목 한 줄(45자 이내)로 옮긴다. "
             "제목에 없는 사실·숫자·나라를 더하지 않는다. 언론사 이름은 빼도 된다.")


def translate(items: list[dict], llm) -> int:
    need = [x for x in items if x["lang"] == "en" and not x.get("title_ko")][:30]
    if not need or llm is None:
        return 0
    try:
        out = llm.json_call(task="summary", system=KO_SYSTEM, user="\n".join(f"{i}. {x['title']}" for i, x in enumerate(need)),
                            schema=KO_SCHEMA, max_tokens=3000)
    except Exception as e:  # noqa: BLE001 — 번역 실패가 수집을 막지 않게
        print(f"  한국어 제목 실패: {type(e).__name__}: {e}", file=sys.stderr)
        return 0
    n = 0
    for it in out.get("items", []):
        i, t = it.get("i"), (it.get("title_ko") or "").strip()
        if isinstance(i, int) and 0 <= i < len(need) and t:
            need[i]["title_ko"] = t[:100]
            n += 1
    return n


def _make_llm():
    try:
        from common import load_config
        from llm import make_llm
        llm = make_llm(load_config())
        llm.max_requests = 1
        return llm
    except Exception as e:  # noqa: BLE001 — 키 없음 등
        print(f"  AI 사용 안 함: {e}", file=sys.stderr)
        return None


def main(now: datetime | None = None, fetcher=None, llm="auto") -> int:
    now = now or datetime.now(timezone.utc)
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    raws = []
    if fetcher is None:
        import httpx
        client = httpx.Client(timeout=20, headers={"User-Agent": UA}, follow_redirects=True)
        fetcher = lambda url: client.get(url).content  # noqa: E731
    fails = 0
    for lang, q in QUERIES:
        try:
            raws.append((lang, fetcher(gn(q, lang))))
        except Exception as e:  # noqa: BLE001
            fails += 1
            print(f"  검색 실패 ({q}): {type(e).__name__}", file=sys.stderr)
    new = collect(raws, now)
    items = merge(prev.get("items", []), new, now)
    n_ko = translate(items, _make_llm() if llm == "auto" else llm)
    data = {"updated": now.isoformat(timespec="seconds"), "source": "Google 뉴스 검색", "items": items,
            "stale": fails == len(QUERIES)}
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"prep-news: 새로 {len(new)}건 · 보관 {len(items)}건 · 한국어 제목 {n_ko}건 · 실패 검색 {fails}/{len(QUERIES)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
