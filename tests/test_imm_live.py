import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import imm_live as L

NOW = datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)      # NZ 12-26 15:00

HOME = """<html><body><main><h2>Latest announcements</h2><a href="/about-us/news-centre/">All announcements</a>
<ul><li><a class="card" href="/about-us/news-centre/issue-with-privacy-act-requests/"><span>18 Dec 2026</span><h3>Issue with Privacy Act requests</h3><p>Immigration New Zealand (INZ) has discovered that some individuals received incomplete information.</p></a></li>
<li><a class="card" href="https://www.immigration.govt.nz/about-us/news-centre/vac-service-fee-increases-in-january-2027/"><span>15 Dec 2026</span><h3>VAC service fee increases in January 2027</h3><p>From 1 January 2027 the service fee is changing.</p></a></li>{extra}</ul></main></body></html>"""
CREW = """<li><a href="/about-us/news-centre/change-to-crew-visa-applications-next-month/"><span>26 Dec 2026</span><h3>Change to crew visa applications next month</h3><p>From 18 January 2027 all crew visa applications must be made online.</p></a></li>"""
ARTICLE = """<main><p>Announcement</p><h1>Change to crew visa applications next month</h1><p>Published 26 December 2026</p><p>Topics</p><p>Visas</p>
<p>From 18 January 2027 all crew visa applications must be submitted online or on paper.</p><p>Was this page helpful?</p><p>Footer 99</p></main>"""
EIG = """<?xml version="1.0"?><rss version="2.0"><channel><title>EIG</title>
<item><title>New Zealand Changes Crew Visa Applications in January 2027</title><link>https://eiglaw.com/nz-crew/</link><pubDate>Fri, 25 Dec 2026 14:09:25 +0000</pubDate><description>INZ announced that from January 18, 2027 crew visa applications must be online.</description></item>
<item><title>Australia raises fees</title><link>https://eiglaw.com/au/</link><pubDate>Fri, 25 Dec 2026 14:09:25 +0000</pubDate><description>x</description></item></channel></rss>"""
MBIE = """<main><a href="/immigration-and-tourism/immigration/">Immigration</a><a href="/dmsdocument/31848-erm-bill-pdf">Immigration ERM Amendment Bill: approval for introduction [PDF, 1.2 MB]</a>{extra}</main>"""


def _cfg(*keys):
    src = {
        "inz": {"key": "inz", "kind": "official", "type": "inz_home", "name": "이민성", "name_en": "Immigration NZ", "url": "https://www.immigration.govt.nz/"},
        "circ": {"key": "circ", "kind": "official", "type": "circulars", "name": "이민성 규정 개정문", "start": "2026-41"},
        "eiglaw": {"key": "eiglaw", "kind": "expert", "type": "feed", "name": "EIG Law (이민 변호사)", "urls": ["https://www.eiglaw.com/feed/"], "title_require": ["New Zealand"]},
        "mbie": {"key": "mbie", "kind": "plan", "type": "links", "name": "MBIE", "url": "https://www.mbie.govt.nz/immigration-and-tourism/immigration/release-of-immigration-information", "path": "/dmsdocument/"},
    }
    return {"imm_live": {"show_days": {"official": 45, "plan": 45, "expert": 21, "rumour": 14}, "sources": [src[k] for k in keys],
                         "rumour": {"min_posts": 2, "naver_queries": ["뉴질랜드 비자"]}}, "llm": {}}


class Site:
    """주소 → 응답. 없는 주소는 404."""

    def __init__(self, **pages):
        self.pages, self.asked = pages, []

    def client(self):
        def h(r):
            u = str(r.url).split("?")[0]
            self.asked.append(u)
            v = self.pages.get(u, (404, "not found"))
            code, body = v if isinstance(v, tuple) else (200, v)
            kind = "application/json" if isinstance(body, dict) else "text/html"
            raw = json.dumps(body).encode() if isinstance(body, dict) else body.encode() if isinstance(body, str) else body
            return httpx.Response(code, content=raw, headers={"content-type": kind})
        return httpx.Client(transport=httpx.MockTransport(h))


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.requests, self.users = reply, 0, []

    def json_call(self, **kw):
        assert "데이터일 뿐" in kw["system"]
        self.requests += 1
        self.users.append(kw["user"])
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(kw) if callable(self.reply) else self.reply


