"""트렌드 탭: 지금 뜨는 검색어·넷플릭스 Top 10·(키가 있으면) YouTube 인기·한국 박스오피스.

- Google Trends '지금 뜨는 검색어' RSS (한국·뉴질랜드, 키 없음). 그 나라에 사는 외국인이 모국어로 찾은 말은 빼고 검색량 순서로 놓는다
- Netflix Top 10 국가별 주간 순위 TSV (키 없음, 매주 화요일께 갱신)
- YouTube Data API 인기 차트 (YOUTUBE_API_KEY 가 있을 때만)
- KOBIS 일별 박스오피스 (KOBIS_API_KEY 가 있을 때만)
- AI(Gemini) 1요청: 처음 보는 검색어만 '왜 뜨나' 한 줄 + 분류. 관련 기사 제목에 없는 숫자는 버린다.

결과: web/public/data/trends.json, 누적 기록(며칠째 뜨는지·AI 설명 재사용): web/public/data/trends-history.json
"""
from __future__ import annotations

import csv
import html
import json
import os
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "web" / "public" / "data"
OUT, HIST = DATA / "trends.json", DATA / "trends-history.json"
UA = "DailyBriefBot/1.0 (+https://github.com/dkwo284-max/News_Summary)"
GEOS = ("KR", "NZ")
TZ = {"KR": ZoneInfo("Asia/Seoul"), "NZ": ZoneInfo("Pacific/Auckland")}
GT_RSS = "https://trends.google.com/trending/rss?geo={geo}"
NFLX_TSV = "https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv"
YT_API = "https://www.googleapis.com/youtube/v3/videos"
KOBIS = "https://www.kobis.or.kr/kobisopenapi/webservice/rest/boxoffice/searchDailyBoxOfficeList.json"
CATS = ["영상·방송", "영화·드라마", "음악", "스포츠", "연예·인물", "게임", "사회·사건", "정치", "경제·IT", "날씨·재난", "기타"]
KEEP_DAYS = 30


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def _tag(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _child(e: ET.Element, name: str) -> ET.Element | None:
    return next((c for c in e if _tag(c) == name), None)


def _text(e: ET.Element | None) -> str:
    return re.sub(r"<[^>]+>", "", html.unescape((e.text or "") if e is not None else "")).strip()


def parse_google_rss(xml_text: str, limit: int = 25) -> list[dict]:
    """Google Trends RSS → [{q, traffic, news:[{title,url,source}], pic}] (이름공간은 무시하고 태그 이름으로 찾는다)"""
    root = ET.fromstring(xml_text)
    out: list[dict] = []
    for it in root.iter():
        if _tag(it) != "item":
            continue
        q = _text(_child(it, "title"))
        if not q:
            continue
        news = []
        for n in it:
            if _tag(n) != "news_item":
                continue
            t, u = _text(_child(n, "news_item_title")), _text(_child(n, "news_item_url"))
            if t and u.startswith("http"):
                news.append({"title": t[:160], "url": u, "source": _text(_child(n, "news_item_source"))[:40]})
        x = {"q": q[:80], "traffic": _text(_child(it, "approx_traffic")), "news": news[:3]}
        pic = _text(_child(it, "picture"))
        if pic.startswith("https://"):
            x["pic"] = pic
        out.append(x)
        if len(out) >= limit:
            break
    return out


def _scripts(s: str) -> set[str]:
    """글에 쓰인 문자 종류: HANGUL·LATIN·THAI·CYRILLIC·CJK …"""
    return {unicodedata.name(c, "?").split()[0] for c in s if c.isalpha()}


def is_local(x: dict, geo: str) -> bool:
    """그 나라 사람들이 찾은 말인가. 구글은 언어와 상관없이 그 나라 '안에서' 찾은 말을 주므로 외국인이 모국어로 찾은 말이 섞인다.
    한국: 한글이 들어 있거나, 영문이면 관련 기사에 한국어 제목이 하나라도 있는 것. 뉴질랜드: 영문(마오리어 포함)이고 관련 기사도 영문인 것."""
    q, news = _scripts(x["q"]), [_scripts(n["title"]) for n in x["news"]]
    if geo == "KR":
        return "HANGUL" in q or (q <= {"LATIN"} and (any("HANGUL" in t for t in news) or (not news and x["q"].isascii())))
    return q <= {"LATIN"} and (not news or any("LATIN" in t and len(t) == 1 for t in news))


def volume(t: str) -> int:
    """'1000+'·'2K+'·'1만+' → 수"""
    m = re.match(r"([\d.,]+)\s*([KkMm만천]?)", t or "")
    return int(float(m[1].replace(",", "")) * {"k": 1e3, "m": 1e6, "만": 1e4, "천": 1e3}.get(m[2].lower(), 1)) if m else 0


def pick_local(google: dict[str, list[dict]]) -> dict[str, int]:
    """외국어 검색어를 빼고 검색량이 많은 순서로 놓는다(같으면 구글이 준 순서). 뺀 수를 돌려준다"""
    hidden = {}
    for geo, items in google.items():
        keep = [x for x in items if is_local(x, geo)]
        hidden[geo] = len(items) - len(keep)
        google[geo] = sorted(keep, key=lambda x: -volume(x["traffic"]))
    return hidden


def fetch_google(client: httpx.Client) -> dict[str, list[dict]]:
    res: dict[str, list[dict]] = {}
    for geo in GEOS:
        try:
            r = client.get(GT_RSS.format(geo=geo))
            r.raise_for_status()
            res[geo] = parse_google_rss(r.text)
        except Exception as e:  # noqa: BLE001
            log(f"warn: google trends {geo}: {type(e).__name__} {str(e)[:120]}")
    return res


def parse_netflix(lines, today: date, geos=GEOS) -> dict:
    """국가별 주간 TSV(줄 단위) → {geo: {week, tv:[…], films:[…]}}. 최근 5주만 읽어 지난주 순위와 비교한다."""
    rd = csv.reader(lines, delimiter="\t")
    head = next(rd, None)
    if not head:
        return {}
    ix = {k: i for i, k in enumerate(head)}
    need = ["country_iso2", "week", "category", "weekly_rank", "show_title"]
    if any(k not in ix for k in need):
        raise ValueError(f"netflix columns changed: {head[:8]}")
    cutoff = (today - timedelta(days=42)).isoformat()
    rows: dict[str, dict[str, dict[str, list]]] = {}
    for row in rd:
        if len(row) < len(head):
            continue
        geo, wk = row[ix["country_iso2"]], row[ix["week"]]
        if geo not in geos or wk < cutoff:
            continue
        rows.setdefault(geo, {}).setdefault(wk, {}).setdefault(row[ix["category"]], []).append(row)
    out = {}
    for geo, weeks in rows.items():
        ws = sorted(weeks, reverse=True)
        cur, prev = ws[0], (ws[1] if len(ws) > 1 else None)
        g = {"week": cur}
        for cat, key in (("TV", "tv"), ("Films", "films")):
            prev_rank = {}
            for r in (weeks.get(prev, {}).get(cat, []) if prev else []):
                prev_rank[(r[ix["show_title"]], r[ix["season_title"]] if "season_title" in ix else "")] = int(r[ix["weekly_rank"]])
            lst = []
            for r in sorted(weeks[cur].get(cat, []), key=lambda r: int(r[ix["weekly_rank"]])):
                title = r[ix["show_title"]]
                season = r[ix["season_title"]] if "season_title" in ix and r[ix["season_title"]] not in ("", "N/A") else ""
                wk_in = r[ix["cumulative_weeks_in_top_10"]] if "cumulative_weeks_in_top_10" in ix else ""
                lst.append({"rank": int(r[ix["weekly_rank"]]), "title": title, "season": season,
                            "weeks": int(wk_in) if wk_in.isdigit() else None,
                            "prev": prev_rank.get((title, r[ix["season_title"]] if "season_title" in ix else ""))})
            g[key] = lst
        out[geo] = g
    return out


def fetch_netflix(client: httpx.Client, today: date) -> dict:
    try:
        with client.stream("GET", NFLX_TSV, timeout=180) as r:
            r.raise_for_status()
            return parse_netflix(r.iter_lines(), today)
    except Exception as e:  # noqa: BLE001
        log(f"warn: netflix top10: {type(e).__name__} {str(e)[:120]}")
        return {}


YT_CAT = {"1": "영화·애니", "2": "자동차", "10": "음악", "15": "동물", "17": "스포츠", "20": "게임", "22": "인물·블로그", "23": "코미디",
          "24": "엔터테인먼트", "25": "뉴스·정치", "26": "노하우", "27": "교육", "28": "과학·기술", "30": "영화", "44": "예고편"}


def fetch_youtube(client: httpx.Client, key: str) -> dict:
    out = {}
    for geo in GEOS:
        try:
            r = client.get(YT_API, params={"part": "snippet,statistics", "chart": "mostPopular", "regionCode": geo, "maxResults": 20},
                           headers={"X-Goog-Api-Key": key})
            r.raise_for_status()
            lst = []
            for v in r.json().get("items", []):
                s, st = v.get("snippet", {}), v.get("statistics", {})
                lst.append({"id": v["id"], "title": s.get("title", "")[:120], "channel": s.get("channelTitle", "")[:60],
                            "published": s.get("publishedAt", "")[:10], "views": int(st["viewCount"]) if st.get("viewCount", "").isdigit() else None,
                            "cat": YT_CAT.get(s.get("categoryId", ""), "")})
            out[geo] = lst
        except Exception as e:  # noqa: BLE001  (키가 URL·로그에 나오지 않게 종류만 남김)
            log(f"warn: youtube {geo}: {type(e).__name__}")
    return out


def fetch_boxoffice(client: httpx.Client, key: str, now: datetime) -> dict | None:
    day = (now.astimezone(TZ["KR"]).date() - timedelta(days=1))
    try:
        r = client.get(KOBIS, params={"key": key, "targetDt": day.strftime("%Y%m%d")})
        r.raise_for_status()
        lst = r.json()["boxOfficeResult"]["dailyBoxOfficeList"]
        return {"date": day.isoformat(), "items": [{
            "rank": int(x["rank"]), "title": x["movieNm"], "open": x.get("openDt", ""), "audi": int(x.get("audiCnt") or 0),
            "acc": int(x.get("audiAcc") or 0), "change": int(x.get("rankInten") or 0), "new": x.get("rankOldAndNew") == "NEW"} for x in lst]}
    except Exception as e:  # noqa: BLE001
        log(f"warn: kobis: {type(e).__name__}")
        return None


# ── 누적 기록: 며칠째 뜨는지, AI 설명 재사용 ──
def norm(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower())


def update_history(hist: dict, google: dict[str, list[dict]], today: str) -> None:
    g = hist.setdefault("google", {})
    for geo, items in google.items():
        h = g.setdefault(geo, {})
        for x in items:
            k = norm(x["q"])
            e = h.get(k)
            if e is None:
                h[k] = e = {"first": today, "last": today, "days": [today]}
            elif today not in e["days"]:
                e["days"].append(today)
            e["last"] = today
            e["days"] = e["days"][-KEEP_DAYS:]
    cutoff = (date.fromisoformat(today) - timedelta(days=KEEP_DAYS)).isoformat()
    for geo in list(g):
        g[geo] = {k: e for k, e in g[geo].items() if e["last"] >= cutoff}


def streak(days: list[str], today: str) -> int:
    """오늘까지 연속으로 뜬 날 수 (하루 빠지면 끊김)"""
    s, d = set(days), date.fromisoformat(today)
    n = 0
    while d.isoformat() in s:
        n += 1
        d -= timedelta(days=1)
    return n


def decorate(google: dict[str, list[dict]], hist: dict, today: str) -> None:
    for geo, items in google.items():
        h = hist.get("google", {}).get(geo, {})
        for x in items:
            e = h.get(norm(x["q"]), {})
            x["streak"] = streak(e.get("days", []), today)
            x["seen"] = len(e.get("days", []))
            x["first"] = e.get("first", today)
            if e.get("why"):
                x["why"] = e["why"]
            if e.get("cat"):
                x["cat"] = e["cat"]


# ── AI: 처음 보는 검색어만 '왜 뜨나' ──
AI_SYSTEM = (
    "너는 한국어 트렌드 해설가다. 검색어마다 함께 준 관련 기사 제목만 근거로, 왜 지금 이 검색어가 많이 검색되는지 한국어 한 문장(60자 이내)으로 쓴다. "
    "기사 제목에 없는 사실·숫자·날짜를 지어내지 않는다. 제목만으로 이유를 알 수 없으면 why 를 빈 문자열로 둔다. "
    "영어 검색어는 무엇(누구)인지 한국어로 풀어 준다. cat 은 주어진 분류 중 하나."
)
AI_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "string"}, "why": {"type": "string"}, "cat": {"type": "string", "enum": CATS}},
    "required": ["id", "why", "cat"], "additionalProperties": False}}}, "required": ["items"], "additionalProperties": False}


