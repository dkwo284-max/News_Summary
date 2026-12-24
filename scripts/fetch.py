"""RSS 수집: 피드별 실패를 격리하고, 최근 N시간 기사만 가져온다."""
from __future__ import annotations

import calendar
import hashlib
import html
import json
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from urllib.parse import urlsplit

import feedparser
import httpx

from common import Article, log, outlet_name

TAG_RE = re.compile(r"<[^>]+>")
# "(서울=연합뉴스) 홍길동 기자 = " 같은 기사 머리 바이라인
BYLINE_RE = re.compile(r"^\s*[(\[][^)\]]{1,20}=[^)\]]{1,15}[)\]]\s*([^=]{0,40}?기자\s*=\s*)?")
WS_RE = re.compile(r"\s+")


def clean_text(s: str | None, limit: int = 400) -> str:
    s = html.unescape(TAG_RE.sub(" ", s or ""))
    s = WS_RE.sub(" ", s).strip()
    return s[:limit]


def _entry_time(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc)
    return None


def _split_google_title(title: str, entry) -> tuple[str, str | None]:
    """Google News titles look like 'Headline - Publisher'."""
    publisher = None
    src = entry.get("source")
    if isinstance(src, dict):
        publisher = src.get("title")
    if publisher and title.endswith(" - " + publisher):
        return title[: -len(publisher) - 3].strip(), publisher
    if " - " in title:
        head, tail = title.rsplit(" - ", 1)
        if len(tail) <= 40:
            return head.strip(), publisher or tail.strip()
    return title, publisher


def _host(url: str) -> str:
    host = urlsplit(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def parse_feed(raw: bytes | str, feed: dict, now: datetime, lookback_hours: int, max_items: int, url: str = "") -> list[Article]:
    parsed = feedparser.parse(raw)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"unparseable feed: {parsed.get('bozo_exception')!r}")
    cutoff = now - timedelta(hours=lookback_hours)
    # 피드별 제목 거르기 (정규식, 대소문자 무시): title_require 중 하나는 맞아야 하고 title_exclude 는 하나도 안 맞아야 함.
    # 이민 자문사·법무법인 블로그처럼 이민 외 글(회사 소식·다른 나라 이민·이민 일반 안내)이 섞인 피드용.
    req = [re.compile(p, re.I) for p in feed.get("title_require") or []]
    exc = [re.compile(p, re.I) for p in feed.get("title_exclude") or []]
    out: list[Article] = []
    for entry in parsed.entries:
        link = entry.get("link") or ""
        title = clean_text(entry.get("title"), 300)
        if not link or not title:
            continue
        if (req and not any(r.search(title) for r in req)) or any(r.search(title) for r in exc):
            continue
        published = _entry_time(entry)
        # 날짜 없는 항목은 최신으로 간주하지 않음 (오래된 고정 글 방지)
        if published is None or published < cutoff or published > now + timedelta(hours=2):
            continue
        source_name = feed["name"]
        google = feed.get("google_news") or "news.google.com" in url
        domain = _host(link)
        if google:
            title, publisher = _split_google_title(title, entry)
            source_name = outlet_name(publisher or source_name)
            src = entry.get("source")
            domain = _host(src.get("href", "")) if isinstance(src, dict) else ""
        desc = BYLINE_RE.sub("", clean_text(entry.get("summary") or entry.get("description"), 400))
        if google:
            desc = ""  # Google News 요약란은 제목/링크 목록이라 노이즈
        out.append(
            Article(
                id=hashlib.sha1(link.encode()).hexdigest()[:12],
                section=feed["section"],
                title=title,
                url=link,
                source=source_name,
                published=published,
                description=desc,
                feed_id=feed["id"],
                publisher_domain=domain,
            )
        )
        if len(out) >= max_items:
            break
    return out


def is_google(url: str) -> bool:
    return "news.google.com" in url