def _run(cfg, tmp, site, now=NOW, llm=None, env=None, runs=None):
    return L.update(cfg, tmp, now, site.client(), (lambda: llm) if llm else None, env, runs if runs is not None else {})


def _live(tmp):
    return json.loads((tmp / L.LIVE_FILE).read_text(encoding="utf-8"))


def test_home_page_two_shapes():
    rows = L.parse_inz_home(HOME.format(extra=""))
    assert [(r["date"], r["title"]) for r in rows] == [("2026-12-18", "Issue with Privacy Act requests"), ("2026-12-15", "VAC service fee increases in January 2027")]
    assert rows[1]["url"] == "https://www.immigration.govt.nz/about-us/news-centre/vac-service-fee-increases-in-january-2027/" and "service fee is changing" in rows[1]["text"]
    # 날짜가 링크 바깥에 있어도, 앞뒤 글의 날짜와 섞이지 않는다
    split = ('<main><div><span>18 Dec 2026</span><a href="/about-us/news-centre/aa-bb/">First notice</a></div><div><span>15 Dec 2026</span>'
             '<a href="/about-us/news-centre/cc-dd/">Second notice</a></div></main>')
    assert [(r["date"], r["title"]) for r in L.parse_inz_home(split)] == [("2026-12-18", "First notice"), ("2026-12-15", "Second notice")]


def test_numbers_and_dates_must_be_in_the_source():
    src = "From 18 January 2027 visas last six months and cost $1,670. You may apply."
    assert L.nums_ok("2027년 1월 18일부터 6개월, 1670달러", src)
    assert not L.nums_ok("5월부터", src)          # 'may' 는 달 이름이 아님
    assert not L.nums_ok("9개월", src)
    assert L.date_in("2027-01-18", src) and not L.date_in("2027-01-19", src) and not L.date_in("2026-01-18", src)


def test_first_run_is_a_baseline_then_only_new_posts(tmp_path):
    cfg = _cfg("inz")
    home = "https://www.immigration.govt.nz/"
    assert _run(cfg, tmp_path, Site(**{home: HOME.format(extra="")}))
    d = _live(tmp_path)
    assert len(d["items"]) == 2 and all(i["base"] and not i["tm"] for i in d["items"])
    # 30분 뒤 그대로면 파일을 고치지 않는다
    before = (tmp_path / L.LIVE_FILE).read_text(encoding="utf-8")
    assert not _run(cfg, tmp_path, Site(**{home: HOME.format(extra="")}), NOW + timedelta(minutes=30))
    assert (tmp_path / L.LIVE_FILE).read_text(encoding="utf-8") == before
    # 새 공지: 처음 본 시각으로 맨 위에
    t = NOW + timedelta(minutes=60)
    assert _run(cfg, tmp_path, Site(**{home: HOME.format(extra=CREW)}), t)
    top = _live(tmp_path)["items"][0]
    assert top["title_en"].startswith("Change to crew visa") and top["tm"] and top["when"] == "2026-12-26T03:00:00Z" and "base" not in top
    # 하루가 지나면 새 글이 없어도 확인 시각만 한 번 남긴다
    assert _run(cfg, tmp_path, Site(**{home: HOME.format(extra=CREW)}), NOW + timedelta(days=1))
    assert _live(tmp_path)["changed"] == "2026-12-26T03:00:00Z" and _live(tmp_path)["checked"].startswith("2026-12-27")


