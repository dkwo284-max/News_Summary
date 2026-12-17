"""커리어 레이더 'AI 트렌드' 탭 데이터: 주요 AI 기업의 이번 주 발표 + LMArena 순위 (주 1회).

- 기업별 Google 뉴스 RSS(키 없음, 최근 7일). 제목에 회사·모델 이름이 들어간 기사만, 회사당 후보 5건.
- LMArena 공식 리더보드 데이터셋(Hugging Face lmarena-ai/leaderboard-dataset, latest 스냅숏)을
  datasets-server 의 /filter 로 읽는다(키 없음). 사람 투표 기반의 독립 평가.
- AI(Gemini) 1요청: 기사마다 관련성·한국어 제목/요약·'왜 중요한가'·유형·중요도, 기사에 적힌 벤치마크 수치.
  기사 제목·설명에 없는 숫자가 들어간 문장은 버리고, 수치는 기사 원문에 있는 것만 남긴다(회사 발표·검증 전으로 표시).
- 지난 스냅숏과 비교한 순위 변화, 이미 요약한 기사(다시 묻지 않음)는 ai-trends-history.json 에 쌓는다.
- 개인 정보(CV 등)는 다루지 않는다. 개인 맞춤 적용은 비공개 앱 안에서만 한다.

결과: web/public/data/ai-trends.json, 기록: web/public/data/ai-trends-history.json
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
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
RSS = "https://news.google.com/rss/search?q={q}+when:{d}d&hl=en-US&gl=US&ceid=US:en"
HF_FILTER = "https://datasets-server.huggingface.co/filter"
HF_DATASET = "lmarena-ai/leaderboard-dataset"
LOOKBACK_DAYS = 7
PAUSE = 2.5             # Google 뉴스 검색 사이 간격(초) — 몰아서 부르면 429(요청 과다)로 막힘
RETRY_WAITS = (10, 30)  # 429·5xx 뒤 다시 묻기 전 대기(초). Retry-After 가 더 길면 그 값(최대 60초)
RETRY_BUDGET = 150      # 한 번 실행의 재시도 대기 합계 상한(초) — 전부 막힌 날 오래 끌지 않게
SLEEP = time.sleep      # 테스트에서 바꿔 끼움
PER_COMPANY = 5      # AI 에 보낼 회사당 후보 수
KEEP_PER_COMPANY = 3  # 화면에 남길 회사당 기사 수
KEEP_TOTAL = 36
SEEN_DAYS = 60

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
GROUPS = {"us": "미국", "eu": "유럽", "cn": "중국"}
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


def _ko_units(s: str) -> set[str]:
    """'$17 billion'·'€230 Million' 을 한국어 단위(조·억·만)로 정확히 옮겼을 때 나오는 숫자들 — 170억, 2억 3000만(3천만)"""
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
    return out


# ── 뉴스 ─────────────────────────────────────────────────────

def parse_feed(raw: bytes | str, co: str, name_re: str, now: datetime, days: int = LOOKBACK_DAYS) -> list[dict]:
    """Google 뉴스 RSS → [{id, co, date, title, source, url, desc}] (최근 days 일, 제목에 회사·모델 이름이 있는 것만)"""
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
        out.append({"id": item_id(url, title), "co": co, "date": when.astimezone(NZ).date().isoformat(),
                    "title": title[:200], "source": source[:60], "url": url, "desc": desc[:300]})
    return out


def get_rss(client: httpx.Client, q: str, stats: dict) -> httpx.Response:
    """429·5xx 면 잠시 기다렸다 다시(최대 2번, 실행 전체 대기 합계는 RETRY_BUDGET 까지)"""
    waits = list(RETRY_WAITS)
    while True:
        r = client.get(RSS.format(q=quote_plus(q), d=LOOKBACK_DAYS))
        if r.status_code not in (429, 500, 502, 503) or not waits:
            r.raise_for_status()
            return r
        w = waits.pop(0)
        try:
            w = max(w, min(60, int(r.headers.get("retry-after") or 0)))
        except ValueError:
            pass
        if stats.get("waited", 0) + w > RETRY_BUDGET:
            r.raise_for_status()
        stats["waited"] = stats.get("waited", 0) + w
        stats["retries"] = stats.get("retries", 0) + 1
        SLEEP(w)


def collect_news(client: httpx.Client, now: datetime, stats: dict) -> list[dict]:
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    out: list[dict] = []
    for i, (co, _name, _ko, _grp, q, name_re) in enumerate(COMPANIES):
        if i:
            SLEEP(PAUSE)
        stats["queries"] = stats.get("queries", 0) + 1
        try:
            r = get_rss(client, q, stats)
            items = parse_feed(r.content, co, name_re, now)
        except Exception as e:  # noqa: BLE001
            log(f"warn: news {co}: {type(e).__name__} {e}"[:200])
            stats["failed"] = stats.get("failed", 0) + 1
            continue
        got = 0
        for x in sorted(items, key=lambda x: x["date"], reverse=True):
            key = re.sub(r"\W+", "", x["title"].lower())[:60]
            if x["id"] in seen_ids or key in seen_titles:
                continue
            seen_ids.add(x["id"])
            seen_titles.add(key)
            out.append(x)
            got += 1
            if got >= PER_COMPANY:
                break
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
    snaps.append({"asof": asof, "ranks": {x["model"]: x["rank"] for x in rows}})
    return sorted(snaps, key=lambda s: s["asof"])[-keep:]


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
                       "extra": extra})
        if asof:
            dates.append(asof)
    return {"asof": max(dates) if dates else "", "boards": boards, "src": "LMArena leaderboard-dataset (Hugging Face)",
            "url": "https://lmarena.ai/leaderboard"}


# ── AI 요약 ──────────────────────────────────────────────────

AI_SYSTEM = (
    "너는 AI 업계 소식을 한국어로 정리하는 테크 애널리스트다. 독자는 뉴질랜드에서 일자리를 찾는 한국인 엔지니어·PM이며, "
    "면접에서 'AI 트렌드를 어떻게 따라가고 있나'에 답할 소재를 찾는다. 기사(id)마다 다음을 채운다.\n"
    "- relevant: 해당 회사의 AI 모델·제품·연구·안전·사업·정책·칩에 대한 실질적 소식이면 true. 주가 단순 등락, 의견 칼럼, 동명이인·무관한 회사, 같은 내용의 반복 기사면 false. false 면 나머지 글 필드는 빈 문자열.\n"
    "- title_ko: 자연스러운 한국어 제목(40자 이내). summary_ko: 무엇이 발표·보도됐는지 한 문장(90자 이내).\n"
    "- why_ko: 업계·일하는 방식 관점에서 왜 중요한지 한 문장(90자 이내). 예: 코딩·문서 업무 자동화, 비용 하락, 규제 변화, 경쟁 구도.\n"
    "- 주어진 제목·설명에 있는 사실만 쓴다. 기사에 없는 숫자·날짜·모델명·성능을 지어내지 않는다. 금액·수치는 기사 표기 그대로 쓰거나 값이 정확히 같은 한국어 단위로만 옮긴다(예: $17 billion → 170억 달러). 어림·반올림 금지. 회사·모델 이름은 원래 영문 표기를 써도 된다.\n"
    "- type: model(새 모델) product(제품·기능) agent(에이전트·코딩 도구) research(연구) safety(안전·정렬) business(투자·매출·제휴) policy(규제·소송) chip(칩·인프라) people(인사·조직) other.\n"
    "- imp: 1(참고) 2(주목) 3(업계 판도를 바꿀 발표 — 주요 신모델 공개, 대형 투자·인수, 핵심 규제). 3은 전체의 15% 이내.\n"
    "- claims: 기사 제목·설명에 벤치마크 이름과 점수가 함께 적혀 있을 때만 {model, bench, value}. value 는 기사 표기 그대로(예: '80.9%'). 없으면 빈 배열.\n"
    "마지막으로 week_ko: relevant 기사 전체를 보고 이번 주 흐름을 한국어 두 문장(150자 이내)으로. 기사에 없는 숫자는 쓰지 않는다."
)
AI_SCHEMA = {"type": "object", "properties": {
    "week_ko": {"type": "string"},
    "items": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string"}, "relevant": {"type": "boolean"}, "title_ko": {"type": "string"}, "summary_ko": {"type": "string"},
        "why_ko": {"type": "string"}, "type": {"type": "string", "enum": TYPES}, "imp": {"type": "integer"},
        "claims": {"type": "array", "items": {"type": "object", "properties": {
            "model": {"type": "string"}, "bench": {"type": "string"}, "value": {"type": "string"}},
            "required": ["model", "bench", "value"], "additionalProperties": False}}},
        "required": ["id", "relevant", "title_ko", "summary_ko", "why_ko", "type", "imp", "claims"], "additionalProperties": False}}},
    "required": ["week_ko", "items"], "additionalProperties": False}


def ai_prompt(items: list[dict]) -> str:
    names = {c[0]: c[1] for c in COMPANIES}
    lines = []
    for x in items:
        lines.append(f"[{x['id']}] ({names.get(x['co'], x['co'])}, {x['date']}, {x['source'] or '출처 미상'}) {x['title']}")
        if x.get("desc"):
            lines.append(f"  설명: {x['desc'][:240]}")
    return "\n".join(lines)


def _src_text(x: dict) -> str:
    return f"{x['title']} {x.get('desc', '')}"


def _ok_text(t: str, src: str, limit: int) -> str:
    t = re.sub(r"\s+", " ", (t or "")).strip()
    if not t or len(t) > limit or not _nums(t) <= (_nums(src) | _ko_units(src)):
        return ""
    return t


def check_ai(r: dict, items: list[dict]) -> tuple[dict[str, dict], str]:
    """AI 응답 검증: 길거나 기사에 없는 숫자가 들어간 문장은 버리고, 수치는 벤치마크 이름·값이 기사에 그대로 있을 때만."""
    by = {x["id"]: x for x in items}
    ok: dict[str, dict] = {}
    for it in (r or {}).get("items", []):
        x = by.get(str(it.get("id")))
        if not x:
            continue
        src = _src_text(x)
        if not it.get("relevant"):
            ok[x["id"]] = {"relevant": False}
            continue
        typ = it.get("type") if it.get("type") in TYPES else "other"
        try:
            imp = max(1, min(3, int(it.get("imp") or 1)))
        except (TypeError, ValueError):
            imp = 1
        claims = []
        low = src.lower()
        for c in it.get("claims") or []:
            bench, val, model = (str(c.get(k) or "").strip() for k in ("bench", "value", "model"))
            if not bench or not val or not model or bench.lower() not in low or not _nums(val) or not _nums(val) <= _nums(src) \
                    or val.replace(",", "").split("%")[0].strip().lower() not in low.replace(",", ""):
                continue
            claims.append({"model": model[:60], "bench": bench[:60], "value": val[:20]})
        ok[x["id"]] = {"relevant": True, "title_ko": _ok_text(it.get("title_ko"), src, 60), "summary_ko": _ok_text(it.get("summary_ko"), src, 140),
                       "why_ko": _ok_text(it.get("why_ko"), src, 140), "type": typ, "imp": imp, "claims": claims[:3]}
    all_src = " ".join(_src_text(x) for x in items)
    week = _ok_text(r.get("week_ko") if isinstance(r, dict) else "", all_src, 220)
    return ok, week


def _needs_ai(x: dict, seen: dict) -> bool:
    """처음 보는 기사, 또는 관련 기사인데 한국어 제목이 검사에서 빠진 기사(한 번만 다시)"""
    s = seen.get(x["id"])
    return s is None or bool(s.get("relevant") and not s.get("title_ko") and not s.get("retried"))


def apply_ai(items: list[dict], hist: dict, llm) -> str:
    seen = hist.setdefault("seen", {})
    todo = [x for x in items if _needs_ai(x, seen)]
    if not todo:
        return ""
    r = llm.json_call(task="summary", system=AI_SYSTEM, user=ai_prompt(todo), schema=AI_SCHEMA, max_tokens=16000)
    got, week = check_ai(r, todo)
    for x in todo:
        g = got.get(x["id"])
        if g is not None:
            seen[x["id"]] = {"date": x["date"], **g, **({"retried": True} if x["id"] in seen else {})}
    return week


def add_ai(items: list[dict], hist: dict, no_ai: bool) -> str:
    if no_ai or not os.environ.get("GEMINI_API_KEY"):
        return ""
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
            return ""
        llm = make_llm(cfg)
        llm.max_requests = 1
        try:
            return apply_ai(items, hist, llm)
        finally:
            if llm.requests:
                record(data_dir, day, llm.requests, cfg, kind="side")
    except Exception as e:  # noqa: BLE001
        log(f"warn: AI 요약 건너뜀: {type(e).__name__} {e}"[:300])
        return ""


def select_news(items: list[dict], seen: dict) -> list[dict]:
    """관련 기사만(AI 판정이 없으면 그대로), 회사마다 중요도·날짜 순 최대 3건, 전체 36건."""
    out = []
    for x in items:
        g = seen.get(x["id"])
        if g is not None and not g.get("relevant"):
            continue
        y = {k: x[k] for k in ("id", "co", "date", "title", "source", "url")}
        if g:
            y.update({k: g[k] for k in ("title_ko", "summary_ko", "why_ko", "type", "imp") if g.get(k)})
            y["ai"] = True
        else:
            y["ai"] = False
        out.append(y)
    keep: list[dict] = []
    for co in [c[0] for c in COMPANIES]:
        mine = sorted((y for y in out if y["co"] == co), key=lambda y: (-(y.get("imp") or 1), _neg_date(y["date"])))
        keep += mine[:KEEP_PER_COMPANY]
    keep.sort(key=lambda y: (-(y.get("imp") or 1), _neg_date(y["date"])))
    return keep[:KEEP_TOTAL]


def _neg_date(d: str) -> int:
    try:
        return -date.fromisoformat(d).toordinal()
    except ValueError:
        return 0


def claims_of(news: list[dict], seen: dict) -> list[dict]:
    out = []
    for y in news:
        for c in (seen.get(y["id"]) or {}).get("claims", []):
            out.append({**c, "co": y["co"], "id": y["id"], "date": y["date"], "url": y["url"], "source": y["source"]})
    return out[:20]


def prune_seen(hist: dict, today: date) -> None:
    cut = (today - timedelta(days=SEEN_DAYS)).isoformat()
    hist["seen"] = {k: v for k, v in hist.get("seen", {}).items() if (v.get("date") or "") >= cut}


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def build(now: datetime | None = None, client: httpx.Client | None = None, no_ai: bool = False) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(NZ).date()
    prev = load_json(OUT, {})
    hist = load_json(HIST, {})
    warnings: list[str] = []
    stats: dict = {}
    own = client is None
    client = client or httpx.Client(timeout=40, follow_redirects=True, headers={"User-Agent": UA})
    try:
        items = collect_news(client, now, stats)
        arena = collect_arena(client, hist, warnings)
    finally:
        if own:
            client.close()
    if stats.get("retries"):
        log(f"info: news 재시도 {stats['retries']}회 (대기 {stats.get('waited', 0)}초)")
    if stats.get("failed"):
        warnings.append(f"news: {stats['failed']}/{stats.get('queries', 0)} 검색 실패")
    week = add_ai(items, hist, no_ai)
    seen = hist.get("seen", {})
    news = select_news(items, seen)
    if not news and prev.get("news"):
        news = prev["news"]
        warnings.append("news: 새 기사를 받지 못해 이전 값 사용")
    if not arena["boards"] and prev.get("arena", {}).get("boards"):
        arena = prev["arena"]
        warnings.append("lmarena: 받지 못해 이전 값 사용")
    if not week and news and all(y.get("ai") for y in news) and prev.get("headline_ko") and prev.get("week", {}).get("to") == today.isoformat():
        week = prev["headline_ko"]  # 같은 날 다시 돌린 경우(새 기사 없음) 직전 한 줄 유지
    prune_seen(hist, today)
    data = {
        "updated": now.isoformat(timespec="minutes"),
        "week": {"from": (today - timedelta(days=LOOKBACK_DAYS - 1)).isoformat(), "to": today.isoformat()},
        "companies": [{"id": c[0], "name": c[1], "ko": c[2], "grp": c[3]} for c in COMPANIES],
        "groups": GROUPS,
        "headline_ko": week,
        "news": news,
        "claims": claims_of(news, seen),
        "arena": arena,
        "links": LINKS,
        "ai": any(y.get("ai") for y in news),
        "warnings": warnings,
    }
    data["_hist"] = hist
    return data


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    data = build(no_ai="--no-ai" in argv)
    hist = data.pop("_hist")
    if not data["news"] and not data["arena"]["boards"]:
        log("error: AI 트렌드 자료를 하나도 받지 못함")
        return 1
    for w in data["warnings"]:
        log("warn: " + w)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_ai = sum(1 for y in data["news"] if y.get("ai"))
    log(f"ok: news {len(data['news'])} (AI {n_ai}) · claims {len(data['claims'])} · lmarena "
        + (", ".join(f"{b['id']} {len(b['rows'])}@{b['asof']}" for b in data["arena"]["boards"]) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