class GoogleGate:
    """구글 뉴스 요청을 한 줄로 세운다 — 같은 IP(GitHub Actions)에서 한꺼번에 보내면 429(요청 과다)로 막히기 때문.
    - 요청 사이 최소 간격(gap) + 약간의 무작위 간격
    - 429/503 이 오면 모든 구글 요청을 잠시 멈춘 뒤(Retry-After 또는 점점 길게) 같은 주소를 다시 시도
    - 기다림 총량(wait_budget)을 넘으면 더 기다리지 않고 실패로 넘김 (실행이 끝없이 길어지지 않게)"""

    def __init__(self, gap: float = 1.5, retries: int = 2, backoff: tuple = (10.0, 25.0), wait_budget: float = 240.0, sleep=time.sleep):
        self.gap, self.retries, self.backoff, self.wait_budget = gap, retries, backoff, wait_budget
        self.sleep = sleep
        self.lock = threading.Lock()
        self.next_at = 0.0
        self.waited = 0.0
        self.hits_429 = 0

    def _pause(self, sec: float) -> None:
        sec = max(0.0, sec)
        self.waited += sec
        if sec:
            self.sleep(sec)

    def get(self, client: httpx.Client, url: str) -> httpx.Response:
        with self.lock:   # 구글 요청은 한 번에 하나씩
            for attempt in range(self.retries + 1):
                self._pause(self.next_at - time.monotonic())
                r = client.get(url)
                self.next_at = time.monotonic() + self.gap + random.uniform(0, self.gap / 2)
                if r.status_code not in (429, 503):
                    return r
                self.hits_429 += 1
                if attempt >= self.retries:
                    return r
                ra = r.headers.get("Retry-After", "")
                wait = float(ra) if ra.isdigit() else self.backoff[min(attempt, len(self.backoff) - 1)]
                wait = min(wait, 60.0)
                if self.waited + wait > self.wait_budget:
                    return r   # 기다림 한도 초과 — 이 주소는 실패로
                log.info("google news %s — waiting %.0fs before retry (%d/%d)", r.status_code, wait, attempt + 1, self.retries)
                self._pause(wait)
            return r


def _download(client: httpx.Client, url: str, gate: GoogleGate | None = None) -> bytes:
    if url.startswith("file://"):
        return Path(url[7:]).read_bytes()
    r = gate.get(client, url) if (gate is not None and is_google(url)) else client.get(url)
    r.raise_for_status()
    return r.content


# ── 피드 캐시: 성공한 피드의 원문을 저장해 두었다가, 다음 실행에서 그 피드가 막히면 대신 쓴다 ──
# (GitHub Actions 캐시로 실행 사이에 이어짐. 저장소에는 커밋하지 않음. 기사 기간(lookback) 필터는 그대로 적용)
CACHE_MAX_AGE_H = 48


def _cache_path(cache_dir: Path, feed_id: str) -> Path:
    return cache_dir / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', feed_id)}.json"