def test_ai_line_grouping_and_made_up_numbers(tmp_path):
    cfg = _cfg("inz", "eiglaw")
    home, feed, art = "https://www.immigration.govt.nz/", "https://www.eiglaw.com/feed/", "https://www.immigration.govt.nz/about-us/news-centre/change-to-crew-visa-applications-next-month/"
    ids = {}

    def reply(kw):
        import re
        for i, t in re.findall(r"### id=(\w+) .*?\n제목: (.*)", kw["user"]):
            ids[t] = i
        crew = next(v for k, v in ids.items() if k.startswith("Change to crew"))
        out = [{"id": crew, "about": True, "title_ko": "선원 비자 신청, 온라인으로 바뀜", "title_en": "x", "line_ko": "2027년 1월 18일부터 선원 비자는 온라인이나 종이로만 신청해요.",
                "line_en": "From 18 January 2027 crew visas must be lodged online or on paper.", "from": "2027-01-18", "same": []}]
        for k, v in ids.items():
            if k.startswith("New Zealand Changes Crew"):
                out.append({"id": v, "about": True, "title_ko": "선원 비자 신청 방식 변경 설명", "title_en": "", "line_ko": "신청비가 999달러로 올라요.", "line_en": "", "from": "2027-02-01", "same": [crew, "없는id"]})
        return {"items": out}

    llm = FakeLLM(reply)
    site = Site(**{home: HOME.format(extra=CREW), feed: EIG, art: ARTICLE})
    assert _run(cfg, tmp_path, site, llm=llm)
    assert llm.requests == 1 and "Footer 99" not in llm.users[0] and "Australia" not in llm.users[0]
    d = {i.get("title_en"): i for i in _live(tmp_path)["items"]}
    crew = d["Change to crew visa applications next month"]
    assert crew["title_ko"] == "선원 비자 신청, 온라인으로 바뀜" and crew["from"] == "2027-01-18" and crew["line_ko"].startswith("2027년 1월 18일")
    law = d["New Zealand Changes Crew Visa Applications in January 2027"]
    assert law["of"] == crew["id"]                              # 전문가 글은 공식 글 아래로
    assert "line_ko" not in law and "from" not in law           # 원문에 없는 숫자·날짜는 버림
    assert (tmp_path / "ai-usage.json").exists()


def test_ai_failure_shows_title_and_retries(tmp_path):
    cfg = _cfg("inz")
    home = "https://www.immigration.govt.nz/"
    runs = {}
    assert _run(cfg, tmp_path, Site(**{home: HOME.format(extra="")}), llm=FakeLLM(RuntimeError("503")), runs=runs)
    assert all("title_ko" not in i and i["title_en"] for i in _live(tmp_path)["items"])
    assert not _run(cfg, tmp_path, Site(**{home: HOME.format(extra="")}), NOW + timedelta(minutes=30), llm=FakeLLM(RuntimeError("503")), runs=runs)

    def ok(kw):
        import re
        return {"items": [{"id": i, "about": True, "title_ko": "제목", "title_en": "", "line_ko": "", "line_en": "", "from": "", "same": []} for i in re.findall(r"### id=(\w+)", kw["user"])]}
    assert _run(cfg, tmp_path, Site(**{home: HOME.format(extra="")}), NOW + timedelta(minutes=60), llm=FakeLLM(ok), runs=runs)
    assert all(i["title_ko"] == "제목" and i["ai"] for i in _live(tmp_path)["items"])
    # 계속 실패해도 AI_TRIES 번까지만
    runs2 = {"tries": {i["id"]: L.AI_TRIES for i in _live(tmp_path)["items"]}}
    llm = FakeLLM(ok)
    _run(cfg, tmp_path / "b", Site(**{home: HOME.format(extra="")}), llm=llm, runs=runs2)
    assert llm.requests == 0


