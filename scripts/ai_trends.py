"""커리어 레이더 'AI 트렌드' 탭 데이터: 주요 AI 기업의 이번 주 발표 + LMArena 순위 (주 1회).

- 기업별 Google 뉴스 RSS(키 없음, 최근 7일). 제목에 회사·모델 이름이 들어간 기사만, 회사당 후보 15건을
  창 전체에 고르게(날짜마다 돌아가며 RSS 순서대로) 고른다. 여기에 주제 검색(AI 에이전트·컴퓨터 조작·코딩 에이전트)을 더해
  추적 회사 이름이 제목에 있으면 그 회사로, 없으면 '기타 기업'으로 넣는다.
- LMArena 공식 리더보드 데이터셋(Hugging Face lmarena-ai/leaderboard-dataset, latest 스냅숏)을
  datasets-server 의 /filter 로 읽는다(키 없음). 사람 투표 기반의 독립 평가.
- AI(Gemini) 2요청: ① 1차 분류(rank 모델) — 기사마다 관련성·유형·중요도·같은 사건 키·새 사실 여부·흐름 태그.
  ② 2차 요약(summary 모델) — 고른 기사의 한국어 제목/요약/'왜 중요한가'·회사별 한 줄·이번 주 핵심 흐름 3개.
  기사 제목·설명에 없는 숫자가 들어간 문장은 버리고, 수치는 기사 원문에 있는 것만 남긴다(회사 발표·검증 전으로 표시).
- 같은 사건 기사는 하나로 묶고(관련 기사 수 표시), 지난 판에서 이미 다룬 사건의 반복 보도는 점수를 크게 깎고
  새 사실이 더해진 후속은 조금만 깎아 이번 주에 처음 나온 정보가 위로 오게 한다.
- 카드에 넣지 않은 '다른 소식'과 지난 주 사건은 제목만 한국어로 옮긴다(Flash-Lite, 60건씩 — 옮긴 제목은 기록에 남아 다시 묻지 않음).
- 사건 기록(최근 90일)으로 회사별 12주 흐름·이번 주 뜬 키워드·지난 11주 다시 보기(past)를 만든다. --backfill N 은 지난 N주를 한 주씩 모아
  1차 분류만 해 기록을 채운다(처음 한 번).
- 지난 스냅숏과 비교한 순위 변화, 이미 분류·요약한 기사(다시 묻지 않음)는 ai-trends-history.json 에 쌓는다.
- 개인 정보(CV 등)는 다루지 않는다. 개인 맞춤 적용은 비공개 앱 안에서만 한다.

결과: web/public/data/ai-trends.json, 기록: web/public/data/ai-trends-history.json
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import feedparser
import httpx

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "web" / "public" / "data"
OUT, HIST = DATA / "ai-trends.json", DATA / "ai-trends-history.json"
UA = "DailyBriefBot/1.0 (+https://github.com/dkwo284-max/News_Summary)"
NZ = ZoneInfo("Pacific/Auckland")
RSS = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"  # q 뒤에 when:7d 또는 after:/before:
HF_FILTER = "https://datasets-server.huggingface.co/filter"
HF_DATASET = "lmarena-ai/leaderboard-dataset"
LOOKBACK_DAYS = 7
PAUSE = 2.5             # Google 뉴스 검색 사이 간격(초) — 몰아서 부르면 429(요청 과다)로 막힘
RETRY_WAITS = (10, 30)  # 429·5xx 뒤 다시 묻기 전 대기(초). Retry-After 가 더 길면 그 값(최대 60초)
RETRY_BUDGET = 150      # 한 번 실행의 재시도 대기 합계 상한(초) — 전부 막힌 날 오래 끌지 않게
SLEEP = time.sleep      # 테스트에서 바꿔 끼움
CLOCK = time.monotonic  # 테스트에서 바꿔 끼움
BACKFILL_RETRY_BUDGET = 240  # 지난 주 채우기 전체의 재시도 대기 합계 상한(초)
BACKFILL_PAUSE = 4.0         # 지난 주 채우기는 검색이 200번 가까이라 간격을 더 넓게
BACKFILL_TIME_LIMIT = 55 * 60  # 지난 주 채우기를 새로 시작하지 않는 시점(실행 시작부터 초) — 남은 주는 다음 실행에서 이어서
PER_COMPANY = 16      # 1차 분류에 보낼 회사당 후보 수(화제 묶음 먼저, 나머지는 창 전체에 고르게)
PER_TOPIC = 8         # 주제 검색 하나당 후보 수
HOT_MIN = 3           # 같은 낱말(제품·모델 이름 등)이 이만큼 이상의 제목에 나오면 '화제 묶음'
HOT_EACH = 3          # 화제 묶음 하나에서 고르는 기사 수
HOT_SHARE = 0.5       # 후보 중 화제 묶음 몫의 상한
LAUNCH_SHARE = 0.25   # 화제 묶음 다음 '정식 제공·출시' 제목 몫 — 기사 수가 적은 출시는 표본에서 빠지기 쉬움
#                       (12-17 세 번째 실행에서 Claude Duet 정식 제공 기사가 회사당 16건 표본에 들지 못함)
GENERIC_SHARE = 0.35  # 검색 결과 제목의 이 비율을 넘게 나오는 낱말(회사 이름 등)은 화제 표시로 보지 않음
HOT_STOP = set("""
a an the and or but nor of to in on at by for from with without into onto over under about after before amid among against
as is are was were be been being has have had do does did will would can could should may might must shall not no yes
it its it's this that these those their they them he she his her we our you your i me my us who whom whose which what when
where why how than then there here also just more most less least very new news first last next now today week weekly
year years day days month months says said say report reports reported reportedly according sources source exclusive
update updates live latest breaking inside behind ahead amid via per vs inc ltd corp co plc llc com www
ai a.i. artificial intelligence model models llm llms chatbot chatbots generative genai agent agents agentic tool tools
app apps feature features launch launches launched launching unveil unveils unveiled introduce introduces introduced
release releases released rolls rolling roll out available availability announce announces announced announcement
plans plan planning set sets get gets got make makes made take takes took could big biggest top best major
ceo company companies firm firms startup startups tech technology technologies platform platforms users user people
billion million trillion percent dollar dollars bn mn usd
china chinese us u.s. america american europe european eu uk britain british india global world country countries
""".split())
KEEP_PER_COMPANY = 3  # 화면에 남길 회사당 사건 수
KEEP_ETC = 6          # '기타 기업' 칸에 남길 사건 수
KEEP_TOTAL = 48
OTHERS_MAX = 90       # 화면 아래 '이번 주 다른 소식'(고르지 않은 관련 사건) 상한
SEEN_DAYS = 60
HIST_WEEKS = 12
PAST_ROWS = 34        # 지난 주마다 화면에서 다시 볼 사건 수(회사마다 2건 먼저, 나머지는 중요도순)
TITLE_BATCH = 60      # 제목만 옮기는 요청 하나에 넣는 제목 수
TITLE_REQUESTS = 7    # 한 번 실행에서 제목 옮기기에 쓰는 요청 수 상한(평소 1회, 처음에는 지난 주 몫까지 여러 번)
TITLE_MODELS = ["gemini-flash-lite-latest", "gemini-3.8-flash", "gemini-flash-latest"]  # 짧은 제목 번역은 하루 몫이 넉넉한 Flash-Lite 먼저
SIZE_MAX = 225_000    # 비공개 앱 저장소의 문서 하나 상한(256KiB)에 맞춤 — 문자열로 한 번 더 감싼 크기(바이트)

# (id, 표시 이름, 한국어 이름, 묶음, Google 뉴스 검색어, 제목에 있어야 하는 이름 정규식)
COMPANIES = [
    ("anthropic", "Anthropic", "앤트로픽", "us", "Anthropic", r"anthropic|claude"),
    ("openai", "OpenAI", "오픈AI", "us", "OpenAI", r"openai|chatgpt|\bgpt[- ]?\d|\bsora\b|\bcodex\b"),
    ("google", "Google", "구글", "us", '"Google DeepMind" OR "Google Gemini" OR "Gemini AI"', r"deepmind|gemini"),
    ("meta", "Meta", "메타", "us", '"Meta AI" OR "Meta Superintelligence" OR Llama', r"\bmeta\b|\bllama\b"),
    ("xai", "xAI", "xAI", "us", "xAI Grok", r"\bxai\b|\bgrok\b"),
    ("mistral", "Mistral AI", "미스트랄", "eu", '"Mistral AI"', r"mistral"),
    ("deepseek", "DeepSeek", "딥시크", "cn", "DeepSeek", r"deepseek"),
    ("alibaba", "Alibaba Qwen", "알리바바 큐원", "cn", "Alibaba Qwen", r"\bqwen|alibaba"),
    ("moonshot", "Moonshot Kimi", "문샷 키미", "cn", '"Moonshot AI" OR Kimi', r"moonshot|\bkimi\b"),
    ("zhipu", "Zhipu GLM", "즈푸 GLM", "cn", 'Zhipu OR "Z.ai" GLM', r"zhipu|\bz\.ai\b|\bglm"),
    ("bytedance", "ByteDance", "바이트댄스", "cn", 'ByteDance AI OR Doubao', r"bytedance|doubao"),
    ("tencent", "Tencent Hunyuan", "텐센트 훈위안", "cn", '"Tencent Hunyuan" OR "Tencent AI"', r"tencent|hunyuan"),
    ("baidu", "Baidu ERNIE", "바이두 어니", "cn", "Baidu ERNIE", r"baidu|\bernie\b"),
    ("minimax", "MiniMax", "미니맥스", "cn", '"MiniMax" AI', r"minimax"),
]
ETC = ("etc", "Other companies", "기타 기업", "etc")
GROUPS = {"us": "미국", "eu": "유럽", "cn": "중국", "etc": "기타"}
# 주제 검색: (id, Google 뉴스 검색어, 제목에 있어야 하는 말). 추적 회사 이름이 제목에 있으면 그 회사, 아니면 '기타 기업'
TOPICS = [
    ("agent", '"AI agent" OR "AI agents" OR agentic', r"\bagent(s|ic)?\b"),
    ("computer_use", '"computer use" OR "computer-use" OR "browser agent" OR "AI browser"', r"computer[- ]use|\bbrowser|\bagent"),
    ("coding_agent", '"coding agent" OR "AI coding" OR "vibe coding"', r"\bcod(e|ing|er|ex)\b|developer|\bagent"),
]
# 주제 검색 기사·기타 기업의 회사 찾기: 제목용 이름 + 표시 이름 첫 단어(예: Google)
CO_RX = {c[0]: re.compile(f"{c[5]}|\\b{re.escape(c[1].split()[0])}\\b", re.I) for c in COMPANIES}
ARENA_DEPTH = 60  # 순위 기록 깊이 — 주간 변화와 'n위 밖 중국·오픈 웨이트 최상위'를 이 안에서 본다
EXTRA_EACH = 2    # n위 밖에서 따로 보여 줄 중국 기업 모델·오픈 웨이트 모델 수(각각)
ORG_NAMES = {"openai": "OpenAI", "google": "Google", "anthropic": "Anthropic", "meta": "Meta", "xai": "xAI",
             "mistral": "Mistral", "deepseek": "DeepSeek", "alibaba": "Alibaba", "moonshot": "Moonshot", "zhipu": "Zhipu",
             "z.ai": "Z.ai", "bytedance": "ByteDance", "tencent": "Tencent", "baidu": "Baidu", "minimax": "MiniMax",
             "amazon": "Amazon", "microsoft": "Microsoft", "nvidia": "NVIDIA", "ibm": "IBM", "cohere": "Cohere",
             "ai21": "AI21", "stepfun": "StepFun", "meituan": "Meituan", "xiaomi": "Xiaomi", "01.ai": "01.AI"}
CN_ORG = re.compile(r"deepseek|alibaba|qwen|moonshot|kimi|zhipu|z\.ai|\bglm|bytedance|doubao|tencent|hunyuan|baidu|ernie|"
                    r"minimax|meituan|longcat|stepfun|xiaomi|iflytek|01\.ai|baichuan|sensetime", re.I)
TYPES = ["model", "product", "agent", "research", "safety", "business", "policy", "chip", "people", "other"]
# LMArena 보드: (id, 화면 이름, 데이터셋 config 후보(앞에서부터), category, 보여 줄 개수)
# lmarena.ai 기본 화면은 스타일(길이·서식) 영향을 뺀 'style control' 점수라 그 config 를 먼저 쓴다.
BOARDS = [
    ("text", "텍스트 종합", ["text_style_control", "text"], "overall", 15),
    ("coding", "코딩", ["text_style_control", "text"], "coding", 10),
    ("webdev", "웹 개발", ["webdev"], "overall", 10),
]
LINKS = [
    {"name": "LMArena 리더보드", "url": "https://lmarena.ai/leaderboard", "kind": "독립 · 사람 투표"},
    {"name": "Epoch AI Benchmarking Hub", "url": "https://epoch.ai/benchmarks", "kind": "독립 · 같은 조건 재측정"},
    {"name": "Artificial Analysis", "url": "https://artificialanalysis.ai/", "kind": "독립 · 지능·속도·가격"},
]


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def item_id(link: str, title: str) -> str:
    return hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]


def _nums(s: str) -> set[str]:
    return set(re.findall(r"\d+", (s or "").replace(",", "")))


_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9,
          "trillion": 1e12, "tn": 1e12, "t": 1e12}


_WORD_NUM = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {
    "first": "1", "second": "2", "third": "3", "twice": "2", "double": "2", "doubles": "2", "triple": "3", "triples": "3",
    "fifteen": "15", "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "hundred": "100"}
_FRACTION = {"half": "2", "third": "3", "quarter": "4", "fifth": "5"}


def _ko_units(s: str) -> set[str]:
    """기사의 수를 한국어로 정확히 옮겼을 때 나오는 숫자들 — '$17 billion' → 170억, '€230 Million' → 2억 3000만(3천만),
    '7,000' → 7천, 'Four' → 4"""
    out: set[str] = set()
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(thousand|million|billion|trillion|bn|mn|tn|[kmbt])\b", (s or "").replace(",", ""), re.I):
        v = round(float(m.group(1)) * _SCALE[m.group(2).lower()])
        jo, r = divmod(v, 10**12)
        eok, r = divmod(r, 10**8)
        man = r // 10**4
        for part in (jo, eok, man):
            if part:
                out.add(str(part))
                if part >= 1000:  # 1500억 → 1천500억, 3000만 → 3천만
                    out.update({str(part // 1000), str(part % 1000)} - {"0"})
    for m in re.finditer(r"(?<![\d.])(\d{4,9})(?![\d.])", (s or "").replace(",", "")):  # 7,000 → 7천, 25,000 → 2만 5천
        man, rest = divmod(int(m.group(1)), 10**4)
        for part in (man, rest):
            if part:
                out.add(str(part))
                if part >= 1000 and part % 1000 == 0:
                    out.add(str(part // 1000))
    for w in re.findall(r"[a-z]+", (s or "").lower()):  # Four Solutions → 4건, Six Months → 6개월
        if w in _WORD_NUM:
            out.add(_WORD_NUM[w])
        if w in _FRACTION:  # nearly a third → 3분의 1
            out.update({_FRACTION[w], "1"})
    return out


# ── 뉴스 ─────────────────────────────────────────────────────

def parse_feed(raw: bytes | str, co: str, name_re: str, now: datetime, days: int = LOOKBACK_DAYS,
               until: date | None = None) -> list[dict]:
    """Google 뉴스 RSS → [{id, co, date, title, source, url, desc}] (최근 days 일, 제목에 회사·모델 이름이 있는 것만, RSS 순서 유지).
    until: 이 날(뉴질랜드 날짜) 뒤의 기사는 뺀다(지난 주 채우기용)."""
    feed = feedparser.parse(raw)
    cutoff = now - timedelta(days=days)
    rx = re.compile(name_re, re.I)
    out = []
    for e in feed.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        when = datetime(*t[:6], tzinfo=timezone.utc) if t else None
        if when is None or when < cutoff or when > now + timedelta(days=1):
            continue
        title = _clean(e.get("title", ""))
        src = e.get("source")
        source = _clean(src.get("title", "")) if isinstance(src, dict) else ""
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3].strip()
        if not title or not rx.search(title):
            continue
        desc = _clean(e.get("summary", ""))
        if desc.startswith(title):
            desc = desc[len(title):].strip(" -–")
        if desc == source:
            desc = ""
        url = e.get("link", "")
        if not url.startswith("https://"):
            continue
        day = when.astimezone(NZ).date()
        if until and day > until:
            continue
        out.append({"id": item_id(url, title), "co": co, "date": day.isoformat(),
                    "title": title[:200], "source": source[:60], "url": url, "desc": desc[:300]})
    return out


def get_rss(client: httpx.Client, q: str, stats: dict, span: str = f"when:{LOOKBACK_DAYS}d") -> httpx.Response:
    """429·5xx 면 잠시 기다렸다 다시(최대 2번, 실행 전체 대기 합계는 stats['budget'] 또는 RETRY_BUDGET 까지).
    span: 'when:7d' 또는 'after:2026-10-01+before:2026-10-09'(Google 뉴스 검색 연산자)"""
    waits = list(RETRY_WAITS)
    budget = stats.get("budget", RETRY_BUDGET)
    while True:
        r = client.get(RSS.format(q=quote_plus(q) + "+" + span))
        if r.status_code not in (429, 500, 502, 503) or not waits:
            r.raise_for_status()
            return r
        w = waits.pop(0)
        try:
            w = max(w, min(60, int(r.headers.get("retry-after") or 0)))
        except ValueError:
            pass
        if stats.get("waited", 0) + w > budget:
            r.raise_for_status()
        stats["waited"] = stats.get("waited", 0) + w
        stats["retries"] = stats.get("retries", 0) + 1
        SLEEP(w)


def _title_key(x: dict) -> str:
    return re.sub(r"\W+", "", x["title"].lower())[:60]


def spread(items: list[dict], cap: int) -> list[dict]:
    """창 전체에 고르게: 날짜(최신부터)마다 RSS 순서(관련도)대로 한 건씩 돌아가며 cap 건까지 — 최신 몇 건만 보면
    주 초반의 큰 발표가 빠지고, 같은 날 기사만 몰린다."""
    by: dict[str, list[dict]] = {}
    for x in items:
        by.setdefault(x["date"], []).append(x)
    days = sorted(by, reverse=True)
    out: list[dict] = []
    while len(out) < cap and any(by[d] for d in days):
        for d in days:
            if by[d] and len(out) < cap:
                out.append(by[d].pop(0))
    return out


MILESTONE_RX = re.compile(r"general(ly)? availab|leaves? (its |the )?(research )?preview|out of (beta|preview)|waitlist|"
                          r"now available (to|for) (all|everyone)|open[- ]sourc", re.I)
LAUNCH_RX = re.compile(r"\b(launch(es|ed|ing)?|releas(es|ed|ing)|introduc(es|ed|ing)|unveil(s|ed|ing)?|debut(s|ed)?|"
                       r"rolls? out|rolling out|now available|ships|shipped)\b", re.I)


def _tokens(title: str) -> set[str]:
    """제목의 낱말(소문자) — 제품·모델 이름(duet, skydive, m4, v4.1)이 화제 표시가 된다. 흔한 말·숫자만은 뺀다."""
    out = set()
    for w in re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", (title or "").lower()):
        if w in HOT_STOP or not re.search(r"[a-z]", w):
            continue
        if len(w) >= 3 or re.search(r"\d", w):  # m4·k3 처럼 짧아도 숫자가 섞인 모델 이름은 남김
            out.add(w)
    return out


def pick(items: list[dict], cap: int) -> list[dict]:
    """후보 고르기: ① 화제 묶음 — 여러 제목에 함께 나오는 낱말(대개 새 제품·모델 이름)이 있는 기사를 묶어 큰 묶음부터
    HOT_EACH 건씩(후보의 HOT_SHARE 까지) ② 정식 제공·출시 제목(LAUNCH_SHARE 까지) ③ 나머지는 spread 로 창 전체에 고르게. 검색 결과는 관련도순이라 같은 날 기사가
    많으면 큰 발표(예: 정식 출시)가 뒤로 밀려 빠지기 쉬운데, 기사가 몰린 사건은 그 자체가 화제라는 뜻이다."""
    if len(items) <= cap:
        return list(items)
    toks = [_tokens(x["title"]) for x in items]
    df = Counter(t for ts in toks for t in ts)
    generic = max(HOT_MIN, int(len(items) * GENERIC_SHARE))
    groups: dict[str, list[int]] = {}
    for i, ts in enumerate(toks):
        hot = [t for t in ts if HOT_MIN <= df[t] <= generic]
        if hot:
            top = max(hot, key=lambda t: (df[t], t))
            groups.setdefault(top, []).append(i)
    order = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    chosen: list[int] = []
    quota = int(cap * HOT_SHARE)
    for _t, idx in order:
        for i in idx[:HOT_EACH]:
            if len(chosen) < quota:
                chosen.append(i)
    taken = set(chosen)
    out = [items[i] for i in chosen]
    rest = [x for i, x in enumerate(items) if i not in taken]
    lq = min(int(cap * LAUNCH_SHARE), cap - len(out))
    if lq > 0:  # ② 정식 제공·프리뷰 졸업·오픈소스 공개 제목 먼저, 그다음 출시·공개 제목(각각 날짜마다 고르게)
        tier1 = [x for x in rest if MILESTONE_RX.search(x["title"])]
        tier2 = [x for x in rest if not MILESTONE_RX.search(x["title"]) and LAUNCH_RX.search(x["title"])]
        ls = spread(tier1, lq)
        ls += spread(tier2, lq - len(ls))
        out += ls
        got = {id(x) for x in ls}
        rest = [x for x in rest if id(x) not in got]
    out += spread(rest, cap - len(out))
    return out


def company_of(text: str) -> str:
    """제목·회사 이름에서 추적 회사 찾기(앞 순서 우선), 없으면 'etc'"""
    for co, rx in CO_RX.items():
        if text and rx.search(text):
            return co
    return ETC[0]


def collect_news(client: httpx.Client, now: datetime, stats: dict, days: int = LOOKBACK_DAYS,
                 until: date | None = None, span: str | None = None, pause: float = PAUSE) -> list[dict]:
    """회사별 검색(회사당 PER_COMPANY) + 주제 검색(PER_TOPIC, 회사 이름이 제목에 있으면 그 회사·없으면 기타 기업).
    검색마다 화제 묶음 먼저, 나머지는 창 전체에 고르게(pick). 같은 기사(링크·제목)는 한 번만."""
    span = span or f"when:{days}d"
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    out: list[dict] = []
    queries = [(co, q, name_re, PER_COMPANY, False) for co, _n, _k, _g, q, name_re in COMPANIES]
    queries += [(tid, q, rx, PER_TOPIC, True) for tid, q, rx in TOPICS]
    for i, (key, q, name_re, cap, topic) in enumerate(queries):
        if i:
            SLEEP(pause)
        stats["queries"] = stats.get("queries", 0) + 1
        try:
            r = get_rss(client, q, stats, span)
            items = parse_feed(r.content, key, name_re, now, days, until)
        except Exception as e:  # noqa: BLE001
            log(f"warn: news {key}: {type(e).__name__} {e}"[:200])
            stats["failed"] = stats.get("failed", 0) + 1
            continue
        fresh, local = [], set()
        for x in items:
            k = _title_key(x)
            if x["id"] in seen_ids or k in seen_titles or k in local:
                continue
            local.add(k)
            if topic:
                x["co"], x["topic"] = company_of(x["title"]), key
            fresh.append(x)
        for x in pick(fresh, cap):
            seen_ids.add(x["id"])
            seen_titles.add(_title_key(x))
            out.append(x)
    return out


# ── LMArena ──────────────────────────────────────────────────

def _pick(row: dict, *names: str):
    for n in names:
        if n in row and row[n] not in (None, ""):
            return row[n]
    return None


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # NaN 제외


def parse_arena(data: dict, category: str, n: int | None) -> tuple[list[dict], str]:
    """datasets-server /filter·/rows 응답 → ([{rank, model, org, score, votes, lic}], 리더보드 발표일).
    열 이름이 바뀌어도 버티도록 후보 이름을 차례로 찾는다(공식 README 예시: model_name, rating, rank, category, leaderboard_publish_date)."""
    rows = [r.get("row", r) for r in (data or {}).get("rows", []) if isinstance(r, dict)]
    out, dates = [], []
    for row in rows:
        cat = _pick(row, "category")
        if cat is not None and str(cat).lower() != category:
            continue
        model = _pick(row, "model_name", "model", "name", "key")
        rank, score = _num(_pick(row, "rank", "final_rank", "rank_ub")), _num(_pick(row, "rating", "score", "arena_score", "elo"))
        if not model or rank is None or score is None or rank < 1 or not 0 < score < 5000:
            continue
        votes = _num(_pick(row, "vote_count", "num_battles", "votes", "num_votes"))
        d = _pick(row, "leaderboard_publish_date", "publish_date", "date")
        if d:
            dates.append(str(d)[:10])
        org = str(_pick(row, "organization", "org", "provider") or "").strip()[:30]
        org = ORG_NAMES.get(org.lower(), org)
        out.append({"rank": int(rank), "model": str(model)[:60], "org": org, "score": round(score),
                    "votes": int(votes) if votes else None, "lic": str(_pick(row, "license") or "")[:30],
                    "cn": bool(CN_ORG.search(f"{org} {model}"))})
    out.sort(key=lambda x: (x["rank"], -x["score"], x["model"]))
    # 같은 모델이 두 번 나오면(드묾) 앞의 것만
    uniq, names = [], set()
    for x in out:
        if x["model"] not in names:
            names.add(x["model"])
            uniq.append(x)
    return (uniq if n is None else uniq[:n]), (max(dates) if dates else "")


def fetch_board(client: httpx.Client, configs: list[str], category: str, n: int) -> tuple[list[dict], str, str]:
    """(순위순 행 최대 ARENA_DEPTH 개, 발표일, 쓴 config). 정렬 지원이 안 되면 정렬 없이 최대 6쪽을 받아 직접 정렬한다."""
    depth = max(n, ARENA_DEPTH)
    last = ""
    for cfg in configs:
        base = {"dataset": HF_DATASET, "config": cfg, "split": "latest", "where": f"\"category\"='{category}'"}
        try:
            r = client.get(HF_FILTER, params={**base, "orderby": "\"rank\"", "offset": 0, "length": min(100, depth + 20)})
            if r.status_code == 200:
                rows, asof = parse_arena(r.json(), category, depth)
                if rows:
                    return rows, asof, cfg
            pages: list = []
            for off in range(0, 600, 100):
                r = client.get(HF_FILTER, params={**base, "offset": off, "length": 100})
                if r.status_code != 200:
                    break
                d = r.json()
                pages += d.get("rows", [])
                if off + 100 >= int(d.get("num_rows_total") or 0):
                    break
            rows, asof = parse_arena({"rows": pages}, category, depth)
            if rows:
                return rows, asof, cfg
            last = f"{cfg}: 행 없음 (HTTP {r.status_code})"
        except Exception as e:  # noqa: BLE001
            last = f"{cfg}: {type(e).__name__} {e}"[:160]
    raise RuntimeError(last or "no config")


def with_change(rows: list[dict], snaps: list[dict], asof: str, mark_new: bool = True) -> tuple[list[dict], str]:
    """지난 스냅숏(발표일이 5일 이상 앞선 것 중 가장 최근, 없으면 바로 앞 것)과 비교한 순위 변화 d(+는 상승)·new."""
    older = [s for s in snaps if s.get("asof") and s["asof"] < asof]
    if not older:
        return [{**x, "d": None, "new": False} for x in rows], ""
    try:
        cut = (date.fromisoformat(asof) - timedelta(days=5)).isoformat()
    except ValueError:
        cut = asof
    far = [s for s in older if s["asof"] <= cut]
    prev = max(far or older, key=lambda s: s["asof"])
    ranks = prev.get("ranks", {})
    out = []
    for x in rows:
        p = ranks.get(x["model"])
        out.append({**x, "d": (p - x["rank"]) if p is not None else None, "new": mark_new and p is None})
    return out, prev["asof"]


def pick_extra(rest: list[dict], k: int = EXTRA_EACH) -> list[dict]:
    """상위 n개 밖에서 순위가 가장 높은 중국 기업 모델 k개·오픈 웨이트 모델 k개(겹치면 한 번), 순위순"""
    def is_open(x: dict) -> bool:
        return bool(x.get("lic")) and not re.search(r"proprietary", x["lic"], re.I)
    picked: dict[str, dict] = {}
    for test in (lambda x: x.get("cn"), is_open):
        for x in [y for y in rest if test(y)][:k]:
            picked[x["model"]] = x
    return sorted(picked.values(), key=lambda x: (x["rank"], -x["score"]))


def remember_snapshot(snaps: list[dict], asof: str, rows: list[dict], keep: int = 12) -> list[dict]:
    if not asof or not rows:
        return snaps
    snaps = [s for s in snaps if s.get("asof") != asof]
    snaps.append({"asof": asof, "ranks": {x["model"]: x["rank"] for x in rows}, **top_scores(rows)})
    return sorted(snaps, key=lambda s: s["asof"])[-keep:]


def top_scores(rows: list[dict]) -> dict:
    """그날 1위 점수 두 개: 중국 밖 기업(w)·중국 기업(cn) — 격차 흐름용"""
    out = {}
    for k, cn in (("w", False), ("cn", True)):
        v = [x["score"] for x in rows if bool(x.get("cn")) is cn and x.get("score")]
        if v:
            out[k] = max(v)
    return out


def best_of(rows: list[dict], n: int = 14) -> list[dict]:
    """회사마다 순위가 가장 높은 모델 하나씩(순위순)"""
    out: dict[str, dict] = {}
    for x in sorted(rows, key=lambda x: (x["rank"], -x["score"])):
        if x.get("org") and x["org"].lower() not in out:
            out[x["org"].lower()] = {k: x[k] for k in ("rank", "model", "org", "score", "lic", "cn")}
    return list(out.values())[:n]


def rank_history(snaps: list[dict], models: list[str]) -> dict:
    """화면에 보이는 모델의 발표일별 순위와 그날 1위 점수(중국 밖·중국). 기록이 없던 날은 None"""
    return {"dates": [s["asof"] for s in snaps], "ranks": {m: [(s.get("ranks") or {}).get(m) for s in snaps] for m in models},
            "w": [s.get("w") for s in snaps], "cn": [s.get("cn") for s in snaps]}


def collect_arena(client: httpx.Client, hist: dict, warnings: list[str]) -> dict:
    boards, dates = [], []
    store = hist.setdefault("arena", {})
    for bid, label, configs, cat, n in BOARDS:
        try:
            deep, asof, cfg = fetch_board(client, configs, cat, n)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"lmarena {bid}: {e}"[:200])
            continue
        # 변화 비교는 '보여 주는 개수'보다 넓게(상위 ARENA_DEPTH 개를 기록) — 16위에서 올라온 모델을 신규로 오판하지 않게
        snaps = store.get(bid, [])
        rows2, prev = with_change(deep[:n], snaps, asof)
        extra, _ = with_change(pick_extra(deep[n:]), snaps, asof, mark_new=False)
        store[bid] = remember_snapshot(snaps, asof, deep)
        boards.append({"id": bid, "label": label, "config": cfg, "category": cat, "asof": asof, "prev": prev, "rows": rows2,
                       "extra": extra, "best": best_of(deep), "hist": rank_history(store[bid], [x["model"] for x in rows2])})
        if asof:
            dates.append(asof)
    return {"asof": max(dates) if dates else "", "boards": boards, "src": "LMArena leaderboard-dataset (Hugging Face)",
            "url": "https://lmarena.ai/leaderboard"}


# ── AI: 1차 분류(사건·새 정보·태그) → 신규성 가중 선별 → 2차 한국어 요약 ─────────
# 같은 사건을 다룬 기사는 하나로 묶고(관련 기사 수로 화제성 표시), 지난주까지 이미 보여 준 사건의 반복 보도는
# 크게 깎고 새 사실이 더해진 후속은 조금만 깎아, 이번 주에 처음 나온 정보가 위로 오게 한다.

TAGS = {
    "computer_use": "컴퓨터 조작 에이전트", "work_agent": "업무 에이전트", "coding_agent": "코딩 에이전트",
    "reasoning": "추론 모델", "multimodal": "이미지·영상 AI", "voice": "실시간 음성", "open_weight": "오픈 웨이트",
    "efficiency": "경량·비용 절감", "device": "온디바이스·AI 기기", "search": "AI 검색·브라우저",
    "security": "보안·사이버", "safety": "안전·정렬", "regulation": "규제·소송", "compute": "칩·데이터센터",
    "funding": "투자·IPO", "enterprise": "기업 도입", "partnership": "제휴·플랫폼", "robotics": "로봇·물리 AI",
    "science": "과학·연구", "talent": "인재·조직",
}
IMP_W = {1: 1.0, 2: 2.5, 3: 4.0}
NOV_W = {"new": 2.0, "follow": 0.5, "repeat": -2.5}
# 직무 적용 관점(이력서·면접 소재): 에이전트(유형 agent 또는 에이전트 태그) +1, 모델·제품 출시 +0.5, 연구 +0.25.
# 신규성 차이(새 사건과 반복 4.5점)보다 작게 둬서 "새 소식 먼저"는 그대로. 2026-12-17: Claude Duet 정식 출시(에이전트, 중요도 2)가
# 엿새 뒤의 칩 구매 협상 기사(사업, 중요도 2)에 날짜 점수 0.33점 차로 밀려 카드에서 빠짐
AGENT_TAGS = {"computer_use", "work_agent", "coding_agent"}
FOCUS_W = {"model": 0.5, "product": 0.5, "research": 0.25}
NOV_KO = {"new": "새 사건", "follow": "후속(새 사실 있음)", "repeat": "다시 보도"}
SHOWN_GAP_DAYS = 2       # 이만큼 앞선 판(실행)에서 보여 준 사건은 '이미 본 소식'(같은 날·다음 날 다시 돌린 것은 같은 판)
EVENT_CONTEXT_DAYS = 42  # 1차 분류 때 AI 에 보여 주는 지난 사건 기간
EVENT_CONTEXT_MAX = 160  # 그중 보여 주는 수(화면에 나왔거나 중요도 2 이상 먼저)
EVENT_KEEP_DAYS = 90
TRIAGE_MAX = 300         # 1차 분류할 기사 수 상한(회사 14곳 × 16 + 주제 3 × 8 = 248)
TRIAGE_BATCH = 90        # 1차 분류 요청 하나에 넣는 기사 수 — 310건을 한 번에 보냈더니 응답이 길이 상한(MAX_TOKENS)에 걸림(2026-12-17)
TRIAGE_RETRY_WAIT = 30   # 1차 분류 실패 묶음을 다시 묻기 전 쉬는 시간(초)
BACKFILL_MODELS = ["gemini-flash-lite-latest"]  # 지난 주 채우기 모델(하루 몫이 넉넉한 Flash-Lite). gemini-3.8-flash-lite 는 404(2026-12-17)
MAX_REPEAT_PER_CO = 1    # 회사마다 '다시 보도'는 빈자리가 있어도 1건까지만
# 12주 흐름의 색 묶음: 모델·연구 / 제품·에이전트 / 인프라·사업 / 규제·안전
MACRO = {"model": "mr", "research": "mr", "product": "pa", "agent": "pa", "other": "pa",
         "chip": "ib", "business": "ib", "people": "ib", "policy": "rs", "safety": "rs"}

TRIAGE_SYSTEM = (
    "너는 AI 업계 기사 분류기다. 기사(id)마다 필드를 채운다. 한국어 문장은 쓰지 않는다.\n"
    "- relevant: 회사의 AI 모델·제품·에이전트·연구·안전·사업·정책·칩에 대한 실질적 소식이면 true. 주가 단순 등락, 의견 칼럼·체험기·리뷰, "
    "목록·순위·비교 설명 기사, 사용법 안내, 할인·쇼핑 기사, 무관한 회사·동명이인, 작은 회사의 홍보성 보도자료면 false.\n"
    "- type: model(새 모델) product(제품·기능) agent(에이전트·코딩 도구) research(연구) safety(안전·정렬) business(투자·매출·제휴) "
    "policy(규제·소송) chip(칩·인프라) people(인사·조직) other.\n"
    "- imp: 1(참고) 2(주목) 3(업계 판도를 바꿀 발표 — 주요 신모델·에이전트 공개, 대형 투자·인수, 핵심 규제). 3은 전체의 15% 이내.\n"
    "- event: 같은 사건을 다룬 기사끼리 같은 키. 영어 소문자·숫자·하이픈 3~6단어(예: openai-skydive-launch). "
    "같은 사건 = 같은 발표·출시·거래·소송과 그 후속 보도. 같은 제품이라도 새 단계(정식 출시, 새 버전, 대상 확대)는 새 사건(새 키). "
    "아래 [지난 사건]에 같은 사건이 있으면 그 키를 그대로 쓴다.\n"
    "- new_info: [지난 사건]의 사건이면, 기사에 그때 없던 새 사실(새 수치·계약·판결·일정·확대)이 있을 때만 true, "
    "같은 내용을 다시 전하거나 반응·분석·전망만 하면 false. [지난 사건]에 없는 사건이면 true.\n"
    "- tags: 다음 태그 id 중 0~3개: " + ", ".join(f"{k}({v})" for k, v in TAGS.items()) + ".\n"
    "- new_tag: 태그 목록에 없는 뚜렷한 새 흐름이면 한국어 2~12자 이름, 아니면 빈 문자열.\n"
    "- org: 기사 주인공 회사의 영문 이름(예: Microsoft). 모르면 빈 문자열."
)
TRIAGE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "string"}, "relevant": {"type": "boolean"}, "type": {"type": "string", "enum": TYPES},
    "imp": {"type": "integer"}, "event": {"type": "string"}, "new_info": {"type": "boolean"},
    "tags": {"type": "array", "items": {"type": "string", "enum": list(TAGS)}}, "new_tag": {"type": "string"}, "org": {"type": "string"}},
    "required": ["id", "relevant", "type", "imp", "event", "new_info", "tags", "new_tag", "org"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False}

DETAIL_SYSTEM = (
    "너는 AI 업계 소식을 한국어로 정리하는 테크 애널리스트다. 독자는 뉴질랜드에서 일자리를 찾는 한국인 엔지니어·PM이며, "
    "면접에서 'AI 트렌드를 어떻게 따라가고 있나'에 답할 소재를 찾는다. 기사마다 [새 사건]·[후속]·[다시 보도] 표시가 있다. "
    "이미 나온 내용의 반복보다 새로운 정보가 중요하다.\n"
    "1) items: '요약 필요' 표시가 있는 기사(id)마다 title_ko(자연스러운 한국어 제목 40자 이내), summary_ko(무엇이 발표·보도됐는지 한 문장 90자 이내), "
    "why_ko(업계·일하는 방식 관점에서 왜 중요한지 한 문장 90자 이내), claims(기사 제목·설명에 벤치마크 이름과 점수가 함께 있을 때만 "
    "{model, bench, value}, value 는 기사 표기 그대로. 없으면 빈 배열).\n"
    "2) co_lines: 기사가 있는 회사마다 하나씩 빠짐없이 — co 는 기사 앞 'co=' 값(영문 소문자 id, 예: openai·etc) 그대로, "
    "line 은 이번 주 그 회사의 흐름을 한 문장(60자 이내)으로. 새 사건을 앞세운다.\n"
    "3) trends: 이번 주 가장 중요한 흐름 3개. 여러 회사에 걸친 흐름이면 더 좋고, 새 사건 위주로. title(20자 이내), "
    "text(면접에서 쓸 수 있게 무엇이 왜 중요한지 한두 문장 120자 이내), ids(근거 기사 id 1~4개).\n"
    "4) week_ko: 이번 주 흐름을 한국어 두 문장(150자 이내).\n"
    "주어진 제목·설명에 있는 사실만 쓴다. 기사에 없는 숫자·날짜·모델명·성능을 지어내지 않는다. 금액·수치는 기사 표기 그대로 쓰거나 "
    "값이 정확히 같은 한국어 단위로만 옮긴다(예: $17 billion → 170억 달러). 어림·반올림 금지.\n"
    "이름 표기: 회사 이름은 널리 쓰는 한국어 표기(오픈AI·구글·앤트로픽·딥시크·알리바바 등)를 써도 되지만, 제품·모델·기능 이름은 "
    "영어 원문 그대로 쓴다(예: Skydive, Claude Duet, GPT-6.3 Astra, Gemini Titanium). 처음 보는 이름을 한국어로 소리 나는 대로 옮기지 않는다."
)
_CLAIM = {"type": "object", "properties": {"model": {"type": "string"}, "bench": {"type": "string"}, "value": {"type": "string"}},
          "required": ["model", "bench", "value"], "additionalProperties": False}
DETAIL_SCHEMA = {"type": "object", "properties": {
    "week_ko": {"type": "string"},
    "items": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "title_ko": {"type": "string"}, "summary_ko": {"type": "string"}, "why_ko": {"type": "string"},
        "claims": {"type": "array", "items": _CLAIM}},
        "required": ["id", "title_ko", "summary_ko", "why_ko", "claims"], "additionalProperties": False}},
    "co_lines": {"type": "array", "items": {"type": "object", "properties": {"co": {"type": "string"}, "line": {"type": "string"}},
                                            "required": ["co", "line"], "additionalProperties": False}},
    "trends": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "text": {"type": "string"}, "ids": {"type": "array", "items": {"type": "string"}}},
        "required": ["title", "text", "ids"], "additionalProperties": False}}},
    "required": ["week_ko", "items", "co_lines", "trends"], "additionalProperties": False}


def _names() -> dict[str, str]:
    return {**{c[0]: c[1] for c in COMPANIES}, "etc": ETC[1]}


def _src_text(x: dict) -> str:
    return f"{x['title']} {x.get('desc', '')}"


def _ok_text(t: str, src: str, limit: int) -> str:
    t = re.sub(r"\s+", " ", (t or "")).strip()
    if not t or len(t) > limit or not _nums(t) <= (_nums(src) | _ko_units(src)):
        return ""
    return t


def _claims(it: dict, src: str) -> list[dict]:
    """벤치마크 이름·값이 기사 제목·설명에 그대로 있을 때만"""
    out, low = [], src.lower()
    for c in it.get("claims") or []:
        bench, val, model = (str(c.get(k) or "").strip() for k in ("bench", "value", "model"))
        if not bench or not val or not model or bench.lower() not in low or not _nums(val) or not _nums(val) <= _nums(src) \
                or val.replace(",", "").split("%")[0].strip().lower() not in low.replace(",", ""):
            continue
        out.append({"model": model[:60], "bench": bench[:60], "value": val[:20]})
    return out[:3]


def norm_event(s: str | None, fallback: str) -> str:
    k = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:60].strip("-")
    return k if len(k) >= 3 else fallback


def known_events(hist: dict, today: date, until: date | None = None) -> list[tuple[str, dict]]:
    """1차 분류에 보여 줄 지난 사건: 최근 EVENT_CONTEXT_DAYS 일, 화면에 나왔거나 중요도 2 이상을 먼저, 최근 순.
    until: 이 날 뒤에 처음 나온 사건은 빼기(지난 주 채우기 때 '앞으로 나올 사건'에 옛 기사를 붙이지 않게)"""
    cut = (today - timedelta(days=EVENT_CONTEXT_DAYS)).isoformat()
    last = until.isoformat() if until else "9999"
    rows = [(k, e) for k, e in hist.get("events", {}).items() if (e.get("last") or "") >= cut and (e.get("first") or "") <= last]
    rows.sort(key=lambda kv: (bool(kv[1].get("shown")) or (kv[1].get("imp") or 1) >= 2, kv[1].get("last") or "", kv[0]), reverse=True)
    return rows[:EVENT_CONTEXT_MAX]


def triage_prompt(items: list[dict], known: list[tuple[str, dict]]) -> str:
    names = _names()
    lines = ["[지난 사건] (키 | 회사 | 처음 본 날 | 제목)"]
    lines += [f"- {k} | {names.get(e.get('co'), e.get('co'))} | {e.get('first', '')} | {str(e.get('title', ''))[:70]}" for k, e in known] \
        or ["- (없음)"]
    lines += ["", "[기사]"]
    for x in items:
        lines.append(f"[{x['id']}] ({names.get(x['co'], x['co'])}, {x['date']}, {x['source'] or '출처 미상'}) {x['title']}")
        if x.get("desc"):
            lines.append(f"  설명: {x['desc'][:200]}")
    return "\n".join(lines)


def check_triage(r: dict, items: list[dict]) -> dict[str, dict]:
    by = {x["id"]: x for x in items}
    out: dict[str, dict] = {}
    for it in (r or {}).get("items", []):
        x = by.get(str(it.get("id")))
        if not x:
            continue
        ev = norm_event(it.get("event"), f"{x['co']}-{x['id']}")
        if not it.get("relevant"):
            out[x["id"]] = {"relevant": False, "event": ev}
            continue
        typ = it.get("type") if it.get("type") in TYPES else "other"
        try:
            imp = max(1, min(3, int(it.get("imp") or 1)))
        except (TypeError, ValueError):
            imp = 1
        tags: list[str] = []
        for t in it.get("tags") or []:
            if t in TAGS and t not in tags:
                tags.append(t)
        nt = re.sub(r"\s+", " ", str(it.get("new_tag") or "")).strip()
        if not 2 <= len(nt) <= 12 or re.search(r"[^\w\s·\-]", nt) or (_nums(nt) - _nums(_src_text(x))) or nt in TAGS.values():
            nt = ""
        org = re.sub(r"[^\w .&\-]", "", str(it.get("org") or "")).strip()[:30]
        g = {"relevant": True, "type": typ, "imp": imp, "event": ev, "new_info": bool(it.get("new_info", True)), "tags": tags[:3],
             "new_tag": nt, "org": org}
        out[x["id"]] = {k: v for k, v in g.items() if v not in ("", [])}  # 빈 값은 저장하지 않음(기록 파일 크기)
    return out


def needs_triage(x: dict, seen: dict) -> bool:
    s = seen.get(x["id"])
    return s is None or "event" not in s


def apply_triage(items: list[dict], hist: dict, llm, today: date, task: str = "rank", until: date | None = None) -> int:
    """1차 분류(아직 안 한 기사만). task: 이번 판은 rank(Flash 먼저), 지난 주 채우기는 backfill(Flash-Lite — Flash 하루 몫 보호).
    TRIAGE_BATCH 건씩 회사 순서대로 나눠 묻고, 앞 묶음에서 붙인 사건 키를 뒤 묶음의 [지난 사건]에 넣어 같은 사건은 같은 키를 쓰게 한다.
    한 묶음이 실패해도 다음 묶음은 묻고(두 번 잇달아 실패하면 그 돌기는 멈춤), 실패한 묶음은 잠깐 쉬었다가 한 번 더 묻는다.
    하나도 못 받으면 마지막 오류를 올린다."""
    seen = hist.setdefault("seen", {})
    todo = sorted((x for x in items if needs_triage(x, seen)), key=lambda x: x["date"], reverse=True)[:TRIAGE_MAX]
    if not todo:
        return 0
    order = {c[0]: i for i, c in enumerate([*COMPANIES, ETC])}
    todo.sort(key=lambda x: (order.get(x["co"], 99), -_ord(x["date"])))
    known = known_events(hist, today, until)
    fresh: dict[str, dict] = {}
    pending = [todo[i:i + TRIAGE_BATCH] for i in range(0, len(todo), TRIAGE_BATCH)]
    n, last = 0, None
    for rnd in range(2):  # 두 번째 돌기: 실패한 묶음만(과부하가 잠깐 풀리기를 기다렸다가)
        if rnd:
            if not pending or type(last).__name__ == "RequestCapReached":
                break
            log(f"info: 1차 분류 실패 묶음 {len(pending)}개를 다시 물음")
            SLEEP(TRIAGE_RETRY_WAIT)
        failed: list[list[dict]] = []
        fails = 0
        for k, batch in enumerate(pending):
            ctx = list(fresh.items())[-150:] + [kv for kv in known if kv[0] not in fresh]
            try:
                r = llm.json_call(task=task, system=TRIAGE_SYSTEM, user=triage_prompt(batch, ctx), schema=TRIAGE_SCHEMA, max_tokens=32000)
            except Exception as e:  # noqa: BLE001
                fails, last = fails + 1, e
                failed.append(batch)
                log(f"warn: 1차 분류 묶음 실패({len(batch)}건): {type(e).__name__} {e}"[:220])
                if fails >= 2 or type(e).__name__ == "RequestCapReached":
                    failed += pending[k + 1:]
                    break
                continue
            fails = 0
            got = check_triage(r, batch)
            for x in batch:
                g = got.get(x["id"])
                if g is None:
                    continue
                old = seen.get(x["id"], {})
                keep = {kk: old[kk] for kk in ("title_ko", "summary_ko", "why_ko", "claims", "ko_tries", "t_ko", "t_tries") if old.get(kk)}
                if old.get("retried"):  # 예전 형식: 한국어 제목을 한 번 다시 물었음
                    keep["ko_tries"] = max(keep.get("ko_tries", 0), 1)
                seen[x["id"]] = {"date": x["date"], **keep, **g}
                if g.get("relevant") and g.get("event") and g["event"] not in fresh and g["event"] not in hist.get("events", {}):
                    fresh[g["event"]] = {"co": x["co"], "first": x["date"], "title": x["title"][:70]}
            n += len(got)
        pending = failed
    if not n and last is not None:
        raise last
    return n


def unclassified(items: list[dict], seen: dict) -> int:
    """1차 분류를 받지 못한 기사 수(관련 없음으로 분류된 기사는 분류된 것)"""
    return sum(1 for x in items if needs_triage(x, seen))


def covered_ok(items: list[dict], seen: dict, failed: int, queries: int) -> bool:
    """이 기간을 '모았다'고 칠지: 검색 실패 30% 이하 + 분류 못 한 기사 10% 이하(나머지는 다음 실행에서 다시 모음)"""
    return bool(items) and failed * 10 <= max(1, queries) * 3 and unclassified(items, seen) * 10 <= len(items)


def _co(x: dict, g: dict) -> str:
    """기타 기업 기사라도 AI 가 찾은 주인공 회사가 추적 회사면 그 회사로"""
    if x["co"] == ETC[0] and g.get("org"):
        return company_of(g["org"])
    return x["co"]


def is_known(e: dict | None, start: date, today: date) -> bool:
    """이미 나온 사건: 이번 창보다 먼저 보도됐거나, 앞선 판(SHOWN_GAP_DAYS 이상 전 실행)에서 화면에 보여 준 사건"""
    if not e:
        return False
    gap = (today - timedelta(days=SHOWN_GAP_DAYS)).isoformat()
    return (e.get("first") or "9999") < start.isoformat() or any(w <= gap for w in e.get("shown", []))


def cluster_events(items: list[dict], seen: dict, hist: dict, today: date, days: int = LOOKBACK_DAYS) -> list[dict]:
    """같은 사건 기사 묶기 + 점수(중요도·신규성·보도량·최신).
    AI 분류가 없는 기사는 각자 한 사건(중요도는 예전 분류가 있으면 그 값, 없으면 1). 분류 없는 기타 기업 기사는 뺀다(잡음)."""
    events = hist.get("events", {})
    start = today - timedelta(days=days - 1)
    groups: dict[str, list[dict]] = {}
    for x in items:
        g = seen.get(x["id"])
        if g is not None and g.get("relevant") is False:
            continue
        if (g is None or "event" not in g) and x["co"] == ETC[0]:
            continue
        groups.setdefault((g or {}).get("event") or f"{x['co']}-{x['id']}", []).append(x)
    out = []
    for key, xs in groups.items():
        info = {x["id"]: (seen.get(x["id"]) or {}) for x in xs}
        cos = Counter(_co(x, info[x["id"]]) for x in xs)
        named = [c for c, _ in cos.most_common() if c != ETC[0]]
        co = named[0] if named else ETC[0]
        imp = max((i.get("imp") or 1) for i in info.values())
        novel = "new" if not is_known(events.get(key), start, today) else \
            "follow" if any(i.get("new_info") for i in info.values()) else "repeat"

        def order(x, novel=novel, info=info):
            i = info[x["id"]]
            d = _ord(x["date"])
            return (bool(i.get("new_info")) if novel != "new" else True, i.get("imp") or 1, bool(i.get("title_ko")),
                    d if novel == "follow" else -d)
        xs = sorted(xs, key=order, reverse=True)  # 대표 기사: (후속이면 새 사실 있는) 중요도 높은 기사, 새 사건은 첫 보도
        rep = xs[0]
        ri = info[rep["id"]]
        dates = sorted(x["date"] for x in xs)
        try:
            recency = max(0.0, min(1.0, (date.fromisoformat(dates[-1]) - start).days / max(1, days - 1))) * 0.5
        except ValueError:
            recency = 0.0
        tags = [t for t, _ in Counter(t for i in info.values() for t in i.get("tags", [])).most_common(3)]
        typ = ri.get("type") or Counter(i.get("type") for i in info.values() if i.get("type")).most_common(1)[0][0] \
            if any(i.get("type") for i in info.values()) else "other"
        focus = 1.0 if typ == "agent" or AGENT_TAGS & set(tags) else FOCUS_W.get(typ, 0.0)
        score = IMP_W.get(imp, 1.0) + NOV_W[novel] + min(1.5, 0.5 * math.log2(len(xs))) + recency + focus
        new_tags = Counter(i.get("new_tag") for i in info.values() if i.get("new_tag"))
        orgs = Counter(i.get("org") for i in info.values() if i.get("org"))
        srcs: list[str] = []
        for x in xs[1:]:
            if x["source"] and x["source"] != rep["source"] and x["source"] not in srcs:
                srcs.append(x["source"])
        types = Counter(i.get("type") for i in info.values() if i.get("type"))
        fresh = sorted({x["date"] for x in xs if info[x["id"]].get("new_info")})
        out.append({"key": key, "co": co, "rep": rep, "items": xs, "imp": imp, "novel": novel, "related": len(xs),
                    "srcs": srcs[:3], "tags": tags, "new_tag": new_tags.most_common(1)[0][0] if new_tags else "",
                    "org": ri.get("org") or (orgs.most_common(1)[0][0] if orgs else ""),
                    "type": typ,
                    "ai": "event" in ri, "first": dates[0], "last": dates[-1], "fresh": fresh, "score": round(score, 2)})
    return sorted(out, key=lambda c: (-c["score"], c["last"], c["key"]))


def _ord(d: str) -> int:
    try:
        return date.fromisoformat(d).toordinal()
    except ValueError:
        return 0


def select_clusters(clusters: list[dict]) -> tuple[list[dict], list[dict]]:
    """점수순으로 회사마다 3건(기타 기업 6건), '다시 보도'는 회사마다 1건까지. 나머지는 others."""
    sel, others = [], []
    per, rep_n = Counter(), Counter()
    for c in clusters:
        cap = KEEP_ETC if c["co"] == "etc" else KEEP_PER_COMPANY
        if per[c["co"]] < cap and (c["novel"] != "repeat" or rep_n[c["co"]] < MAX_REPEAT_PER_CO) and len(sel) < KEEP_TOTAL:
            sel.append(c)
            per[c["co"]] += 1
            rep_n[c["co"]] += c["novel"] == "repeat"
        else:
            others.append(c)
    return sel, others


def _cluster_src(c: dict) -> str:
    return " ".join(_src_text(x) for x in c["items"])


def needs_ko(s: dict) -> bool:
    return bool(s.get("relevant", True)) and not s.get("title_ko") and s.get("ko_tries", 0) < 2


def detail_prompt(sel: list[dict], seen: dict, needs: set[str]) -> str:
    names = _names()
    lines = []
    for c in sel:
        x = c["rep"]
        g = seen.get(x["id"]) or {}
        who = names.get(c["co"], c["co"]) + (f"·{c['org']}" if c["co"] == "etc" and c.get("org") else "")
        mark = " [요약 필요]" if x["id"] in needs else ""
        lines.append(f"[{x['id']}] (co={c['co']} {who}, {x['date']}, {x['source'] or '출처 미상'}, [{NOV_KO[c['novel']]}], "
                     f"관련 기사 {c['related']}건){mark} {x['title']}")
        if x.get("desc"):
            lines.append(f"  설명: {x['desc'][:200]}")
        for y in c["items"][1:3]:
            lines.append(f"  같은 사건 다른 기사: {y['title'][:150]}")
        if not mark and g.get("title_ko"):
            lines.append(f"  한국어 제목: {g['title_ko']}")
    return "\n".join(lines)


def check_detail(r: dict, sel: list[dict], needs: set[str]) -> tuple[dict[str, dict], dict[str, str], list[dict], str]:
    """2차 응답 검증: 기사에 없는 숫자가 든 문장은 버림. 회사 한 줄은 그 회사 기사들, 트렌드는 근거 기사들 기준."""
    r = r if isinstance(r, dict) else {}
    reps = {c["rep"]["id"]: c for c in sel}
    items: dict[str, dict] = {}
    for it in r.get("items", []):
        i = str(it.get("id"))
        c = reps.get(i)
        if not c or i not in needs:
            continue
        src = _cluster_src(c)
        items[i] = {"title_ko": _ok_text(it.get("title_ko"), src, 60), "summary_ko": _ok_text(it.get("summary_ko"), src, 140),
                    "why_ko": _ok_text(it.get("why_ko"), src, 140), "claims": _claims(it, src)}
    by_co: dict[str, list[str]] = {}
    for c in sel:
        by_co.setdefault(c["co"], []).append(_cluster_src(c))
    lines: dict[str, str] = {}
    for cl in r.get("co_lines", []):
        co = _co_id(cl.get("co"))
        t = _ok_text(cl.get("line"), " ".join(by_co.get(co, [])), 90) if co in by_co else ""
        if t:
            lines[co] = t
    trends = []
    for t in r.get("trends", [])[:3]:
        ids = [i for i in dict.fromkeys(str(i) for i in (t.get("ids") or [])) if i in reps][:4]
        if not ids:
            continue
        src = " ".join(_cluster_src(reps[i]) for i in ids)
        title, text = _ok_text(t.get("title"), src, 30), _ok_text(t.get("text"), src, 170)
        if title and text:
            trends.append({"title": title, "text": text, "ids": ids})
    week = _ok_text(r.get("week_ko"), " ".join(_cluster_src(c) for c in sel), 220)
    return items, lines, trends, week


def _co_id(s) -> str:
    """AI 가 돌려준 회사 표기(id·영문·한국어 이름) → id (예: 'OpenAI'·'오픈AI' → openai, '기타 기업' → etc)"""
    t = re.sub(r"\s+", " ", str(s or "")).strip().lower()
    for c in [*COMPANIES, ETC]:
        if t in (c[0], c[1].lower(), c[2].lower(), c[1].split()[0].lower()):
            return c[0]
    return ETC[0] if t in ("기타", "other", "others") else t


def _detail_score(res: tuple) -> int:
    items, lines, trends, week = res
    return sum(1 for v in items.values() if v.get("title_ko")) + len(lines) + 2 * len(trends) + bool(week)


def _detail_weak(res: tuple, sel: list[dict], needs: set[str], model: str) -> bool:
    """가벼운 대체 모델(Flash-Lite)이 답했거나, 회사 한 줄·트렌드·한국어 제목이 많이 빠졌으면 한 번 더 물을 만하다"""
    items, lines, trends, _week = res
    cos = {c["co"] for c in sel}
    ok = sum(1 for i in needs if (items.get(i) or {}).get("title_ko"))
    return "lite" in model or len(lines) * 10 < len(cos) * 6 or len(trends) < min(3, len(sel)) or ok * 10 < len(needs) * 8


def _merge_detail(a: tuple, b: tuple) -> tuple:
    """두 번째 답(b)을 앞세우고 빠진 것만 첫 답(a)으로 채움"""
    ia, la, ta, wa = a
    ib, lb, tb, wb = b
    items = dict(ia)
    for k, v in ib.items():
        old = ia.get(k) or {}
        items[k] = {f: v.get(f) or old.get(f) for f in ("title_ko", "summary_ko", "why_ko", "claims")}
    return items, {**la, **lb}, (tb if len(tb) >= len(ta) else ta), (wb or wa)


def _served(llm, task: str) -> str:
    return ((getattr(llm, "_working", None) or {}).get(task) or [""])[0]


def apply_detail(sel: list[dict], hist: dict, llm, prev: dict) -> tuple[dict, list, str]:
    """2차: 요약이 필요한 기사 + 회사별 한 줄 + 핵심 트렌드 3개 + 이번 주 한 줄. 고른 기사가 지난번과 같고 새로 요약할 것도 없으면 그대로.
    과부하로 가벼운 대체 모델이 답했거나 빠진 것이 많으면, 요청 몫·시간이 남을 때 그 모델을 빼고 한 번 더 묻고 나은 쪽을 쓴다."""
    seen = hist.setdefault("seen", {})
    needs = {c["rep"]["id"] for c in sel if needs_ko(seen.get(c["rep"]["id"]) or {})}
    ids = [c["rep"]["id"] for c in sel]
    if not sel:
        return {}, [], ""
    if not needs and prev.get("co_lines") and sorted(str(y.get("id")) for y in prev.get("news", [])) == sorted(ids):
        return prev["co_lines"], prev.get("trends", []), prev.get("headline_ko", "")
    user = detail_prompt(sel, seen, needs)

    def ask() -> tuple:
        r = llm.json_call(task="summary", system=DETAIL_SYSTEM, user=user, schema=DETAIL_SCHEMA, max_tokens=24000)
        return check_detail(r, sel, needs)

    def note(res: tuple, model: str, tag: str = "") -> None:
        items, lines, trends, _w = res
        ok = sum(1 for i in needs if (items.get(i) or {}).get("title_ko"))
        log(f"info: 2차 요약{tag} — 모델 {model or '?'} · 한국어 제목 {ok}/{len(needs)} · 회사 한 줄 {len(lines)}/{len({c['co'] for c in sel})}"
            f" · 트렌드 {len(trends)}")

    res = ask()
    model = _served(llm, "summary")
    note(res, model)
    left = getattr(llm, "max_requests", 0) - getattr(llm, "requests", 0)
    expired = getattr(llm, "_expired", None)
    if _detail_weak(res, sel, needs, model) and left > 0 and not (expired and expired(300)):
        try:
            lite = {m for m in llm.models_for("summary") if "lite" in m} if hasattr(llm, "models_for") else set()
            if hasattr(llm, "skipped"):
                llm.skipped, llm._fails = set(lite), {}
                llm._working.pop("summary", None)
            SLEEP(30)
            res2 = ask()
            note(res2, _served(llm, "summary"), " 다시")
            if _detail_score(res2) >= _detail_score(res) or "lite" in model:
                res = _merge_detail(res, res2)
            else:
                res = _merge_detail(res2, res)
        except Exception as e:  # noqa: BLE001
            log(f"info: 2차 요약 다시 묻기 실패 — 첫 답 사용 ({type(e).__name__})")
    items, lines, trends, week = res
    for c in sel:
        i = c["rep"]["id"]
        if i not in needs:
            continue
        s = seen.setdefault(i, {"date": c["rep"]["date"], "relevant": True})
        g = items.get(i) or {}
        s.update({k: v for k, v in g.items() if v})
        s["ko_tries"] = s.get("ko_tries", 0) + 1
    return lines, trends, week


TITLE_SYSTEM = (
    "너는 AI 업계 기사 제목을 한국어로 옮기는 번역가다. 제목(id)마다 ko 를 채운다.\n"
    "- 뜻을 그대로 옮긴 자연스러운 한국어 기사 제목 45자 이내. 설명·평가를 덧붙이지 않는다. 제목이 중간에 잘려 있으면 아는 데까지만 옮긴다.\n"
    "- 제목에 없는 숫자·날짜·이름을 넣지 않는다. 수는 제목에 적힌 값 그대로, 단위만 한국어로(예: $17 billion → 170억 달러).\n"
    "- 회사 이름은 널리 쓰는 한국어 표기(오픈AI·구글·앤트로픽·딥시크·알리바바 등), 제품·모델·기능 이름은 영어 원문 그대로."
)
TITLE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "string"}, "ko": {"type": "string"}}, "required": ["id", "ko"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False}


def _is_ko(t: str | None) -> bool:
    return bool(re.search(r"[가-힣]", t or ""))


def event_ko(e: dict) -> str:
    """사건의 한국어 제목(예전 기록은 title 에 한국어 제목이 들어 있음). 없으면 빈 문자열"""
    return e.get("ko") or (e.get("title") if _is_ko(e.get("title")) else "") or ""


def translate_titles(rows: list[dict], llm, max_requests: int = TITLE_REQUESTS) -> int:
    """제목만 한국어로. rows: [{store(저장할 dict), title, co}] — 옮긴 제목은 store[t_ko], 물은 횟수는 store[t_tries](두 번까지).
    기사 제목에 없는 숫자가 들어간 답과 한글이 없는 답은 버린다. 요청이 실패하면 거기서 멈추고 다음 실행에서 이어서."""
    names, done = _names(), 0
    for k in range(0, min(len(rows), TITLE_BATCH * max_requests), TITLE_BATCH):
        batch = {f"t{i}": x for i, x in enumerate(rows[k:k + TITLE_BATCH], 1)}
        user = "\n".join(f"[{i}] ({names.get(x['co'], x['co'])}) {x['title']}" for i, x in batch.items())
        try:
            r = llm.json_call(task="title", system=TITLE_SYSTEM, user=user, schema=TITLE_SCHEMA, max_tokens=12000)
        except Exception as e:  # noqa: BLE001
            log(f"info: 제목 옮기기 멈춤({done}/{len(rows)}): {type(e).__name__} {e}"[:220])
            break
        for x in batch.values():
            x["store"]["t_tries"] = x["store"].get("t_tries", 0) + 1
        for it in (r or {}).get("items", []):
            x = batch.get(str(it.get("id")))
            ko = _ok_text(it.get("ko"), x["title"], 64) if x else ""
            if ko and _is_ko(ko):
                x["store"]["t_ko"] = ko
                done += 1
    return done


def apply_titles(shown: list[dict], hist: dict, llm, today: date) -> int:
    """한국어 제목이 없는 것: 이번 주 기사(카드·다른 소식) 먼저, 그다음 지난 주 목록에 나올 사건(가까운 주부터)"""
    seen = hist.setdefault("seen", {})
    rows = []
    for c in shown:
        s = seen.get(c["rep"]["id"])
        if s is not None and not s.get("title_ko") and not s.get("t_ko") and s.get("t_tries", 0) < 2 and not _is_ko(c["rep"]["title"]):
            rows.append({"store": s, "title": c["rep"]["title"], "co": c["co"]})
    n_now = len(rows)
    dup: set[int] = set()
    for _a, _b, _n, picks in reversed(weeks_pick(hist, today)):
        for _d, e in picks:
            if not event_ko(e) and not e.get("t_ko") and e.get("t_tries", 0) < 2 and e.get("title") and id(e) not in dup:
                dup.add(id(e))
                rows.append({"store": e, "title": e["title"], "co": e.get("co") or ETC[0]})
    if not rows:
        return 0
    n = translate_titles(rows, llm)
    for e in hist.get("events", {}).values():
        if e.get("t_ko"):  # 사건 기록에는 ko 하나로
            e["ko"] = e.pop("t_ko")
            e.pop("t_tries", None)
    log(f"info: 제목 옮기기 {n}/{len(rows)} (이번 주 {n_now} · 지난 주 {len(rows) - n_now})")
    return n


def weeks_pick(hist: dict, today: date, cap: int = PAST_ROWS) -> list[tuple[str, str, int, list[tuple[str, dict]]]]:
    """지난 11주(이번 주 칸 빼고) — [(시작, 끝, 사건 수, [(날짜, 사건)])]. 회사마다 중요한 2건을 먼저 넣고 나머지는 중요도·최신순"""
    out = []
    for a, b in bins_of(today)[:-1]:
        L = []
        for e in hist.get("events", {}).values():
            ds = [d for d in e.get("fresh") or [] if a <= d <= b]
            if ds:
                L.append((ds[0], e))
        L.sort(key=lambda x: (-(x[1].get("imp") or 1), not x[1].get("shown"), -_ord(x[0]), x[1].get("title") or ""))
        per: Counter = Counter()
        first, rest = [], []
        for x in L:
            co = x[1].get("co") or ETC[0]
            per[co] += 1
            (first if per[co] <= 2 else rest).append(x)
        out.append((a, b, len(L), (first + rest)[:cap]))
    return out


def past_of(hist: dict, today: date, cap: int = PAST_ROWS) -> list[dict]:
    """지난 주 다시 보기(최근 주부터): rows = [날짜, 회사, 유형, 중요도, 제목(한국어가 있으면 한국어), 영어 제목(한국어가 있을 때만), 기타 기업 이름].
    기사 주소는 길어서 넣지 않는다 — 화면에서 제목으로 Google 뉴스를 찾는 링크를 만든다."""
    out = []
    for a, b, n, picks in reversed(weeks_pick(hist, today, cap)):
        rows = []
        for d, e in picks:
            ko, title = event_ko(e), e.get("title") or ""
            rows.append([d, e.get("co") or ETC[0], e.get("type") or "other", e.get("imp") or 1, ko or title,
                         title if ko and title != ko else "", (e.get("org") or "") if e.get("co") == ETC[0] else ""])
        if rows:
            out.append({"from": a, "to": b, "n": n, "rows": rows})
    return out


def packed_size(data: dict) -> int:
    """비공개 앱 저장소에 들어갈 때의 크기: JSON 문자열을 다시 JSON 값으로 감싼 바이트 수"""
    return len(json.dumps(json.dumps(data, ensure_ascii=False, separators=(",", ":")), ensure_ascii=False).encode("utf-8"))


def news_item(c: dict, seen: dict) -> dict:
    x = c["rep"]
    g = seen.get(x["id"]) or {}
    y = {k: x[k] for k in ("id", "date", "title", "source", "url")}
    y["co"] = c["co"]
    y.update({k: g[k] for k in ("title_ko", "summary_ko", "why_ko") if g.get(k)})
    if g.get("t_ko") and not y.get("title_ko"):
        y["title_ko"] = g["t_ko"]
    y.update({"type": c["type"], "imp": c["imp"], "ai": c["ai"], "event": c["key"], "novel": c["novel"], "related": c["related"],
              "srcs": c["srcs"], "tags": c["tags"], "score": c["score"]})
    if c["new_tag"]:
        y["new_tag"] = c["new_tag"]
    if c.get("org"):
        y["org"] = c["org"]
    return y


def other_item(c: dict, seen: dict) -> dict:
    x = c["rep"]
    g = seen.get(x["id"]) or {}
    y = {"id": x["id"], "co": c["co"], "date": x["date"], "title": x["title"], "source": x["source"], "url": x["url"],
         "type": c["type"], "imp": c["imp"], "novel": c["novel"], "related": c["related"]}
    if c["tags"]:
        y["tags"] = c["tags"]
    if g.get("title_ko") or g.get("t_ko"):
        y["title_ko"] = g.get("title_ko") or g["t_ko"]
    if c.get("org"):
        y["org"] = c["org"]
    return y


def board_of(clusters: list[dict]) -> dict:
    """회사별 이번 주 사건 수(관련 기사 전체, 같은 사건은 1건)·유형별 수·새 사건 수·판도급(imp 3) 유형"""
    out: dict[str, dict] = {}
    for c in clusters:
        b = out.setdefault(c["co"], {"n": 0, "new": 0, "follow": 0, "repeat": 0, "types": {}, "hot": []})
        b["n"] += 1
        b[c["novel"]] += 1
        b["types"][c["type"]] = b["types"].get(c["type"], 0) + 1
        if c["imp"] >= 3 and c["type"] not in b["hot"]:
            b["hot"].append(c["type"])
    return out


def update_events(hist: dict, clusters: list[dict], sel: list[dict], today: date) -> None:
    """사건 기록: AI 로 분류한 사건만. fresh = 새 사건이면 첫 보도일, 후속이면 새 사실이 나온 날(12주 흐름·키워드는 이 날짜로 센다).
    sel(화면에 보여 준 사건)은 shown 에 오늘 날짜를 남긴다(다음 판의 '이미 본 소식' 판단)."""
    ev = hist.setdefault("events", {})
    seen = hist.get("seen", {})
    t = today.isoformat()
    for c in clusters:
        if not c["ai"]:
            continue
        e = ev.get(c["key"])
        if e is None:
            e = ev[c["key"]] = {"co": c["co"], "first": c["first"], "last": c["last"], "shown": [], "fresh": []}
        e["first"], e["last"] = min(e["first"], c["first"]), max(e["last"], c["last"])
        if c["co"] != ETC[0] or e.get("co") == ETC[0]:
            e["co"] = c["co"]
        e["type"], e["imp"] = c["type"], max(e.get("imp") or 1, c["imp"])
        e["tags"] = list(dict.fromkeys(c["tags"] + e.get("tags", [])))[:3]
        if c.get("org") and e["co"] == ETC[0]:
            e["org"] = c["org"]
        s = seen.get(c["rep"]["id"]) or {}
        ko = s.get("title_ko") or s.get("t_ko") or event_ko(e)
        e["title"] = (e.get("title") if e.get("title") and not _is_ko(e["title"]) else c["rep"]["title"])[:110]
        if ko:
            e["ko"] = ko[:64]
        add = [c["first"]] if c["novel"] == "new" else c["fresh"][:1] if c["novel"] == "follow" else []
        e["fresh"] = sorted(set(e.get("fresh", [])) | set(add))[-8:]
    for c in sel:
        if c["ai"] and c["key"] in ev and t not in ev[c["key"]]["shown"]:
            ev[c["key"]]["shown"] = (ev[c["key"]]["shown"] + [t])[-6:]
    cut = (today - timedelta(days=EVENT_KEEP_DAYS)).isoformat()
    hist["events"] = {k: e for k, e in ev.items() if (e.get("last") or "") >= cut}


def add_coverage(hist: dict, start: date, end: date, today: date) -> None:
    """모은 기간(겹치거나 붙은 구간은 합침). 12주 흐름에서 '자료 없음'과 '소식 없음'을 가른다."""
    cov = sorted([list(c) for c in hist.get("coverage", [])] + [[start.isoformat(), end.isoformat()]])
    merged: list[list[str]] = []
    for a, b in cov:
        if merged and date.fromisoformat(a) <= date.fromisoformat(merged[-1][1]) + timedelta(days=1):
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    cut = (today - timedelta(days=EVENT_KEEP_DAYS + 7)).isoformat()
    hist["coverage"] = [c for c in merged if c[1] >= cut]


def bins_of(today: date, n: int = HIST_WEEKS) -> list[tuple[str, str]]:
    """오늘로 끝나는 7일 칸 n 개(오래된 칸부터)"""
    return [((today - timedelta(days=7 * k + 6)).isoformat(), (today - timedelta(days=7 * k)).isoformat()) for k in range(n - 1, -1, -1)]


def _cov_days(cov: list, a: str, b: str) -> int:
    """칸 [a, b] 안에서 자료를 모은 날 수"""
    lo, hi = date.fromisoformat(a), date.fromisoformat(b)
    n = 0
    for x, y in cov:
        s, e = max(lo, date.fromisoformat(x)), min(hi, date.fromisoformat(y))
        n += max(0, (e - s).days + 1)
    return min(n, (hi - lo).days + 1)


def flow_of(hist: dict, today: date) -> dict:
    """회사별 12주 흐름: 칸마다 새로 나온(또는 새 사실이 나온) 사건 수·색 묶음별 수·판도급 수·대표 제목 2개"""
    bins = bins_of(today)
    cov = hist.get("coverage", [])
    cells: dict[str, list] = {}
    for e in hist.get("events", {}).values():
        hit = {i for i, (a, b) in enumerate(bins) for d in e.get("fresh") or [] if a <= d <= b}
        for i in sorted(hit):
            row = cells.setdefault(e.get("co") or ETC[0], [None] * len(bins))
            c = row[i] = row[i] or {"n": 0, "m": {}, "h": 0, "t": []}
            c["n"] += 1
            m = MACRO.get(e.get("type") or "other", "pa")
            c["m"][m] = c["m"].get(m, 0) + 1
            c["h"] += (e.get("imp") or 1) >= 3
            c["t"].append(((e.get("imp") or 1), bool(e.get("shown")), event_ko(e) or e.get("title") or ""))
    for row in cells.values():
        for c in row:
            if c:
                c["t"] = [t[:48] for _i, _s, t in sorted(c["t"], key=lambda z: (-z[0], not z[1]))[:2] if t]
    out = []
    for a, b in bins:
        n = _cov_days(cov, a, b)
        out.append({"from": a, "to": b, "ok": n >= 5, "days": n})  # 7일 중 5일 이상 모았으면 비교 가능
    return {"bins": out, "co": cells}


def tag_summary(hist: dict, today: date, clusters: list[dict]) -> list[dict]:
    """이번 주(최근 7일) 태그 수와 지난 4주(자료가 있는 주만) 평균 비교: new(지난 4주에 없음)·up(2건 이상, 2배 이상)·
    down(절반 이하)·flat, 비교할 지난 주가 없으면 base. AI 가 제안한 목록 밖 흐름(new_tag)은 free 로 따로."""
    bins = bins_of(today, 5)
    cov = hist.get("coverage", [])
    counts = [Counter() for _ in bins]
    for e in hist.get("events", {}).values():
        for i, (a, b) in enumerate(bins):
            if any(a <= d <= b for d in e.get("fresh") or []):
                counts[i].update(t for t in e.get("tags", []) if t in TAGS)
    prev = [counts[i] for i in range(len(bins) - 1) if _cov_days(cov, *bins[i]) >= 5]
    out = []
    for tid, n in counts[-1].items():
        p = [c.get(tid, 0) for c in prev]
        avg = sum(p) / len(p) if p else None
        if avg is None:
            st = "base"
        elif avg == 0:
            st = "new"
        elif n >= 2 and n >= 2 * avg:
            st = "up"
        elif n * 2 <= avg:
            st = "down"
        else:
            st = "flat"
        out.append({"id": tid, "label": TAGS[tid], "n": n, "prev": round(avg, 1) if avg is not None else None, "status": st})
    for tid in {t for c in prev for t in c} - set(counts[-1]):  # 지난 4주엔 있었는데 이번 주엔 없음
        avg = sum(c.get(tid, 0) for c in prev) / len(prev)
        if avg >= 1:
            out.append({"id": tid, "label": TAGS[tid], "n": 0, "prev": round(avg, 1), "status": "down"})
    free = Counter(c["new_tag"] for c in clusters if c.get("new_tag") and c["novel"] != "repeat")
    for label, n in free.most_common(4):
        out.append({"id": "x:" + label, "label": label, "n": n, "prev": None, "status": "new", "free": True})
    rank = {"new": 0, "up": 1, "base": 2, "flat": 2, "down": 3}
    return sorted(out, key=lambda t: (t.get("free", False), rank[t["status"]], -t["n"], t["label"]))


def claims_of(news: list[dict], seen: dict) -> list[dict]:
    out = []
    for y in news:
        for c in (seen.get(y["id"]) or {}).get("claims", []):
            out.append({**c, "co": y["co"], "id": y["id"], "date": y["date"], "url": y["url"], "source": y["source"]})
    return out[:20]


def ai_session(no_ai: bool, extra: int = 0):
    """(llm, done) — 키가 없거나 꺼져 있으면 (None, 아무것도 안 하는 done). done() 은 사용량 기록.
    extra: 지난 주 채우기 요청 수(주마다 1차 분류 1회) — 요청 상한·전체 시간 상한을 그만큼 늘린다."""
    def nothing() -> None:
        return None
    if no_ai or not os.environ.get("GEMINI_API_KEY"):
        return None, nothing
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        from budget import allowance, describe, nz_today
        from common import load_config
        from llm import make_llm
        from usage import record, used_today

        cfg = load_config()
        data_dir = ROOT / cfg["output"]["data_dir"]
        day = nz_today()
        left, info = allowance("daily-brief", used_today(data_dir, day), int(cfg["llm"].get("guaranteed", 7)), day)
        log(describe("daily-brief", left, info))
        if left < 1:
            log("warn: AI 예산 없음 — 기사 제목만 보여 줌")
            return None, nothing
        llm = make_llm(cfg)
        # 1차 분류 묶음(약 3) + 2차 요약 + 다시 묻기 1회 (+ 지난 주 채우기 주마다 약 3) + 제목 옮기기(평소 1회)
        llm.max_requests = 6 + 3 * extra + TITLE_REQUESTS
        if getattr(llm, "provider", "") == "gemini":
            # 이 수집기만의 설정: 1차 분류는 한 요청에 90건씩이라 응답이 길다 → 기다림을 늘림.
            # 지난 주 채우기(backfill)는 기준선이라 하루 몫이 넉넉한 Flash-Lite 를 먼저(Flash 하루 몫은 Daily Brief 몫으로 남김).
            llm.pcfg = {**llm.pcfg, "rank_timeout_seconds": max(240, int(llm.pcfg.get("rank_timeout_seconds") or 0)),
                        "backfill_timeout_seconds": 240, "backfill_model": BACKFILL_MODELS, "backfill_model_production": BACKFILL_MODELS,
                        "title_model": TITLE_MODELS, "title_model_production": TITLE_MODELS}
        if extra and getattr(llm, "deadline", 0):
            # 검색 시간까지 포함한 실행 전체 시간 — 지난 주 채우기 시간 제한 + 이번 판(검색·분류·요약) 25분. 바깥 한도는 워크플로 시간 제한
            llm.deadline = max(llm.deadline, BACKFILL_TIME_LIMIT + 1500)

        def done() -> None:
            if llm.requests:
                record(data_dir, day, llm.requests, cfg, kind="side")
        return llm, done
    except Exception as e:  # noqa: BLE001
        log(f"warn: AI 준비 실패: {type(e).__name__} {e}"[:300])
        return None, nothing


def prune_seen(hist: dict, today: date) -> None:
    cut = (today - timedelta(days=SEEN_DAYS)).isoformat()
    hist["seen"] = {k: v for k, v in hist.get("seen", {}).items() if (v.get("date") or "") >= cut}


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def run_backfill(client: httpx.Client, hist: dict, llm, live_start: date, weeks: int, warnings: list[str], today: date) -> None:
    """지난 weeks 주(이번 창 바로 앞에서 7일씩, 오래된 주부터)를 모아 1차 분류만 해 사건 기록에 넣는다.
    화면에 보여 주지 않는다(shown 없음). 12주 흐름·뜬 키워드의 기준선과 '이미 나온 사건' 판단에 쓰인다."""
    if llm is None:
        warnings.append("backfill: AI 를 쓸 수 없어 건너뜀")
        return
    stats: dict = {"budget": BACKFILL_RETRY_BUDGET}
    t0 = CLOCK()
    bad = 0
    for k in range(weeks, 0, -1):
        end = live_start - timedelta(days=1 + 7 * (k - 1))
        start = end - timedelta(days=6)
        if _cov_days(hist.get("coverage", []), start.isoformat(), end.isoformat()) >= 5:
            continue  # 이미 채운 주(앞선 실행)
        if CLOCK() - t0 > BACKFILL_TIME_LIMIT:
            warnings.append(f"backfill: 시간 제한으로 {start}부터 {k}주를 남김 — 다음 실행(backfill)에서 이어서")
            return
        now_k = datetime.combine(end + timedelta(days=1), datetime.min.time(), NZ)
        span = f"after:{(start - timedelta(days=1)).isoformat()}+before:{(end + timedelta(days=1)).isoformat()}"
        failed0, q0 = stats.get("failed", 0), stats.get("queries", 0)
        SLEEP(BACKFILL_PAUSE)
        items = collect_news(client, now_k, stats, 7, end, span, BACKFILL_PAUSE)
        failed, queries = stats.get("failed", 0) - failed0, stats.get("queries", 0) - q0
        if not items:
            warnings.append(f"backfill {start}~{end}: 기사 없음 (검색 실패 {failed}/{queries})")
            continue
        for m in BACKFILL_MODELS:  # 앞 주의 과부하 실패로 건너뛰기 목록에 오른 모델을 다시 쓸 수 있게
            getattr(llm, "skipped", set()).discard(m)
            getattr(llm, "_fails", {}).pop(m, None)
        try:
            apply_triage(items, hist, llm, end, task="backfill", until=end)
            bad = 0
        except Exception as e:  # noqa: BLE001
            bad += 1
            warnings.append(f"backfill {start}~{end}: AI 분류 실패 ({type(e).__name__}) — 이 주는 자료 없음으로"[:200])
            if bad >= 2 or type(e).__name__ == "RequestCapReached":
                warnings.append("backfill: 잇달아 실패해 멈춤 — 다음 실행(backfill)에서 이어서")
                return
            SLEEP(90)
            continue
        clusters = cluster_events(items, hist.get("seen", {}), hist, end, 7)
        update_events(hist, clusters, [], today)
        unk = unclassified(items, hist.get("seen", {}))
        if covered_ok(items, hist.get("seen", {}), failed, queries):
            add_coverage(hist, start, end, today)
        else:
            warnings.append(f"backfill {start}~{end}: 자료 부족(검색 실패 {failed}/{queries}, 분류 못 한 기사 {unk}/{len(items)}) "
                            "— 흐름에서 빗금으로, 다음 backfill 에서 다시")
        log(f"backfill {start}~{end}: 기사 {len(items)} · 사건 {sum(c['ai'] for c in clusters)} (새 {sum(c['ai'] and c['novel'] == 'new' for c in clusters)}) · "
            f"분류 못 함 {unk} · 검색 실패 {failed}/{queries}")


def prev_text(prev: dict, today: date) -> tuple[dict, list, str]:
    """AI 가 없거나 실패했을 때: 지난 판이 이번 주(6일 안)면 그 회사별 한 줄·흐름·한 줄 요약을 유지"""
    try:
        recent = date.fromisoformat(prev.get("week", {}).get("to", "")) >= today - timedelta(days=6)
    except ValueError:
        recent = False
    if not recent:
        return {}, [], ""
    return prev.get("co_lines") or {}, prev.get("trends") or [], prev.get("headline_ko") or ""


def reset_history(hist: dict, since: date) -> None:
    """since 날부터의 기록을 지움(분류·사건·모은 기간·화면 표시) — 규칙을 바꾼 뒤 그 기간을 새 규칙으로 다시 모을 때"""
    d = since.isoformat()
    hist["seen"] = {k: v for k, v in hist.get("seen", {}).items() if (v.get("date") or "") < d}
    ev = {}
    for k, e in hist.get("events", {}).items():
        if (e.get("first") or "") >= d:
            continue
        e["shown"] = [w for w in e.get("shown", []) if w < d]
        e["fresh"] = [w for w in e.get("fresh", []) if w < d]
        e["last"] = min(e.get("last") or e.get("first") or "", (since - timedelta(days=1)).isoformat())
        ev[k] = e
    hist["events"] = ev
    cov = []
    for a, b in hist.get("coverage", []):
        if a < d:
            cov.append([a, min(b, (since - timedelta(days=1)).isoformat())])
    hist["coverage"] = cov


def co_line_fallback(sel: list[dict], seen: dict, lines: dict) -> dict:
    """AI 의 회사 한 줄이 빠진 회사: 그 회사 상위 사건 한국어 제목 2개를 이어서(없으면 비움)"""
    out = dict(lines)
    for co in dict.fromkeys(c["co"] for c in sel):
        if out.get(co):
            continue
        ts = [(seen.get(c["rep"]["id"]) or {}).get("title_ko") for c in sel if c["co"] == co]
        ts = [t for t in ts if t][:2]
        if ts:
            out[co] = " · ".join(ts)
    return out


def carry_prev(items: list[dict], prev: dict, start: date, today: date) -> list[dict]:
    """같은 판을 다시 돌릴 때(지난 판이 오늘·어제 것 — '이미 본 소식' 판단과 같은 기준): 지난 판(카드·다른 소식)에 있던
    이번 창 안의 기사를 후보로 이어 받는다. 검색 결과가 바뀌어도 이미 고른 사건이 사라지지 않게(이미 분류한 기사라 AI 요청은
    늘지 않음). 주 1회 정기 실행은 지난 판이 일주일 전이라 영향 없음."""
    if str((prev.get("week") or {}).get("to") or "") < (today - timedelta(days=SHOWN_GAP_DAYS - 1)).isoformat():
        return items
    have = {x["id"] for x in items}
    s = start.isoformat()
    for y in [*(prev.get("news") or []), *(prev.get("others") or [])]:
        if not isinstance(y, dict) or y.get("id") in have or str(y.get("date") or "") < s or not str(y.get("url") or "").startswith("https://"):
            continue
        items.append({"id": y["id"], "co": y.get("co") or ETC[0], "date": y["date"], "title": y.get("title") or "",
                      "source": y.get("source") or "", "url": y["url"], "desc": ""})
        have.add(y["id"])
    return items


def build(now: datetime | None = None, client: httpx.Client | None = None, no_ai: bool = False,
          days: int = LOOKBACK_DAYS, backfill: int = 0, reset_from: date | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(NZ).date()
    start = today - timedelta(days=days - 1)
    prev = load_json(OUT, {})
    hist = load_json(HIST, {})
    hist.pop("weeks", None)
    if reset_from:
        reset_history(hist, reset_from)
        prev = {}  # 지난 판의 회사 한 줄·트렌드를 다시 쓰지 않게
        log(f"info: {reset_from} 부터의 기록을 지우고 다시 모음")
    warnings: list[str] = []
    stats: dict = {}
    partial = 0
    llm, done = ai_session(no_ai, extra=backfill)
    try:
        own = client is None
        client = client or httpx.Client(timeout=40, follow_redirects=True, headers={"User-Agent": UA})
        try:
            if backfill:
                run_backfill(client, hist, llm, start, backfill, warnings, today)
            items = carry_prev(collect_news(client, now, stats, days), prev, start, today)
            arena = collect_arena(client, hist, warnings)
        finally:
            if own:
                client.close()
        if stats.get("retries"):
            log(f"info: news 재시도 {stats['retries']}회 (대기 {stats.get('waited', 0)}초)")
        if stats.get("failed"):
            warnings.append(f"news: {stats['failed']}/{stats.get('queries', 0)} 검색 실패")
        if llm is not None and items:
            try:
                n = apply_triage(items, hist, llm, today)
                log(f"info: 1차 분류 {n}건 (후보 {len(items)})")
            except Exception as e:  # noqa: BLE001
                warnings.append(f"ai: 1차 분류 실패 ({type(e).__name__})")
                log(f"warn: 1차 분류 실패: {type(e).__name__} {e}"[:300])
        seen = hist.setdefault("seen", {})
        clusters = cluster_events(items, seen, hist, today, days)
        unk = [c for c in clusters if not c["ai"]]
        if llm is not None and unk and len(unk) < len(clusters):
            # 과부하로 일부 묶음만 분류됨 → 분류 못 한 기사(잡음·동명이인 섞임)는 카드·보드에서 빼고 다음 실행에서 다시 분류
            clusters = [c for c in clusters if c["ai"]]
            partial = sum(c["related"] for c in unk)
            warnings.append(f"ai: 분류하지 못한 기사 {partial}건은 이번 판에서 뺌 — 다음 실행에서 다시 분류")
        sel, rest = select_clusters(clusters)
        lines, trends, week = {}, [], ""
        detail_ok = False
        if llm is not None and sel:
            try:
                lines, trends, week = apply_detail(sel, hist, llm, prev)
                detail_ok = True
            except Exception as e:  # noqa: BLE001
                warnings.append(f"ai: 2차 요약 실패 ({type(e).__name__})")
                log(f"warn: 2차 요약 실패: {type(e).__name__} {e}"[:300])
        if llm is not None and sel:
            apply_titles(sel + rest[:OTHERS_MAX], hist, llm, today)
    finally:
        done()
    if not detail_ok:
        lines, trends, week = prev_text(prev, today)
    if llm is not None:
        lines = co_line_fallback(sel, seen, lines)
    news = [news_item(c, seen) for c in sel]
    others = [other_item(c, seen) for c in rest[:OTHERS_MAX]]
    board = board_of(clusters)
    fresh_run = bool(news)
    if not news and prev.get("news"):
        news, others, board = prev["news"], prev.get("others", []), prev.get("board", {})
        warnings.append("news: 새 기사를 받지 못해 이전 값 사용")
    if not arena["boards"] and prev.get("arena", {}).get("boards"):
        arena = prev["arena"]
        warnings.append("lmarena: 받지 못해 이전 값 사용")
    if fresh_run and any(c["ai"] for c in clusters):
        update_events(hist, clusters, sel, today)
        if covered_ok(items, seen, stats.get("failed", 0), stats.get("queries", 1)):
            add_coverage(hist, start, today, today)
    ids = {y["id"] for y in news}
    trends = [t for t in trends if any(i in ids for i in t.get("ids", []))]
    prune_seen(hist, today)
    data = {
        "updated": now.isoformat(timespec="minutes"),
        "week": {"from": start.isoformat(), "to": today.isoformat()},
        "companies": [{"id": c[0], "name": c[1], "ko": c[2], "grp": c[3]} for c in [*COMPANIES, ETC]],
        "groups": GROUPS,
        "headline_ko": week,
        "news": news,
        "others": others,
        "board": board,
        "co_lines": lines,
        "trends": trends,
        "tags": tag_summary(hist, today, clusters),
        "tag_labels": TAGS,
        "flow": flow_of(hist, today),
        "past": past_of(hist, today),
        "claims": claims_of(news, seen),
        "arena": arena,
        "links": LINKS,
        "ai": any(y.get("ai") for y in news),
        "partial": partial,  # 분류 못 해 뺀 기사 수 — 0 보다 크면 예비 예약이 한 번 더 돈다(못 한 것만 분류)
        "warnings": warnings,
    }
    for cap in (28, 22, 16, 10, 5, 0):  # 문서 하나 상한을 넘지 않게 지난 주 목록부터 줄임
        if packed_size(data) <= SIZE_MAX:
            break
        data["past"] = past_of(hist, today, cap)
        log(f"info: 크기를 맞추려고 지난 주 목록을 주마다 {cap}건으로 줄임")
    data["_hist"] = hist
    # AI 를 쓸 수 있었는데 이번 주 기사가 하나도 분류되지 않음(과부하·응답 잘림) → main 이 저장하지 않고 실패로 끝냄(예비 실행이 다시)
    data["_ai_failed"] = llm is not None and fresh_run and not any(c["ai"] for c in clusters)
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-ai", action="store_true", help="AI 없이(기사 제목만)")
    ap.add_argument("--days", type=int, default=LOOKBACK_DAYS, help="이번 판에 볼 기간(일, 기본 7 — 처음 한 번은 10 등)")
    ap.add_argument("--backfill", type=int, default=0, help="지난 N주를 모아 기록만 채우기(처음 한 번, 최대 11)")
    ap.add_argument("--reset-from", default="", help="이 날(YYYY-MM-DD)부터의 기록을 지우고 다시 모으기(규칙을 바꾼 뒤 한 번)")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    days = max(1, min(14, a.days))
    reset = date.fromisoformat(a.reset_from) if a.reset_from.strip() else None
    data = build(no_ai=a.no_ai, days=days, backfill=max(0, min(HIST_WEEKS - 1, a.backfill)), reset_from=reset)
    hist = data.pop("_hist")
    ai_failed = data.pop("_ai_failed", False)
    if not data["news"] and not data["arena"]["boards"]:
        log("error: AI 트렌드 자료를 하나도 받지 못함")
        return 1
    if ai_failed:
        for w in data["warnings"]:
            log("warn: " + w)
        # 판(ai-trends.json)은 지난 것을 그대로 두고, 기록만 저장(지난 주 채우기 결과를 잃지 않게 — 이번 주 분류 결과는 들어 있지 않음)
        HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        log("error: 이번 주 AI 분류가 모두 실패해 판을 저장하지 않음(기록만 저장) — 다음(예비) 실행에서 다시")
        return 1
    for w in data["warnings"]:
        log("warn: " + w)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_ai = sum(1 for y in data["news"] if y.get("ai"))
    nov = Counter(y.get("novel") for y in data["news"])
    log(f"ok: news {len(data['news'])} (AI {n_ai}, 새 {nov['new']}·후속 {nov['follow']}·반복 {nov['repeat']}) · "
        f"다른 소식 {len(data['others'])} · 흐름 {len(data['trends'])} · 태그 {len(data['tags'])} · claims {len(data['claims'])} · "
        f"지난 주 {sum(len(w['rows']) for w in data['past'])}건/{len(data['past'])}주 · "
        f"사건 기록 {len(hist.get('events', {}))} · 크기 {OUT.stat().st_size // 1024}KB(저장소에서 {packed_size(data) // 1024}KB) · lmarena "
        + (", ".join(f"{b['id']} {len(b['rows'])}@{b['asof']}" for b in data["arena"]["boards"]) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