def cache_save(cache_dir: Path | None, feed_id: str, url: str, raw: bytes, now: datetime) -> None:
    if cache_dir is None:
        return
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        _cache_path(cache_dir, feed_id).write_text(json.dumps({"saved_at": now.isoformat(), "url": url, "raw": raw.decode("utf-8", "replace")}), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log.debug("feed cache save failed %s: %s", feed_id, e)


def cache_load(cache_dir: Path | None, feed_id: str, now: datetime) -> tuple[str, str, float] | None:
    if cache_dir is None:
        return None
    try:
        d = json.loads(_cache_path(cache_dir, feed_id).read_text(encoding="utf-8"))
        age_h = (now - datetime.fromisoformat(d["saved_at"])).total_seconds() / 3600
        if 0 <= age_h <= CACHE_MAX_AGE_H:
            return d["raw"], d["url"], age_h
    except Exception:  # noqa: BLE001
        pass
    return None


def fetch_feed(client: httpx.Client, feed: dict, now: datetime, cfg_fetch: dict, gate: GoogleGate | None = None,
               cache_dir: Path | None = None) -> tuple[list[Article], str | None, str | None]:
    """Try url then fallbacks (구글이 아닌 주소 먼저), 모두 막히면 최근 48시간 안의 캐시. Returns (articles, used_url, error)."""
    errors = []
    reachable_url = None  # 응답은 정상이지만 최근 기사가 0건이었던 URL
    lookback = feed.get("lookback_hours", cfg_fetch["lookback_hours"])  # 피드별 기간 (이민 소식처럼 드문 피드는 길게)
    max_items = int(feed.get("max_items", cfg_fetch["max_items_per_feed"]))   # 피드별 상한(max_items)이 있으면 그것
    urls = [feed["url"], *feed.get("fallbacks", [])]
    urls = [u for u in urls if not is_google(u)] + [u for u in urls if is_google(u)]   # 막히기 쉬운 구글 뉴스는 뒤로
    for url in urls:
        try:
            raw = _download(client, url, gate)
            items = parse_feed(raw, feed, now, lookback, max_items, url)
            cache_save(cache_dir, feed["id"], url, raw, now)
            if items:
                return items, url, None
            reachable_url = reachable_url or url
        except Exception as e:  # noqa: BLE001 — 피드 하나 실패가 전체를 멈추면 안 됨
            errors.append(f"{url}: {type(e).__name__}: {e}"[:300])
    if reachable_url:
        return [], reachable_url, None
    cached = cache_load(cache_dir, feed["id"], now)
    if cached:
        raw, url, age_h = cached
        try:
            items = parse_feed(raw, feed, now, lookback, max_items, url)
            log.info("feed %s blocked — using cache from %.0fh ago (%d items)", feed["id"], age_h, len(items))
            return items, f"cache:{url}", None
        except Exception as e:  # noqa: BLE001
            errors.append(f"cache: {type(e).__name__}: {e}"[:200])
    return [], None, " | ".join(errors)


def in_season(feed: dict, now: datetime) -> bool:
    """feed.season(["MM-DD..MM-DD", ...], 뉴질랜드 날짜)이 있으면 그 기간에만 수집. 해를 넘는 범위도 됨."""
    ranges = feed.get("season")
    if not ranges:
        return True
    from zoneinfo import ZoneInfo
    md = now.astimezone(ZoneInfo("Pacific/Auckland")).strftime("%m-%d")
    for r in ranges:
        start, end = (x.strip() for x in str(r).split(".."))
        if (start <= md <= end) if start <= end else (md >= start or md <= end):
            return True
    return False


def fetch_all(cfg: dict, now: datetime | None = None, fixtures_dir: Path | None = None) -> tuple[list[Article], list[dict], list[dict]]:
    """Returns (articles, failures, feed_stats)."""
    now = now or datetime.now(timezone.utc)
    fcfg = cfg["fetch"]
    feeds = [f for f in cfg["feeds"] if f["enabled"] and in_season(f, now)]
    if fixtures_dir is not None:
        feeds = [
            {**f, "url": f"file://{fixtures_dir / (f['id'] + '.xml')}", "fallbacks": []}
            for f in feeds
        ]

    headers = {"User-Agent": fcfg["user_agent"], "Accept": "application/rss+xml, application/xml, text/xml, */*"}
    articles: list[Article] = []
    failures: list[dict] = []
    stats: list[dict] = []
    gcfg = fcfg.get("google_news") or {}
    gate = GoogleGate(gap=float(gcfg.get("gap_seconds", 1.5)), retries=int(gcfg.get("retries", 2)),
                      wait_budget=float(gcfg.get("wait_budget_seconds", 240)))
    cache_dir = None if fixtures_dir is not None else Path(fcfg.get("cache_dir", ".cache/feeds"))
    t0 = time.monotonic()
    with httpx.Client(timeout=fcfg["timeout_seconds"], headers=headers, follow_redirects=True) as client:
        # 구글이 아닌 피드는 동시에, 구글 뉴스 피드는 GoogleGate 가 한 줄로 세워 차례로 보낸다
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda f: (f, *fetch_feed(client, f, now, fcfg, gate, cache_dir)), feeds))
        # 막힌 피드는 잠시 쉬었다가 한 번 더 (구글 쪽 제한이 풀리는 경우가 많음)
        failed = [i for i, r in enumerate(results) if r[3]]
        if failed and fixtures_dir is None and gate.waited < gate.wait_budget:
            pause = float(gcfg.get("second_pass_pause_seconds", 30))
            log.info("feeds: %d failed — second pass after %.0fs", len(failed), pause)
            time.sleep(pause)
            for i in failed:
                f = results[i][0]
                again = fetch_feed(client, f, now, fcfg, gate, cache_dir)
                if not again[2]:
                    results[i] = (f, *again)
    log.info("feeds: google 429/503 %d time(s), waited %.0fs, total %.0fs", gate.hits_429, gate.waited, time.monotonic() - t0)
    for feed, items, used_url, err in results:
        stats.append({"id": feed["id"], "count": len(items), "url": used_url})
        if err:
            failures.append({"id": feed["id"], "name": feed["name"], "error": err})
            log.warning("feed failed: %s — %s", feed["id"], err)
        else:
            if used_url != feed["url"] and fixtures_dir is None:
                log.info("feed %s used fallback %s", feed["id"], used_url)
            log.info("feed %-22s %3d items", feed["id"], len(items))
        articles.extend(items)
    return articles, failures, stats