def test_circulars_use_the_date_printed_in_the_document(tmp_path, monkeypatch):
    docs = {"2026-41": "27 November 2026\nIMMIGRATION NEW ZEALAND INSTRUCTIONS: Amendment Circular No. 2026-41\nIntroduction\nDescription of changes\nThis suspension takes effect 30 May 2027.\nAppendix 1: x 1 January 2020",
            "2026-42": "3 December 2026\nAmendment Circular No. 2026-42\nDescription of changes\nBuild-to-Rent added.",
            "2026-43": "20 December 2026\nAmendment Circular No. 2026-43\nDescription of changes\nNew."}
    monkeypatch.setattr(L, "pdf_text", lambda raw, pages=4: docs[raw[5:].decode()])
    c = L.parse_circular(docs["2026-41"])
    assert c["date"] == "2026-11-27" and c["text"] == "This suspension takes effect 30 May 2027."
    cfg = _cfg("circ")
    url = L.CIRC_URL
    site = Site(**{url.format("Amendment-Circular", "2026-41"): b"%PDF-2026-41", url.format("amendment-circular", "2026-42"): b"%PDF-2026-42"})
    assert _run(cfg, tmp_path, site)
    d = _live(tmp_path)
    assert [(i["no"], i["date"], i["when"][:10]) for i in d["items"]] == [("2026-42", "2026-12-03", "2026-12-03"), ("2026-41", "2026-11-27", "2026-11-27")]
    st = json.loads((tmp_path / L.STATE_FILE).read_text(encoding="utf-8"))
    assert st["circ"] == ["2026-41", "2026-42"] and L.circular_candidates(st["circ"], "2026-40", 2026) == ["2026-43", "2026-44"]
    assert L.circular_candidates(["2026-41", "2026-43"], "2026-40", 2027) == ["2026-42", "2026-44", "2026-45", "2027-01", "2027-02"]
    site.pages[url.format("Amendment-Circular", "2026-43")] = b"%PDF-2026-43"
    assert _run(cfg, tmp_path, site, NOW + timedelta(minutes=30))
    assert _live(tmp_path)["items"][0]["no"] == "2026-43" and _live(tmp_path)["items"][0]["tm"]
    assert _live(tmp_path)["sources"][0]["ok"]
    # 전부 403 이면 '연결 안 됨'으로 셈
    with pytest.raises(ValueError):
        L.read_circulars(L.Ctx(Site(**{u: (403, "") for u in [url.format(n, x) for n in ("Amendment-Circular", "amendment-circular") for x in ("2026-44", "2026-45")]}).client(), dict(st, circ=["2026-43"]), NOW), {"start": "2026-40"})


def test_link_lists_remember_first_then_report_new(tmp_path):
    cfg = _cfg("mbie")
    page = cfg["imm_live"]["sources"][0]["url"]
    assert _run(cfg, tmp_path, Site(**{page: MBIE.format(extra="")}))
    assert _live(tmp_path)["items"] == [] and _live(tmp_path)["sources"][0]["ok"]
    more = '<a href="/dmsdocument/32001-visa-fees-paper-pdf">Immigration fees review: Cabinet paper [PDF, 900 KB]</a>'
    assert _run(cfg, tmp_path, Site(**{page: MBIE.format(extra=more)}), NOW + timedelta(minutes=30))
    i = _live(tmp_path)["items"]
    assert len(i) == 1 and i[0]["title_en"] == "Immigration fees review: Cabinet paper" and i[0]["kind"] == "plan" and i[0]["tm"]
    assert not _run(cfg, tmp_path, Site(**{page: MBIE.format(extra=more)}), NOW + timedelta(minutes=60))
    many = "".join(f'<a href="/dmsdocument/4{k}-paper-pdf">Cabinet paper number {k} about visas</a>' for k in range(100, 106))
    assert _run(cfg, tmp_path, Site(**{page: MBIE.format(extra=more + many)}), NOW + timedelta(minutes=90))
    assert _live(tmp_path)["items"][0]["more"] == 5 and _live(tmp_path)["items"][0]["url"] == page


def test_one_blocked_source_does_not_stop_the_rest(tmp_path):
    cfg = _cfg("inz", "eiglaw")
    home, feed = "https://www.immigration.govt.nz/", "https://www.eiglaw.com/feed/"
    ok, bad = Site(**{home: HOME.format(extra=""), feed: EIG}), Site(**{home: (403, "no"), feed: EIG})
    runs = {}
    assert _run(cfg, tmp_path, ok, runs=runs)
    st = lambda: {s["key"]: s["ok"] for s in _live(tmp_path)["sources"]}
    assert st() == {"inz": True, "eiglaw": True}
    for k in (1, 2):      # 한두 번 막힌 것은 알리지 않음
        assert not _run(cfg, tmp_path, bad, NOW + timedelta(minutes=30 * k), runs=runs)
    assert _run(cfg, tmp_path, bad, NOW + timedelta(minutes=90), runs=runs) and st() == {"inz": False, "eiglaw": True}
    assert len([i for i in _live(tmp_path)["items"] if i["src"] == "inz"]) == 2    # 이미 올린 글은 그대로
    assert _run(cfg, tmp_path, ok, NOW + timedelta(minutes=120), runs=runs) and st()["inz"]
    # 봇 확인 페이지는 정상으로 치지 않음
    with pytest.raises(ValueError):
        L.Ctx(Site(**{home: "<html>Just a moment... enable JavaScript and cookies</html>"}).client(), {}, NOW).get(home)