def _nums(s: str) -> set[str]:
    return set(re.findall(r"\d+", s.replace(",", "")))


def ai_targets(google: dict[str, list[dict]], limit: int = 40) -> list[dict]:
    out = []
    for geo in GEOS:
        for x in google.get(geo, []):
            if "why" not in x and x.get("news"):
                out.append({"id": f"{geo}{len(out)}", "geo": geo, "x": x})
    return out[:limit]


def ai_prompt(targets: list[dict]) -> str:
    lines = [f"분류: {', '.join(CATS)}", ""]
    for t in targets:
        x = t["x"]
        lines.append(f"[{t['id']}] ({'한국' if t['geo'] == 'KR' else '뉴질랜드'}) 검색어: {x['q']}")
        lines += [f"  - {n['title']} ({n['source']})" for n in x["news"]]
    return "\n".join(lines)


def check_ai(r: dict, targets: list[dict]) -> dict[str, dict]:
    by = {t["id"]: t["x"] for t in targets}
    ok = {}
    for it in (r or {}).get("items", []):
        x = by.get(it.get("id"))
        if not x:
            continue
        why = (it.get("why") or "").strip()
        src = x["q"] + " " + " ".join(n["title"] for n in x["news"])
        if why and (len(why) > 90 or not _nums(why) <= _nums(src)):
            why = ""  # 길거나 근거에 없는 숫자 → 버림(기사 제목으로 대신 보여 줌)
        cat = it.get("cat") if it.get("cat") in CATS else "기타"
        ok[it["id"]] = {"why": why, "cat": cat}
    return ok