def test_every_min_and_word_match(tmp_path):
    cfg = _cfg("inz", "eiglaw")
    cfg["imm_live"]["sources"][1]["every_min"] = 55
    home, feed = "https://www.immigration.govt.nz/", "https://www.eiglaw.com/feed/"
    site, runs = Site(**{home: HOME.format(extra=CREW), feed: EIG}), {}
    _run(cfg, tmp_path, site, runs=runs)
    # AI 가 없어도 드문 낱말(crew)이 같으면 공식 글 아래로 묶는다
    d = {i["title_en"]: i for i in _live(tmp_path)["items"]}
    assert d["New Zealand Changes Crew Visa Applications in January 2027"]["of"] == d["Change to crew visa applications next month"]["id"]
    _run(cfg, tmp_path, site, NOW + timedelta(minutes=30), runs=runs)
    assert site.asked.count(feed) == 1
    _run(cfg, tmp_path, site, NOW + timedelta(minutes=60), runs=runs)
    assert site.asked.count(feed) == 2


def test_attach_keeps_one_level():
    mk = lambda i, kind, when, **k: {"id": i, "kind": kind, "when": when, **k}
    it = {x["id"]: x for x in (mk("p", "plan", "2026-12-01"), mk("e", "expert", "2026-12-02"), mk("o", "official", "2026-12-10"), mk("c", "official", "2026-12-10", no="2026-43"), mk("o2", "official", "2026-12-11"))}
    L.attach(it, "e", "p")
    assert it["e"]["of"] == "p"
    L.attach(it, "o", "p")          # 예고가 확정되면 예고와 딸린 글이 확정 아래로
    assert it["p"]["of"] == "o" and it["e"]["of"] == "o" and "of" not in it["o"]
    L.attach(it, "o", "c")
    assert it["c"]["of"] == "o"     # 개정문은 공지 아래로
    L.attach(it, "o", "o2")
    assert "of" not in it["o2"] and "of" not in it["o"]


RUMOUR_ENV = {"NAVER_HUB_ID": "id", "NAVER_HUB_KEY": "key"}


def _posts(*rows):
    return {"items": [{"title": t, "link": u, "description": d, "cafename": "x", "cafeurl": "y"} for u, t, d in rows]}


def test_rumours_need_two_posts_and_expire(tmp_path):
    cfg = _cfg("inz")
    home = "https://www.immigration.govt.nz/"
    a = ("https://cafe.naver.com/a/1", "뉴질랜드 <b>비자</b> 점수 바뀐다는데", "지인한테 들었어요 곧 바뀐대요")
    b = ("https://cafe.naver.com/b/2", "뉴질랜드 영주권 점수 변경 소문", "점수가 곧 바뀐다고 해요")
    ad = ("https://cafe.naver.com/c/3", "뉴질랜드 비자 변경 무료 상담", "상담 문의 주세요")

    def reply(kw):
        if "이미 모은 소문" not in kw["user"]:
            return {"items": []}
        import re
        new = kw["user"].split("[새 글]")[1]
        old = re.findall(r"^(r\w+) \| ", kw["user"].split("[공식 글]")[0], re.M)
        return {"groups": [{"type": "claim", "claim_ko": "영주권 점수가 곧 바뀐대요", "claim_en": "Residence points are said to change soon", "posts": re.findall(r"^(\w{10}) \| ", new, re.M), "rumour": old[0] if old else "", "official": ""}]}

    site = Site(**{home: HOME.format(extra=""), L.NAVER_URL: _posts(a, ad)})
    llm, runs = FakeLLM(reply), {}
    _run(cfg, tmp_path, site, llm=llm, env=RUMOUR_ENV, runs=runs)
    assert "cafe.naver.com/a/1" not in (tmp_path / L.LIVE_FILE).read_text(encoding="utf-8") + (tmp_path / L.STATE_FILE).read_text(encoding="utf-8")   # 화면에 안 올린 글 주소는 공개 파일에 남기지 않음
    assert not [i for i in _live(tmp_path)["items"] if i["kind"] == "rumour"]          # 한 곳뿐이면 올리지 않음
    assert "무료 상담" not in " ".join(llm.users)
    site.pages[L.NAVER_URL] = _posts(a, b, ad)
    _run(cfg, tmp_path, site, NOW + timedelta(hours=1), llm=llm, env=RUMOUR_ENV, runs=runs)
    r = [i for i in _live(tmp_path)["items"] if i["kind"] == "rumour"]
    assert len(r) == 1 and r[0]["n"] == 2 and r[0]["title_ko"] == "영주권 점수가 곧 바뀐대요" and r[0]["when"] == "2026-12-26T02:00:00Z"
    saved = (tmp_path / L.LIVE_FILE).read_text(encoding="utf-8") + (tmp_path / L.STATE_FILE).read_text(encoding="utf-8")
    assert "지인한테" not in saved and "바뀐다는데" not in saved and '"key": "naver"' in saved     # 남의 글 제목·본문은 저장하지 않음
    calls = llm.requests
    assert not _run(cfg, tmp_path, site, NOW + timedelta(hours=2), llm=llm, env=RUMOUR_ENV, runs=runs)   # 달라진 게 없으면 저장도 안 함
    assert llm.requests == calls or "[새 글]" not in llm.users[-1]                        # 이미 본 글은 다시 묻지 않음
    _run(cfg, tmp_path, Site(**{home: HOME.format(extra=""), L.NAVER_URL: _posts()}), NOW + timedelta(days=13), llm=llm, env=RUMOUR_ENV)                                # 캐시(runs)가 지워져도 화면의 소문은 이어진다
    assert [i["n"] for i in _live(tmp_path)["items"] if i["kind"] == "rumour"] == [2]
    _run(cfg, tmp_path, Site(**{home: HOME.format(extra=""), L.NAVER_URL: _posts()}), NOW + timedelta(days=15), llm=llm, env=RUMOUR_ENV)
    assert not [i for i in _live(tmp_path)["items"] if i["kind"] == "rumour"]           # 14일이 지나면 내림


def test_no_rumour_sources_without_keys(tmp_path):
    site = Site(**{"https://www.immigration.govt.nz/": HOME.format(extra="")})
    _run(_cfg("inz"), tmp_path, site)
    assert L.NAVER_URL not in site.asked and not [s for s in _live(tmp_path)["sources"] if s["kind"] == "rumour"]


def test_config_sources_are_well_formed(cfg):
    c = cfg["imm_live"]
    keys = [s["key"] for s in c["sources"]]
    assert len(keys) == len(set(keys)) and {"inz", "circ"} <= set(keys)
    for s in c["sources"]:
        assert s["kind"] in ("official", "plan", "expert") and s["type"] in L.READERS and s["name"]
        for k in ("match", "path"):
            L.re.compile(s.get(k) or "")
        for u in [s.get("url"), s.get("page"), *(s.get("urls") or [])]:
            assert not u or u.startswith("https://")


def test_korean_title_kept_and_double_copies_skipped(tmp_path):
    cfg = _cfg("inz")
    ko = {"key": "koreapost", "kind": "expert", "type": "feed", "name": "코리아포스트 칼럼", "urls": ["https://k.nz/rss"], "days": 21}
    firms = {"key": "firms", "kind": "expert", "type": "feed", "name": "해외 이민 법인", "urls": ["https://news.google.com/rss/x"], "days": 21, "names": {"kpmg.com": "KPMG"}}
    cfg["imm_live"]["sources"] += [ko, firms]
    rss = lambda rows: '<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>' + "".join(f"<item><title>{t}</title><link>{u}</link><pubDate>Fri, 25 Dec 2026 01:00:00 +0000</pubDate>{x}</item>" for t, u, x in rows) + "</channel></rss>"
    long = "New Zealand – Suspension of Investment and Business Routes to Permanent Residence From May 2027"
    site = Site(**{"https://www.immigration.govt.nz/": HOME.format(extra=""), "https://k.nz/rss": rss([("2027년 뉴질랜드 이민제도, 무엇이 달라지나?", "https://k.nz/1", "")]),
                   "https://k.nz/1": "<main><p>2027년부터 숙련 이민 점수가 바뀝니다.</p></main>",
                   "https://news.google.com/rss/x": rss([(long + " - kpmg.com", "https://news.google.com/a", '<source url="https://kpmg.com">kpmg.com</source>'),
                                                         ("GMS Flash Alert 2026-334: " + long + " (18 - assets.kpmg.com", "https://news.google.com/b", '<source url="https://assets.kpmg.com">assets.kpmg.com</source>')])})

    def ok(kw):
        import re
        return {"items": [{"id": i, "about": True, "title_ko": "AI 제목", "title_en": "AI title", "line_ko": "", "line_en": "", "from": "", "same": []} for i in re.findall(r"### id=(\w+)", kw["user"])]}
    llm = FakeLLM(ok)
    _run(cfg, tmp_path, site, llm=llm)
    d = {i["src"]: i for i in _live(tmp_path)["items"]}
    assert d["koreapost"]["title_ko"] == "2027년 뉴질랜드 이민제도, 무엇이 달라지나?" and d["koreapost"]["title_en"] == "AI title"
    assert "숙련 이민 점수가 바뀝니다" in llm.users[0]                 # 설명이 짧은 전문가 글은 글 페이지를 읽어 넘긴다
    f = [i for i in _live(tmp_path)["items"] if i["src"] == "firms"]
    assert len(f) == 1 and f[0]["name"] == "KPMG" and f[0]["title_en"] == long
    assert llm.users[0].index("(확정") < llm.users[0].index("(전문가 해석")   # 공식 글 먼저