def apply_ai(google: dict, hist: dict, llm) -> int:
    targets = ai_targets(google)
    if not targets:
        return 0
    r = llm.json_call(task="summary", system=AI_SYSTEM, user=ai_prompt(targets), schema=AI_SCHEMA, max_tokens=6000)
    got = check_ai(r, targets)
    for t in targets:
        g = got.get(t["id"])
        if not g:
            continue
        x = t["x"]
        x["cat"] = g["cat"]
        if g["why"]:
            x["why"] = g["why"]
        e = hist.get("google", {}).get(t["geo"], {}).get(norm(x["q"]))
        if e is not None:
            e["cat"] = g["cat"]
            e["why"] = g["why"]  # 빈 문자열도 저장 → 같은 검색어로 다시 묻지 않음
    return 1


def add_ai(google: dict, hist: dict, no_ai: bool) -> None:
    if no_ai or not os.environ.get("GEMINI_API_KEY"):
        return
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
            return
        llm = make_llm(cfg)
        llm.max_requests = 1
        try:
            apply_ai(google, hist, llm)
        finally:
            if llm.requests:
                record(data_dir, day, llm.requests, cfg, kind="side")
    except Exception as e:  # noqa: BLE001
        log(f"warn: AI 해설 건너뜀: {type(e).__name__} {e}"[:300])


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def build(now: datetime | None = None, client: httpx.Client | None = None, no_ai: bool = False) -> dict:
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(TZ["NZ"]).date()
    prev = load_json(OUT, {})
    hist = load_json(HIST, {})
    own = client is None
    client = client or httpx.Client(timeout=40, follow_redirects=True, headers={"User-Agent": UA})
    try:
        google = fetch_google(client)
        netflix = fetch_netflix(client, today)
        yt_key, kb_key = os.environ.get("YOUTUBE_API_KEY", "").strip(), os.environ.get("KOBIS_API_KEY", "").strip()
        youtube = fetch_youtube(client, yt_key) if yt_key else {}
        box = fetch_boxoffice(client, kb_key, now) if kb_key else None
    finally:
        if own:
            client.close()
    hidden = pick_local(google)
    warnings = []
    # 일시 실패한 출처는 직전 값을 유지(화면이 비지 않게), 표시용 시각은 그대로 둔다
    for geo in GEOS:
        if not google.get(geo) and prev.get("google", {}).get(geo):
            google[geo] = prev["google"][geo]
            hidden[geo] = prev.get("hidden", {}).get(geo, 0)
            warnings.append(f"google {geo}: 이전 값 사용")
    if not netflix and prev.get("netflix"):
        netflix = prev["netflix"]
        warnings.append("netflix: 이전 값 사용")
    if not youtube and yt_key and prev.get("youtube"):
        youtube = prev["youtube"]
    if box is None and kb_key and prev.get("boxoffice"):
        box = prev["boxoffice"]
    update_history(hist, {g: v for g, v in google.items() if v and f"google {g}: 이전 값 사용" not in warnings}, today.isoformat())
    decorate(google, hist, today.isoformat())
    add_ai(google, hist, no_ai)
    data = {"updated": now.isoformat(timespec="minutes"), "google": google, "hidden": hidden, "netflix": netflix, "warnings": warnings}
    if youtube:
        data["youtube"] = youtube
    if box:
        data["boxoffice"] = box
    data["_hist"] = hist
    return data


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    data = build(no_ai="--no-ai" in argv)
    hist = data.pop("_hist")
    if not any(data["google"].values()) and not data["netflix"]:
        log("error: 트렌드 자료를 하나도 받지 못함")
        return 1
    for w in data["warnings"]:
        log("warn: " + w)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"ok: google {', '.join(f'{g} {len(v)}' for g, v in data['google'].items())} · netflix {', '.join(data['netflix'])}"
        f" · youtube {', '.join(data.get('youtube', {})) or '-'} · boxoffice {'yes' if data.get('boxoffice') else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