def test_fresh_start_ignores_old_intervals(tmp_path):
    cfg = _cfg("inz", "eiglaw")
    cfg["imm_live"]["sources"][1]["every_min"] = 55
    site = Site(**{"https://www.immigration.govt.nz/": HOME.format(extra=""), "https://www.eiglaw.com/feed/": EIG})
    _run(cfg, tmp_path, site, runs={"last": {"eiglaw": NOW.isoformat()}, "tries": {"gone": 6}})
    assert {s["key"]: s["ok"] for s in _live(tmp_path)["sources"]} == {"inz": True, "eiglaw": True}


def test_effect_dates_come_from_the_circular_not_the_ai(tmp_path):
    text = ("Immigration instructions have been amended to suspend the investment and business establishment\nPermanent Resident Visa pathways. This suspension takes effect 30 May 2027.\n"
            "Variation of Travel Conditions have also been updated (see 1 March 2020 changes).\nChanges to immigration instructions take effect 30 November 2026 and 30 May 2027.")
    assert L.effect_dates(text) == ["2026-11-30", "2027-05-30"]
    assert L.effect_dates("Published 18 December 2026. Applications open from 11 January 2027.") == []
    it = {"id": "c1", "kind": "official", "name": "개정문", "no": "2026-41", "title_en": "Amendment Circular No. 2026-41", "when": "2026-11-27T00:00:00Z", "from": "2026-11-30", "dates": ["2026-11-30", "2027-05-30"]}
    L.ai_fill({"c1": it}, [it], {"c1": text}, FakeLLM(lambda kw: {"items": [{"id": "c1", "about": True, "title_ko": "투자·사업 경로 중단", "title_en": "Two PRV options end", "line_ko": "", "line_en": "", "from": "2027-05-30", "same": []}]}))
    assert it["dates"] == ["2026-11-30", "2027-05-30"] and it["title_ko"] == "투자·사업 경로 중단"


def test_same_change_is_tied_by_effective_date():
    """AI 가 놓친 전문가 글: 시행일이 같고 제목 낱말이 둘 이상 겹치면 공식 글 아래로. 날짜만 같거나 낱말만 비슷하면 묶지 않는다."""
    base = {"when": "2026-12-01T00:00:00Z", "seen": "2026-12-01T00:00:00Z", "ai": 1}
    items = {"c1": {**base, "id": "c1", "kind": "official", "no": "2026-41", "title_en": "Amendment Circular No. 2026-41", "title_ko": "영구영주권(PRV) 투자·사업 경로 중단", "from": "2026-11-30", "dates": ["2026-11-30", "2027-05-30"]},
             "a": {**base, "id": "a", "kind": "expert", "title_ko": "영구영주권의 투자 및 사업 요건 폐지", "from": "2027-05-30"},
             "b": {**base, "id": "b", "kind": "expert", "title_ko": "숙련 이민 심사 순서 변경", "from": "2026-11-30"},
             "c": {**base, "id": "c", "kind": "expert", "title_ko": "영구영주권 투자 경로와 사업 경로"}}
    assert [L.same_by_date(items, items[k]) for k in "abc"] == ["c1", None, None]


def test_ai_sees_what_a_numbered_circular_is_about():
    base = {"when": "2026-12-01T00:00:00Z", "seen": "2026-12-01T00:00:00Z"}
    old = {**base, "id": "c1", "kind": "official", "no": "2026-41", "ai": 1, "title_en": "Amendment Circular No. 2026-41", "title_ko": "영구영주권(PRV) 투자·사업 경로 중단", "from": "2026-11-30", "dates": ["2026-11-30", "2027-05-30"]}
    it = {**base, "id": "x", "kind": "expert", "name": "자문사", "title_en": "Two commitment options to end", "date": "2026-12-01"}
    seen = []
    L.ai_fill({"c1": old, "x": it}, [it], {"x": "from 30 May 2027"}, FakeLLM(lambda kw: seen.append(kw["user"]) or {"items": []}))
    assert "c1 | 확정 | 2026-12-01 | Amendment Circular No. 2026-41 / 영구영주권(PRV) 투자·사업 경로 중단 |  | 시행 2026-11-30, 2027-05-30" in seen[0]


def _brief(tmp, day, *rows):
    items = [{"id": i, "title_ko": ko, "original_title": en, "summary_ko": [line], "published_at": at, "sources": [{"name": name, "url": url}]} for i, ko, en, line, at, name, url in rows]
    (tmp / f"{day}.json").write_text(json.dumps({"sections": {"nz_immigration": {"items": items}}}), encoding="utf-8")


def test_archive_keeps_what_the_recent_list_drops(tmp_path):
    cfg, site, runs = _cfg("inz"), Site(**{"https://www.immigration.govt.nz/": HOME.format(extra="")}), {}
    _brief(tmp_path, "2026-12-26",
           ("n1", "이민자 간호사 이야기", "Migrant nurse welcomed - RNZ", "한 줄", "2026-12-25T20:00:00+00:00", "https://awaaz.co.nz/", "https://a.nz/1"),
           ("n2", "개인정보 요청 누락", "Issue with Privacy Act requests - Immigration New Zealand", "같은 글", "2026-12-18T01:00:00+00:00", "Immigration New Zealand", "https://news.google.com/x"))
    _run(cfg, tmp_path, site, runs=runs)
    a = _live(tmp_path)["archive"]
    assert a == {"total": 3, "since": "2026-12-15", "years": {"2026": 3}}       # 공식 글과 같은 기사(n2)는 한 번만
    rows = L.arch_load(tmp_path)
    assert rows["n1"]["k"] == "news" and rows["n1"]["n"] == "awaaz.co.nz" and rows["n1"]["d"] == "2026-12-26"
    assert _run(cfg, tmp_path, site, now=NOW + timedelta(minutes=30), runs=runs) is False      # 새 글이 없으면 파일도 그대로
    # 두 달 뒤: 최근 목록에서는 내려가고 날짜별 브리핑도 지워졌지만 모음에는 남고, 새해 글은 새 파일로
    (tmp_path / "2026-12-26.json").unlink()
    _brief(tmp_path, "2027-02-28", ("n3", "새해 소식", "New year news", "한 줄", "2027-02-27T01:00:00+00:00", "RNZ", "https://a.nz/3"))
    _run(cfg, tmp_path, site, now=NOW + timedelta(days=64), runs=runs)
    d = _live(tmp_path)
    assert d["items"] == [] and d["archive"] == {"total": 4, "since": "2026-12-15", "years": {"2027": 1, "2026": 3}}
    assert list(L.arch_load(tmp_path)) == ["n1", *[k for k in L.arch_load(tmp_path) if k not in ("n1", "n3")], "n3"]


def test_archive_leaves_rumours_and_hidden_posts_out():
    base = {"name": "x", "url": "u", "seen": "2026-12-26T02:00:00Z", "title_ko": "가"}
    arch = {"h": {"id": "h", "k": "expert", "u": "q", "t": "숨김", "d": "2026-12-26", "s": "2026-12-26"}}
    L.arch_add(arch, [{**base, "id": "r", "kind": "rumour"}, {**base, "id": "h", "kind": "expert", "hide": True}, {**base, "id": "p", "kind": "plan"}], [])
    assert list(arch) == ["p"]
