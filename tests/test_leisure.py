import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import leisure  # noqa: E402


def test_amount_in_text_matches_exact_number_only():
    t = "Full membership $1,325.00 per year. Joining fee $500. Social $40"
    assert leisure.amount_in_text(1325, t) and leisure.amount_in_text(500, t) and leisure.amount_in_text(40, t)
    assert not leisure.amount_in_text(132, t)       # 1,325 의 일부는 아님
    assert not leisure.amount_in_text(1300, t)      # 글에 없는 숫자(추정)
    assert leisure.amount_in_text(1195, "Off-peak $1195")


def test_clean_fees_drops_unverifiable_and_normalises():
    text = "Adult $1,885 Joining fee $500 junior $100"
    fees = [
        {"label": "Full", "kind": "adult", "amount": 1885, "period": "year", "quote": "Adult $1,885"},
        {"label": "Couple", "kind": "couple", "amount": 3000, "period": "year", "quote": "made up"},   # 글에 없음 → 버림
        {"label": "Joining", "kind": "joining", "amount": 500, "period": "once", "quote": "Joining fee $500"},
        {"label": "Weird", "kind": "unknown-kind", "amount": 100, "period": "fortnight", "quote": "junior $100"},
        {"label": "Full", "kind": "adult", "amount": 1885, "period": "year", "quote": "dup"},          # 중복
    ]
    out = leisure.clean_fees(fees, text)
    assert [(f["kind"], f["amount"]) for f in out] == [("adult", 1885.0), ("joining", 500.0), ("other", 100.0)]
    assert out[2]["period"] == "year"


def test_merge_manual_overrides_and_hides():
    fac = {"id": "g-a", "fees": [{"label": "Full", "kind": "adult", "amount": 100, "period": "year"}], "status": "open"}
    manual = {"g-a": {"rating": {"v": 4.4, "n": 120, "asof": "2026-11"}, "fees": [{"label": "Full", "kind": "adult", "amount": 1200, "period": "year"}],
                      "checked": "2026-11-01"}}
    out = leisure.merge_manual(dict(fac), manual)
    assert out["rating"]["v"] == 4.4 and [f["amount"] for f in out["fees"]] == [1200] and out["fees"][0]["source"] == "manual"
    assert out["checked"] == "2026-11-01"
    assert leisure.merge_manual({"id": "x"}, {"x": {"hide": True}})["hide"] is True


def test_discover_links_same_site_and_fee_words():
    html = ('<a href="/membership">Membership</a><a href="/about">About</a><a href="https://other.com/fees">Fees</a>'
            '<a href="/green-fees">Green fees</a><a href="/img/logo.png">Join</a>')
    assert leisure.discover_links(html, "https://club.nz/") == ["https://club.nz/membership", "https://club.nz/green-fees"]
    other = "".join(f'<a href="/{p}">x</a>' for p in ("plan", "explore/hotel-curated-by-fable", "corporate-days", "our-coffee", "rates-2026", "fee-schedule"))
    assert leisure.discover_links(other, "https://club.nz/") == ["https://club.nz/rates-2026", "https://club.nz/fee-schedule"]


def test_golf_reads_membership_pages_before_booking_pages():
    menu = ["tee-booking", "tee-booking?ComeFromCat=1397", "program-book?ComeFromCat=1397", "green-fees?ComeFromCat=1398", "tee-booking?ComeFromCat=1398",
            "categories-and-options?ComeFromCat=1399", "online-membership-form?ComeFromCat=1399", "online-membership-form"]
    html = "".join(f'<a href="/{m}">x</a>' for m in menu)
    got = leisure.discover_links(html, "https://club.nz/", member_first=True)
    assert got == ["https://club.nz/categories-and-options?ComeFromCat=1399", "https://club.nz/green-fees?ComeFromCat=1398", "https://club.nz/online-membership-form?ComeFromCat=1399"]
    assert leisure.discover_links(html, "https://club.nz/")[0] == "https://club.nz/tee-booking"      # 다른 시설은 예전 순서 그대로

    leisure.time.sleep = lambda s: None
    pages = {"/": html, "/categories-and-options": "<p>Full Playing $1,325</p>", "/green-fees": "<p>Visitor $60</p>"}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=pages.get(r.url.path, "booking"), headers={"content-type": "text/html"}))) as client:
        text, used = leisure.collect_text(client, {"kind": "golf", "home": "https://club.nz/"})
    assert "Full Playing $1,325" in text and used[1].startswith("https://club.nz/categories-and-options")


def test_focus_keeps_fee_lines_when_long():
    lines = [f"filler line {i}" for i in range(400)] + ["Full membership $1,885"] + [f"more filler {i}" for i in range(400)]
    out = leisure.focus("\n".join(lines), 500)
    assert "$1,885" in out and len(out) <= 500


def test_in_auckland_bbox():
    assert leisure.in_auckland(-36.85, 174.76)
    assert not leisure.in_auckland(-41.28, 174.77)   # 웰링턴


class FakeLLM:
    def __init__(self):
        self.calls = []
        self.requests = 0

    def json_call(self, *, task, system, user, schema, max_tokens=16000):
        self.calls.append(user)
        self.requests += 1
        return {"items": [
            {"id": "g-a", "status": "open", "status_quote": "New members welcome", "season": "2026", "note": "", "fees": [
                {"label": "Full", "kind": "adult", "amount": 1885, "period": "year", "quote": "Full $1,885"},
                {"label": "Invented", "kind": "family", "amount": 9999, "period": "year", "quote": "x"}]},
        ]}


def test_build_end_to_end_with_fake_network(tmp_path):
    def handler(req: httpx.Request) -> httpx.Response:
        if "nominatim" in str(req.url):
            return httpx.Response(200, json=[{"lat": "-36.78", "lon": "174.77"}])
        return httpx.Response(200, text="<html><body><p>Full $1,885 per year</p><p>New members welcome</p></body></html>", headers={"content-type": "text/html"})

    leisure.time.sleep = lambda s: None
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A Golf Club", "home": "https://a.nz", "pages": ["https://a.nz/membership"]},
                          {"id": "g-b", "kind": "golf", "name": "B Golf Club", "home": None}]}
    llm = FakeLLM()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = leisure.build(src, {}, {}, client, lambda n: llm, "2026-11-05")
    a = next(f for f in out["facilities"] if f["id"] == "g-a")
    assert a["ll"] == [-36.78, 174.77] and [f["amount"] for f in a["fees"]] == [1885.0]   # 창작 금액은 걸러짐
    assert a["status"] == "open" and a["checked"] == "2026-11-05" and a["src"] == ["https://a.nz/membership"]
    b = next(f for f in out["facilities"] if f["id"] == "g-b")
    assert b["fees"] == [] and b["checked"] == "" and b["status"] == "unknown"             # 공식 사이트가 없으면 미확인
    assert len(llm.calls) == 1
    json.dumps(out)


def test_build_keeps_previous_values_when_ai_fails():
    class BadLLM:
        requests = 0

        def json_call(self, **kw):
            raise RuntimeError("boom")

    leisure.time.sleep = lambda s: None
    old = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "fees": [{"label": "Full", "kind": "adult", "amount": 1000, "period": "year", "quote": ""}],
                           "status": "open", "season": "2025", "checked": "2025-11-01", "ll": [-36.8, 174.7], "src": []}]}
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "home": "https://a.nz"}]}
    def handler(req):
        if "nominatim" in str(req.url):
            return httpx.Response(200, json=[])
        return httpx.Response(200, text="<p>$1,000</p>", headers={"content-type": "text/html"})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = leisure.build(src, {}, old, client, lambda n: BadLLM(), "2026-11-05")
    a = out["facilities"][0]
    assert a["fees"][0]["amount"] == 1000 and a["checked"] == "2025-11-01"   # 실패하면 이전 값과 이전 확인일 유지


def test_collect_text_falls_back_to_home_links_when_listed_page_is_gone():
    leisure.time.sleep = lambda s: None

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.endswith("/old-membership"):
            return httpx.Response(404)
        if url.endswith("/fees-2027"):
            return httpx.Response(200, text="<p>Adult $900 per year</p>", headers={"content-type": "text/html"})
        if url.endswith("/members-area"):
            return httpx.Response(401)
        return httpx.Response(200, text='<a href="/members-area">Members area</a><a href="/fees-2027">Membership fees</a><p>Welcome</p>',
                              headers={"content-type": "text/html"})

    fac = {"id": "x", "name": "X", "home": "https://x.nz", "pages": ["https://x.nz/old-membership"]}
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        text, used = leisure.collect_text(client, fac)
    assert "$900" in text and "https://x.nz/fees-2027" in used and not any("members-area" in u for u in used)


def test_locate_tries_address_then_bounded_name():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        q = dict(req.url.params)
        calls.append((q["q"], q.get("bounded")))
        if q.get("bounded") == "1":
            return httpx.Response(200, json=[{"lat": "-36.80", "lon": "174.75"}])
        return httpx.Response(200, json=[])

    leisure.time.sleep = lambda s: None
    s = {"name": "Foo Golf Club (공공)", "geo": "Foo Golf Club, Auckland", "geo2": "1 Foo Rd, Auckland"}
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert leisure.locate(client, s) == [-36.8, 174.75]
    assert [c[0] for c in calls] == ["Foo Golf Club, Auckland", "1 Foo Rd, Auckland", "Foo Golf Club"]


def test_normalize_primary_keeps_one_adult_and_demotes_the_rest():
    fees = [
        {"label": "6 Day Membership", "kind": "adult", "amount": 1634, "period": "year"},
        {"label": "Full Playing (7 day)", "kind": "adult", "amount": 1996, "period": "year"},
        {"label": "Weekday", "kind": "adult", "amount": 1419, "period": "year"},
        {"label": "Family joining", "kind": "joining", "amount": 3500, "period": "once"},
        {"label": "Joining fee", "kind": "joining", "amount": 2000, "period": "once"},
        {"label": "Visitor", "kind": "greenfee18", "amount": 70, "period": "round"},
    ]
    out = leisure.normalize_primary(fees, "golf")
    kinds = {f["label"]: f["kind"] for f in out}
    assert kinds["Full Playing (7 day)"] == "adult" and kinds["6 Day Membership"] == "other" and kinds["Weekday"] == "other"
    assert kinds["Joining fee"] == "joining" and kinds["Family joining"] == "joining_family"
    again = {f["label"]: f["kind"] for f in leisure.normalize_primary(out, "golf")}
    assert again == kinds   # 여러 번 적용해도 같다
    cheap = leisure.normalize_primary([{"label": "Joining fee (social)", "kind": "joining", "amount": 125, "period": "once"},
                                       {"label": "Joining fee (full)", "kind": "joining", "amount": 500, "period": "once"}], "golf")
    assert [f["kind"] for f in cheap] == ["other", "joining"]   # 정규 회원 입회비(가장 비싼 개인용)가 대표
    assert kinds["Visitor"] == "greenfee18"
    # 골프가 아니면 greenfee 종류를 쓰지 않는다
    boat = leisure.normalize_primary([{"label": "Public trip", "kind": "greenfee18", "amount": 65, "period": "day"}], "fishing")
    assert boat[0]["kind"] == "other"


def _page_handler(text):
    def handler(req):
        if "nominatim" in str(req.url):
            return httpx.Response(200, json=[{"lat": "-36.8", "lon": "174.7"}])
        return httpx.Response(200, text=f"<html><body><p>{text}</p></body></html>", headers={"content-type": "text/html"})
    return handler


def test_unchanged_page_skips_ai_entirely():
    """페이지 글이 이전과 같으면 AI 를 준비하지도 않는다(get_llm 이 호출되지 않음)."""
    leisure.time.sleep = lambda s: None
    page = "Full membership $1,885 per year"
    h = leisure.text_hash(f"[https://a.nz/m]\n{leisure.focus(page, leisure.PAGE_CHARS)}")
    old = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "fees": [{"label": "Full", "kind": "adult", "amount": 1885.0, "period": "year", "quote": ""}],
                           "status": "open", "season": "2026", "checked": "2025-11-01", "ll": [-36.8, 174.7], "src": [], "text_hash": ""}]}
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "home": "https://a.nz", "pages": ["https://a.nz/m"]}]}
    asked = []
    with httpx.Client(transport=httpx.MockTransport(_page_handler(page))) as client:
        # 1) 지문이 아직 없으면 --seed-hashes 로 기록만(AI 없음)
        seeded = leisure.build(src, {}, old, client, lambda n: asked.append(n), "2026-11-05", seed_hashes=True)
        assert asked == [] and seeded["facilities"][0]["text_hash"] and seeded["facilities"][0]["checked"] == "2025-11-01"
        # 2) 지문이 있고 페이지가 같으면 AI 없이 확인일만 갱신
        again = leisure.build(src, {}, seeded, client, lambda n: asked.append(n), "2026-12-05")
    assert asked == [] and again["facilities"][0]["checked"] == "2026-12-05" and again["facilities"][0]["fees"][0]["amount"] == 1885.0
    assert h  # 지문 계산이 결정적


def test_changed_page_reads_with_ai_and_records_price_change():
    leisure.time.sleep = lambda s: None

    class NewPriceLLM:
        requests = 0

        def json_call(self, **kw):
            return {"items": [{"id": "g-a", "status": "waitlist", "status_quote": "We now have a waiting list", "season": "2027", "note": "", "fees": [
                {"label": "Full", "kind": "adult", "amount": 1990, "period": "year", "quote": "Full $1,990"}]}]}

    old = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "fees": [{"label": "Full", "kind": "adult", "amount": 1885.0, "period": "year", "quote": ""}],
                           "status": "open", "status_quote": "Join today", "season": "2026", "checked": "2025-11-01", "ll": [-36.8, 174.7], "src": [], "text_hash": "old"}]}
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "home": "https://a.nz", "pages": ["https://a.nz/m"]}]}
    asked = []
    with httpx.Client(transport=httpx.MockTransport(_page_handler("Full $1,990 per year. We now have a waiting list"))) as client:
        out = leisure.build(src, {}, old, client, lambda n: (asked.append(n), NewPriceLLM())[1], "2026-11-05")
    assert asked == [1]
    assert out["facilities"][0]["fees"][0]["amount"] == 1990.0 and out["facilities"][0]["text_hash"] != "old"
    fields = {(c["field"], c["old"], c["new"]) for c in out["new_changes"]}
    assert ("adult", 1885.0, 1990.0) in fields and ("status", "open", "waitlist") in fields
    assert out["changes"] and "성인 연회비" in leisure.describe_change(next(c for c in out["new_changes"] if c["field"] == "adult"))


def test_first_reading_is_not_reported_as_a_change():
    fac = {"id": "x", "name": "X", "fees": [{"label": "F", "kind": "adult", "amount": 100.0, "period": "year"}], "status": "open"}
    assert leisure.detect_changes({"checked": "", "fees": []}, fac, "2026-11-05") == []


def test_osm_match_needs_similar_name_nearby_and_details_are_cleaned():
    import leisure
    import leisure_osm as lo
    fac = {"id": "w-glenfield", "name": "Glenfield Pool and Leisure Centre", "ll": [-36.78, 174.72]}
    named = [{"lat": -36.7801, "lon": 174.7201, "tags": {"name": "Glenfield Leisure Centre", "opening_hours": "Mo-Fr 05:30-21:00; Sa,Su 07:00-19:00", "phone": "+64 9 1"}},
             {"lat": -36.7802, "lon": 174.7202, "tags": {"name": "Glenfield Library", "opening_hours": "Mo-Fr 09:00-17:00"}},
             {"lat": -36.90, "lon": 174.72, "tags": {"name": "Glenfield Pool and Leisure Centre", "opening_hours": "24/7"}}]
    out = lo.build([fac, {"id": "x", "name": "No Coords", "ll": None}], named, [{"lat": -36.7805, "lon": 174.7203}, {"lat": -36.70, "lon": 174.72}])
    assert out == {"w-glenfield": {"hours": "Mo-Fr 05:30-21:00; Sa,Su 07:00-19:00", "phone": "+64 9 1", "parking_near": 1}}   # 도서관·멀리 있는 같은 이름은 제외
    assert lo.similar("Albany Stadium Pool", "Albany Tennis Park") < 0.6
    text = "Open Mon-Fri 6am-9pm. Free parking on site. Grip socks required."
    d = leisure.clean_details({"booking": "walkin", "parking": "무료 주차 있음", "bring": "", "busy": "", "hours": "Mon-Fri 6am-9pm"}, text)
    assert d == {"booking": "walkin", "parking": "무료 주차 있음", "hours": "Mon-Fri 6am-9pm"}
    assert "hours" not in leisure.clean_details({"hours": "Mon-Fri 5am-11pm", "booking": "unknown"}, text)      # 원문에 없는 시간·잘못된 값은 버린다


# ── 다시 읽을 때 확인한 요금이 사라지거나 거짓 변경이 적히지 않는지 ──

def _reread(page: str, answer: dict, prev: dict, **kw):
    """같은 시설을 한 번 더 읽는 상황. prev["text_hash"] 가 "same" 이면 페이지가 그대로인 것으로 맞춘다."""
    leisure.time.sleep = lambda s: None

    class LLM:
        requests = 0

        def json_call(self, **_):
            return {"items": [{"id": "g-a", "status": "unknown", "season": "", "note": "", "fees": [], **answer}]}

    fac = {"id": "g-a", "kind": "golf", "name": "A", "ll": [-36.8, 174.7], "src": [], "status": "open", "season": "", "checked": "2026-11-13", **prev}
    if fac["text_hash"] == "same":
        fac["text_hash"] = leisure.text_hash(f"[https://a.nz/m]\n{leisure.focus(page, leisure.PAGE_CHARS)}")
    src = {"facilities": [{"id": "g-a", "kind": fac["kind"], "name": "A", "home": "https://a.nz", "pages": ["https://a.nz/m"]}]}
    with httpx.Client(transport=httpx.MockTransport(_page_handler(page))) as client:
        out = leisure.build(src, {}, {"facilities": [fac]}, client, lambda n: LLM(), "2026-12-21", **kw)
    return out["facilities"][0], out["new_changes"]


def _fee(kind, amount, label, quote="", period="year"):
    return {"label": label, "kind": kind, "amount": amount, "period": period, "quote": quote}


def test_rereading_the_same_page_keeps_fees_and_status():
    page = "Full Playing $1,996 plus $1,000 one off entry fee. Green fee $60. Memberships are full."
    prev = {"status": "closed", "status_quote": "Memberships are full.", "text_hash": "same", "fees": [_fee("adult", 1996.0, "Full Playing", "Full Playing $1,996"),
                                                                _fee("joining", 1000.0, "Entry fee", "$1,000 one off entry fee", "once")]}
    # 운영 시간을 채우려고 다시 읽었는데 AI 가 입회비를 빠뜨리고 상태를 다르게 읽은 경우
    ans = {"status": "waitlist", "fees": [_fee("adult", 1996, "Full Playing", "Full Playing $1,996"), _fee("greenfee18", 60, "Green fee", "Green fee $60", "round")]}
    fac, changes = _reread(page, ans, prev, force=True)
    assert {f["kind"]: f["amount"] for f in fac["fees"]} == {"adult": 1996.0, "joining": 1000.0, "greenfee18": 60.0}   # 있던 값은 그대로, 새 종류만 더함
    assert fac["status"] == "closed" and changes == [] and "last" not in fac


def test_status_needs_a_sentence_from_the_official_page():
    page = "Online sign-up is currently closed, please visit the pro shop to join. We operate a waiting list for full members."
    ok = lambda st, q: leisure.clean_status({"status": st, "status_quote": q}, page)
    assert ok("waitlist", "We operate a waiting list for full members") == ("waitlist", "We operate a waiting list for full members")
    assert ok("open", "please visit the pro shop to join")[0] == "open"
    assert ok("closed", "Membership is full") == ("unknown", "")                        # 페이지에 없는 문장
    assert ok("closed", "please visit the pro shop to join") == ("unknown", "")         # 마감이라는 뜻이 없는 문장
    assert ok("closed", "") == ("unknown", "") and leisure.clean_status({"status": "closed"}, page) == ("unknown", "")
    junior = "Junior memberships are currently closed. Please email us to go on the waitlist."
    assert leisure.clean_status({"status": "waitlist", "status_quote": junior}, junior) == ("unknown", "")      # 주니어만 해당하는 문장
    page2 = "Weekday Category   $1419\nThis category is now full. 9 Hole Category $891 This category is now full."
    assert leisure.around(page2, "This category is now full.").count("Weekday Category $1419 This category is now full.") >= 1
    assert " ⋯ " in leisure.around(page2, "this category is now full.") and leisure.around(page2, "") == "(글에서 찾지 못함)"
    # '이 회원 종류는 마감' 같은 문장은 바로 앞에 나온 종류가 정회원일 때만
    fees = [{"label": "Full Playing Category", "kind": "adult", "period": "year"}, {"label": "Off Peak Full Playing Category", "kind": "other", "period": "year"},
            {"label": "Full Playing Entry fee", "kind": "joining", "period": "once"}, {"label": "Weekday Category", "kind": "other", "period": "year"}]
    row = {"status": "closed", "status_quote": "This category is now full.", "fees": fees}
    full = "Full Playing Category | $1996 Plus one off entry fee. This category is now full. Weekday Category | $1419"
    assert leisure.clean_status(row, full) == ("closed", "This category is now full.")
    assert leisure.clean_status(row, "Full Playing Category $1996. Weekday Category $1419 This category is now full.") == ("unknown", "")
    assert leisure.clean_status(row, "Full Playing Category $1996. Off Peak Full Playing Category $995 This category is now full.") == ("unknown", "")
    assert leisure.clean_status({**row, "fees": []}, full) == ("unknown", "")
    assert leisure.clean_status({"status": "closed", "status_quote": "Junior category is now full."}, "Junior category is now full.") == ("unknown", "")
    ask = "Explore the categories and register your expression of interest"
    assert leisure.clean_status({"status": "open", "status_quote": ask}, ask) == ("unknown", "")
    nowait = "New members welcome, no waiting list"
    assert leisure.clean_status({"status": "open", "status_quote": nowait}, nowait)[0] == "open"
    both = "Full and junior memberships are currently closed."
    assert leisure.clean_status({"status": "closed", "status_quote": both}, both)[0] == "closed"


def test_status_does_not_flip_while_its_sentence_is_still_on_the_page():
    fees = [_fee("adult", 1420.0, "Full Playing", "Full Playing $1,420")]
    prev = {"status": "waitlist", "status_quote": "Join our waiting list", "text_hash": "old", "fees": fees, "note": "2026년 4월 가입 재개 예정"}
    ans = {"fees": fees, "status": "open", "status_quote": "New members welcome"}
    fac, changes = _reread("Full Playing $1,420. Join our waiting list. New members welcome", ans, prev)
    assert (fac["status"], fac["status_quote"], changes) == ("waitlist", "Join our waiting list", [])
    assert fac["note"] == ""                                                             # 바뀐 글에 없는 예전 메모는 남기지 않는다
    fac, changes = _reread("Full Playing $1,420. New members welcome", {**ans, "note": "바로 가입 가능"}, prev)
    assert fac["status"] == "open" and fac["note"] == "바로 가입 가능" and [c["field"] for c in changes] == ["status"]
    # 가입 가능이던 곳에 마감 문장이 새로 생기면 마감을 따른다
    fac, changes = _reread("Full Playing $1,420. New members welcome. Full membership is now closed", {"fees": fees, "status": "closed", "status_quote": "Full membership is now closed"},
                           {**prev, "status": "open", "status_quote": "New members welcome"})
    assert fac["status"] == "closed" and [(c["old"], c["new"]) for c in changes] == [("open", "closed")]
    # 이미 저장된 근거라도 지금 규칙에 맞지 않으면(주니어만 해당) 지키지 않는다
    page = "Full Playing $1,420. Junior memberships are closed, email us to go on the waitlist"
    fac, changes = _reread(page, {"fees": fees}, {**prev, "status_quote": "Junior memberships are closed, email us to go on the waitlist"}, force=True)
    assert (fac["status"], fac["status_quote"], changes) == ("unknown", "", [])
    # 근거 문장이 없던 예전 상태에서 바뀐 것은 '변경'으로 적지 않는다
    _, changes = _reread("Full Playing $1,420. Full membership is now closed", {"fees": fees, "status": "closed", "status_quote": "Full membership is now closed"}, {**prev, "status": "open", "status_quote": ""})
    assert changes == []


def test_changed_page_keeps_fee_only_while_its_sentence_is_still_there():
    prev = {"text_hash": "old", "fees": [_fee("adult", 2130.0, "7 Days", "7 Days | $2,130 +"), _fee("joining", 750.0, "Joining Fee", "a one-off Joining Fee of $750", "once")]}
    # 입회비 문장은 남아 있고 연회비 줄은 없어진 페이지. AI 는 9홀 요금만 읽음
    fac, changes = _reread("There is a one-off  Joining Fee of $750. 9 Hole $900", {"status": "open", "fees": [_fee("other", 900, "9 Hole", "9 Hole $900")]}, prev)
    assert {f["kind"]: f["amount"] for f in fac["fees"]} == {"other": 900.0, "joining": 750.0}
    assert fac["last"] == {"adult": {"label": "7 Days", "amount": 2130.0, "period": "year", "date": "2026-11-13"}} and changes == []
    # 다음에 다시 확인되면 '이전 값'에서 빠진다
    again, _ = _reread("7 Days $2,250 and Joining Fee $750", {"fees": [_fee("adult", 2250, "7 Days", "7 Days $2,250"), _fee("joining", 750, "Joining Fee", "", "once")]}, {**fac, "text_hash": "older"})
    assert "last" not in again and leisure.fee_map(again["fees"])["adult"] == 2250.0


def test_same_line_filed_under_other_is_not_an_earlier_value():
    line = ("Weekday Membership", "Weekday Membership | $1,200.00")
    page, answer = "Weekday Membership | $1,200.00 and new words", {"fees": [_fee("other", 1200.0, *line)]}
    fac, changes = _reread(page, answer, {"text_hash": "old", "fees": [_fee("adult", 1200.0, *line)]})
    assert leisure.fee_map(fac["fees"])["adult"] == 1200.0 and "last" not in fac and changes == []
    # 이미 '이전 값'으로 잘못 내려간 것도 되돌린다
    fac, changes = _reread(page, answer, {"text_hash": "old", "fees": [_fee("other", 1200.0, *line)],
                                          "last": {"adult": {"label": line[0], "amount": 1200.0, "period": "year", "date": "2026-11-13"}}})
    assert leisure.fee_map(fac["fees"])["adult"] == 1200.0 and "last" not in fac and changes == []


def test_same_page_does_not_keep_a_price_that_is_not_on_it():
    fees = [_fee("adult", 1420.0, "Full Playing", "Full Playing $1,420"), _fee("joining", 2000.0, "Joining fee", "a joining fee of $2,000.00", "once")]
    fac, changes = _reread("Full Playing $1,420 per year", {"fees": fees[:1]}, {"text_hash": "same", "fees": fees}, force=True)
    assert leisure.fee_map(fac["fees"]) == {"adult": 1420.0} and fac["last"]["joining"]["amount"] == 2000.0 and changes == []


def test_page_without_any_price_keeps_old_values_and_old_check_date():
    prev = {"text_hash": "old", "fees": [_fee("adult", 2130.0, "7 Days", "7 Days | $2,130 +")]}
    fac, changes = _reread("Please contact the office for prices.", {"fees": []}, prev)
    assert fac["fees"][0]["amount"] == 2130.0 and fac["checked"] == "2026-11-13" and fac["text_hash"] == "old" and changes == []
    assert fac["unread"] == "2026-12-21"      # 화면은 '이전 값 11/13'으로 표시
    again, _ = _reread("7 Days | $2,130 +", {"fees": prev["fees"]}, {**fac})      # 다시 읽히면 표시를 지운다
    assert "unread" not in again and again["checked"] == "2026-12-21"
    same, _ = _reread("7 Days | $2,130 +", {"fees": []}, {**fac, "text_hash": "same"})      # 요금을 확인했던 글로 돌아온 경우
    assert "unread" not in same and same["checked"] == "2026-12-21"
    # 금액이 없는 글에서도 가입 상태는 그 글의 문장으로 다시 판단한다
    was = {**prev, "status": "open", "status_quote": "New members are welcome"}
    shut = "Membership is currently closed to new members."
    fac, changes = _reread(shut, {"fees": [], "status": "closed", "status_quote": shut}, was)
    assert fac["status"] == "closed" and [(c["field"], c["new"]) for c in changes] == [("status", "closed")] and fac["fees"][0]["amount"] == 2130.0
    fac, changes = _reread("Please register your expression of interest", {"fees": [], "status": "open", "status_quote": "register your expression of interest"}, was)
    assert fac["status"] == "unknown" and changes == []


def test_picking_another_membership_type_is_not_a_price_change():
    prev = {"kind": "sailing", "text_hash": "old", "fees": [_fee("family", 510.0, "Family 2 (2 members)", "Family 2 (2 members) | $510")]}
    page = "Family 2 (2 members) $510 Family 3 (3 or more members) $595"
    fac, changes = _reread(page, {"fees": [_fee("couple", 510, "Family 2 (2 members)", "Family 2 (2 members) | $510"), _fee("family", 595, "Family 3 (3 or more members)", "")]}, prev)
    assert changes == [] and leisure.fee_map(fac["fees"])["family"] == 595.0
    # 정말 오른 경우(이전 줄이 없어짐)는 기록한다
    _, changes = _reread("Family 2 (2 members) $540", {"fees": [_fee("family", 540, "Family 2 (2 members)", "")]}, prev)
    assert [(c["field"], c["old"], c["new"]) for c in changes] == [("family", 510.0, 540.0)]


def test_representative_skips_renewal_veteran_and_special_prices():
    out = leisure.normalize_primary([_fee("adult", 310, "Veteran"), _fee("adult", 395, "Senior (Under 35)"), _fee("adult", 610, "Senior (Adult)"),
                                     _fee("family", 955, "Family"), _fee("family", 890, "Renewing Membership – Family")], "sailing")
    assert {f["kind"]: f["label"] for f in out if f["kind"] != "other"} == {"adult": "Senior (Adult)", "family": "Family"}
    out = leisure.normalize_primary([_fee("greenfee18", 25, "MONDAY GREEN FEE SPECIALS", "", "round")], "golf")
    assert [f["kind"] for f in out] == ["other"]      # 월요일 행사 요금으로 손익분기를 계산하지 않게
    out = leisure.normalize_primary([_fee("greenfee18", 50, "Affiliate 18 Holes Members Guest", "", "round"), _fee("greenfee18", 65, "Affiliate Adult 18 Holes", "", "round")], "golf")
    assert [f["kind"] for f in out] == ["other", "greenfee18"]


# ── 골프: 가족 회원권·입회비가 "없는 것"과 "모르는 것"을 구분하는지 ──

def test_family_line_means_a_membership_not_relatives_or_events():
    assert leisure.family_line("Family memberships are available for up to two adults and three children. Enquire.").startswith("Family memberships are available")
    assert leisure.family_line("Join us!\nFamily Play Membership | $7,250") == "Family Play Membership | $7,250"
    assert leisure.family_line("Memberships for couples start in May")
    for t in ("New golfers who are family members or partners of current members", "Family golf day every Sunday", "Friends and family rates apply",
              "Parklands Social Club family membership (12 months) $25", "One membership per household"):
        assert leisure.family_line(t) == "", t


def test_page_says_tells_none_from_unknown():
    page = "[https://a.nz/membership]\nFull Playing $2,000\nWeekday $1,500\n9 Hole $900\nJunior $300\nJoining fee $500"
    fees = [_fee("adult", 2000, "Full Playing"), _fee("other", 1500, "Weekday"), _fee("other", 900, "9 Hole"), _fee("joining", 500, "Joining fee", period="once")]
    assert leisure.page_says(fees, page) == {"family": "none"}                                     # 회원 종류를 다 적은 표에 가족이 없음
    assert leisure.page_says(fees[:1], "[https://a.nz/join]\nFull Playing $2,000") == {}           # 한 종류만 읽었으면 모름
    no_join = [f for f in fees if f["kind"] != "joining"]
    assert leisure.page_says(no_join, page.replace("Joining fee $500", "")) == {"family": "none", "joining": "none"}
    assert leisure.page_says(no_join, page) == {"family": "none"}                                   # 입회비 이야기는 있는데 못 읽은 것 → 없다고 하지 않는다
    assert leisure.page_says(no_join, page.replace("Joining fee $500", "No joining fee for new members."))["joining"] == "zero"
    assert "joining" not in leisure.page_says(no_join, page.replace("Joining fee $500", "Juniors pay no joining fee."))
    says = leisure.page_says(fees, page + "\nFamily memberships are available, please enquire.")
    assert says["family"] == "ask" and "please enquire" in says["family_quote"]
    assert leisure.page_says(fees + [_fee("family", 3500, "Family")], page)["family"] == "fee"
    # 금액 없이 종류만 적힌 회원 페이지, 그린피 페이지의 '주니어·9홀'은 회원 종류가 아니다
    listed = "FULL MEMBERSHIPS (OPEN)\nWEEKDAY MEMBERSHIPS (OPEN)\nUNDER 35 MEMBERSHIP (OPEN)\nUNDER 20 MEMBERSHIP (OPEN)\n7 Day POA"
    assert leisure.page_says([], f"[https://a.nz/membership]\n{listed}") == {"family": "none", "adult": "ask"}
    assert leisure.page_says([], f"[https://a.nz/green-fees]\n{listed}") == {}


def test_family_joining_fee_is_kept_apart_and_stays_the_same_when_repeated():
    fees = [_fee("joining", 2000, "Individual Membership Joining Fee", period="once"), _fee("other", 3500, "Family Membership Joining Fee", period="once"),
            _fee("joining", 5000, "Corporate Joining Fee", period="once"), _fee("family", 7250, "Family Play Membership")]
    once = leisure.normalize_primary(fees, "golf")
    assert {f["kind"]: f["amount"] for f in once if f["kind"] != "other"} == {"joining": 2000, "joining_family": 3500, "family": 7250}
    assert leisure.normalize_primary(once, "golf") == once
    only = leisure.normalize_primary([_fee("joining", 3500, "Family Joining Fee", period="once")], "golf")
    assert [f["kind"] for f in only] == ["joining_family"]                                          # 가족 입회비를 1인 입회비로 보여 주지 않는다


def test_prices_dropped_by_the_text_extractor_come_back_with_their_names():
    html = "<html><body><table><tr><td>Full Playing</td><td>$2,191.00</td></tr><tr><td>7 days</td><td>4,750</td></tr></table><p>Entry fee</p><p>$1,500</p><p>Phone 09 411 8454</p></body></html>"
    out = leisure.with_lost_prices("Members enjoy the links.", html)
    assert "Full Playing | $2,191.00" in out and "7 days | 4,750" in out and "Entry fee\n$1,500" in out
    assert leisure.with_lost_prices("Full Playing $2191 and 7 days 4,750, entry $1,500", html) == "Full Playing $2191 and 7 days 4,750, entry $1,500"


def test_contact_uses_club_lines_only():
    html = '<a href="tel:+64 21 555 0100">Coach</a><a href="tel:+6494435002">Call</a><a href="mailto:jane.doe@club.nz">Jane</a><a href="mailto:Admin@Club.co.nz?subject=Hi">Mail</a>'
    assert leisure.contact_of(html) == {"tel": "09 443 5002", "mail": "admin@club.co.nz"}
    assert leisure.contact_of('<a href="tel:+64 (0)9 975 6330">x</a>') == {"tel": "09 975 6330"} and leisure.contact_of("<p>09 1</p>") == {}
    assert leisure.contact_of("<footer>Ph: (09) 281 5414 | golf@windrossfarm.co.nz | GST 123-456-789</footer>") == {"tel": "09 281 5414", "mail": "golf@windrossfarm.co.nz"}


def test_values_seen_in_search_only_fill_blanks_and_leave_when_the_page_is_read():
    web = {"date": "2026-12-25", "url": "https://a.nz/m", "fees": [{"label": "Full", "kind": "adult", "amount": 2080, "period": "year"}, {"label": "Joining", "kind": "joining", "amount": 500, "period": "once"}]}
    manual = {"g-a": {"web": web}}
    fac = leisure.merge_manual({"id": "g-a", "fees": [_fee("joining", 600.0, "Joining fee", "Joining fee $600", "once")]}, manual)
    assert [(f["kind"], f["amount"], f.get("source")) for f in fac["fees"]] == [("joining", 600.0, None), ("adult", 2080, "web")] and fac["web"]["date"] == "2026-12-25"
    assert leisure.merge_manual(dict(fac), manual)["fees"] == fac["fees"]                           # 여러 번 적용해도 같다
    page = "Full Playing $2,150 a year. Weekday $1,500. 9 Hole $900. Joining fee $600"
    leisure.time.sleep = lambda s: None

    class LLM:
        requests = 0

        def json_call(self, **_):
            return {"items": [{"id": "g-a", "status": "unknown", "season": "", "note": "", "fees": [_fee("adult", 2150, "Full Playing", "Full Playing $2,150")]}]}

    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "home": "https://a.nz", "pages": ["https://a.nz/m"], "tel": "09 111 1111"}]}
    with httpx.Client(transport=httpx.MockTransport(_page_handler(page))) as client:
        out = leisure.build(src, manual, {"facilities": [{**fac, "kind": "golf", "name": "A", "ll": [-36.8, 174.7], "checked": "2026-12-01", "text_hash": "x"}]}, client, lambda n: LLM(), "2026-12-26")
    got = out["facilities"][0]
    assert {f["kind"]: (f["amount"], f.get("source")) for f in got["fees"]} == {"adult": (2150.0, None), "joining": (600.0, None)}
    assert "web" not in got and out["new_changes"] == [] and got["tel"] == "09 111 1111"            # 검색 값 2,080 → 2,150 은 요금 변경이 아니다


def test_status_and_notes_seen_in_search_also_leave_when_the_page_is_read():
    web = {"date": "2026-12-25", "url": "https://a.nz/m", "note": "7일 회원은 마감", "note_en": "Full", "status": "closed", "status_quote": "This category is now full.",
           "says": {"family": "none"}, "fees": [_fee("adult", 2191, "Full Playing"), _fee("other", 1093, "Off Peak")]}
    manual = {"g-a": {"web": web}}
    base = {"id": "g-a", "status": "unknown", "fees": [_fee("greenfee18", 120.0, "Affiliate 18 Holes", period="round")]}
    fac = leisure.merge_manual(dict(base), manual)
    assert (fac["status"], fac["says"], fac["web"]) == ("closed", {"family": "none"}, {"date": "2026-12-25", "url": "https://a.nz/m", "note": "7일 회원은 마감", "note_en": "Full", "says": ["family"], "status": True})
    assert leisure.merge_manual(dict(fac), manual) == fac                                           # 여러 번 적용해도 같다
    bare = leisure.without_web(fac)
    assert bare["status"] == "unknown" and bare["says"] == {} and bare["fees"] == base["fees"] and "web" not in bare
    mine = leisure.merge_manual({**base, "status": "open", "says": {"family": "ask"}}, manual)      # 수집기가 읽은 판단이 먼저
    assert (mine["status"], mine["says"]["family"]) == ("open", "ask") and "status" not in mine["web"] and "says" not in mine["web"]
    read = leisure.merge_manual({**fac, "fees": fac["fees"][:1] + [_fee("adult", 2300.0, "Full Playing")]}, manual)
    assert "web" not in read and read["status"] == "unknown" and len(read["fees"]) == 2             # 연회비가 읽히면 통째로 빠진다
    note = {"g-a": {"web": {"date": "2026-12-25", "url": "https://a.nz/m", "note": "눌러야 펼쳐지는 표"}}}
    assert leisure.merge_manual(dict(base), note)["web"]["note"] == "눌러야 펼쳐지는 표"               # 금액 없이 메모만: 연회비가 비어 있을 때만
    assert "web" not in leisure.merge_manual({**base, "fees": [_fee("adult", 2300.0, "Full")]}, note)


def test_joining_fee_without_amount_and_ask_us_sentences():
    page = "[https://a.nz/playinginfo]\n202/2027 Membership & Subscriptions\nJoining Fee- New Members (Exempt Under 30 years and Women membership)\nFull Membership $815\nJunior $150\nSecondary $740"
    fees = [_fee("adult", 815, "Full Membership"), _fee("junior", 150, "Junior"), _fee("other", 740, "Secondary")]
    says = leisure.page_says(fees, page)
    assert says["joining"] == "ask" and says["joining_quote"] == "Joining Fee- New Members (Exempt Under 30 years and Women membership)"
    assert "joining" not in leisure.page_says(fees + [_fee("joining", 200, "Joining Fee", period="once")], page)
    assert leisure.joining_line("Juniors pay no joining fee. Entry fee for the twilight is $5.") == ""
    assert leisure.joining_line("Joining fee $500") == leisure.joining_line("$500 joining fee") == leisure.joining_line("Joining fee\n$500") == ""   # 적힌 금액을 못 읽은 것
    assert leisure.joining_line("- $1,000 administration fee, credited to the entrance fee on election.").endswith("credited to the entrance fee on election.")
    ask = "[https://a.nz/club-membership]\nPlease phone or email us to discuss the best membership option for you.\nHandicap & Affiliated $185"
    assert leisure.page_says([_fee("other", 185, "Handicap & Affiliated Membership")], ask) == {"adult": "ask"}
    assert "adult" not in leisure.page_says([_fee("adult", 2000, "Full")], ask)
    cheap = leisure.normalize_primary([_fee("adult", 140, "Annual fee", "Handicap included in $140 annual fee")], "golf")
    assert cheap[0]["kind"] == "other"                                                              # 핸디캡만 주는 클럽 회비는 정회원 연회비가 아니다
    assert leisure.normalize_primary([_fee("adult", 145, "Annual fee", "$145 per year")], "golf")[0]["kind"] == "other"
    assert leisure.normalize_primary([_fee("adult", 145, "Annual fee", "$145 per year")], "sailing")[0]["kind"] == "adult"   # 골프장만의 규칙
    assert leisure.normalize_primary([_fee("adult", 1730, "Full", "Full $1,730 handicap included")], "golf")[0]["kind"] == "adult"


def test_a_heading_is_not_proof_that_joining_is_open():
    t = "202/2027 Membership & Subscriptions. REGISTER NOW. Interested in joining? If you are interested in becoming a part of the club, please phone us."
    q = lambda s: leisure.clean_status({"status": "open", "status_quote": s}, t)[0]  # noqa: E731
    assert q("202/2027 Membership & Subscriptions") == "unknown"
    assert q("REGISTER NOW") == q("Interested in joining?") == q("If you are interested in becoming a part of the club") == "open"


def test_open_waitlist_is_a_waitlist():
    t = "Our waitlist for 2027 is now open for applications. We have no waiting list. Memberships are open now."
    q = lambda s: leisure.clean_status({"status": "open", "status_quote": s}, t)[0]  # noqa: E731
    assert q("Our waitlist for 2027 is now open for applications.") == "waitlist"
    assert q("We have no waiting list.") != "waitlist" and q("Memberships are open now.") == "open"


def test_addresses_and_contacts_update_without_reading_pages():
    old = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "home": "https://old.nz", "fees": [_fee("adult", 100.0, "Full")], "tel": "09 000 0000", "checked": "2026-11-01"}]}
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "area": "Albany", "home": "https://new.nz", "tel": "09 415 9924", "mail": "admin@a.nz"}]}
    with httpx.Client(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(AssertionError("network")))) as client:
        fac = leisure.build(src, {}, old, client, lambda n: None, "2026-12-25", only={"__none__"})["facilities"][0]
    assert (fac["home"], fac["tel"], fac["mail"], fac["area"], fac["checked"]) == ("https://new.nz", "09 415 9924", "admin@a.nz", "Albany", "2026-11-01") and fac["fees"][0]["amount"] == 100.0


def test_fee_tables_are_unfolded_with_their_column_names():
    html = """<html><body><table><tr><td>menu</td></tr><tr><td><table>
      <tr><th>Category</th><th>Joining Fee</th><th>Annual Subscription</th></tr>
      <tr><td>18 Hole</td><td>$6,000</td><td>$4,150</td></tr>
      <tr><td colspan="3">Intermediate</td></tr>
      <tr><td>19-24yrs</td><td>1000</td><td>1,414.00</td></tr>
      <tr><td>Since</td><td>1998</td><td>-</td></tr></table></td></tr></table></body></html>"""
    assert leisure.table_lines(html) == ["Category: 18 Hole ; Joining Fee: $6,000 ; Annual Subscription: $4,150",
                                         "Intermediate ; Category: 19-24yrs ; Joining Fee: $1000 ; Annual Subscription: $1,414.00"]
    merged = "<table><tr><th>Type</th><th colspan='2'>Fees</th></tr><tr><td>7 days</td><td>4,875</td><td>4,875</td></tr></table>"
    assert leisure.table_lines(merged) == ["Type: 7 days ; Fees: $4,875 ; Fees: $4,875"]
    assert leisure.table_lines("<p>no table</p>") == [] and leisure.table_lines("") == []


def test_prices_written_only_in_scripts_are_found():
    html = """<p>Full Play</p><script>self.push([1,"x\\"children\\":\\"Annual Subscription: $3,900.00 (inclusive of $665 Wainui Credit)\\""])</script><script>s.replace(/a/,"$1")</script>"""
    assert leisure.script_prices(html, "Full Play") == ["Annual Subscription: $3,900.00 (inclusive of $665 Wainui Credit)"]
    assert leisure.script_prices(html, "we ask $3,900 and give $665") == []


def test_family_membership_text_survives_even_if_the_extractor_drops_it():
    html = "<nav>Home</nav><div><p>Our family memberships are for up to two adults and three children up to the age of 25. Please enquire.</p></div>"
    assert leisure.golf_text("7-days 4,875 4,875", html).startswith("Our family memberships are for up to two adults")


def test_long_golf_pages_keep_prices_without_dollar_signs():
    filler = "\n".join(f"Members enjoy hole {i} of the course and its trees" for i in range(90))
    text = filler + "\nPlus - play any day\nseven days 2130\nJoining fees of $750 apply\n" + filler + "\nin 2026 we planted trees"
    out = leisure.focus_golf(text, 600)
    assert "Plus - play any day\nseven days 2130\nJoining fees of $750 apply" in out and len(out) <= 600 and "in 2026" not in out
    assert "seven days 2130" not in leisure.focus(text, 600)                                          # 다른 시설의 글 고르기는 그대로
    assert leisure.focus_golf("short", 600) == "short"


def test_joining_fee_is_the_whole_fee_and_not_a_processing_charge():
    q = "Joining Fee: $300.00 (that's a $500.00 Joining Fee less the $200.00 Application Fee leaving $300.00 "
    fees = [_fee("adult", 1730, "Full Playing"), _fee("other", 200, "Application Fee", period="once"), _fee("joining", 300, "Joining Fee", q, "once")]
    out = leisure.normalize_primary(fees, "golf")
    assert {f["kind"]: f["amount"] for f in out if f["kind"] != "other"} == {"adult": 1730, "joining": 500.0} and leisure.normalize_primary(out, "golf") == out
    assert [f["kind"] for f in leisure.normalize_primary([_fee("joining", 1000, "$1,000 administration fee", period="once")], "golf")] == ["other"]
    assert [f["kind"] for f in leisure.normalize_primary([_fee("adult", 185, "Handicap & Affiliated Membership")], "golf")] == ["other"]
    assert [f["kind"] for f in leisure.normalize_primary([_fee("adult", 185, "Handicap & Affiliated Membership")], "sailing")] == ["adult"]


def test_a_new_official_address_is_not_a_price_change():
    old = {"checked": "2026-12-25", "src": ["https://club2.cw.golf.co.nz/fees"], "fees": [_fee("adult", 1325, "Full")]}
    new = {"id": "g-a", "name": "A", "src": ["https://www.club.co.nz/fees"], "fees": [_fee("adult", 1730, "Full Playing")]}
    assert leisure.detect_changes(old, new, "2026-12-25") == []
    again = {**new, "src": ["https://club.co.nz/fees?x=1"], "fees": [_fee("adult", 1800, "Full Playing")]}
    assert [c["new"] for c in leisure.detect_changes({**new, "checked": "2026-12-25"}, again, "2027-09-10")] == [1800]


def test_note_that_is_only_a_season_is_dropped():
    assert leisure.clean_note("2026/2027 시즌", "2026/2027", "2026-12-25") == leisure.clean_note("2026/27 시즌 기준.", "2026/27", "2026-12-25") == ""
    assert leisure.clean_note("2명의 현회원 추천 필요", "", "2026-12-25") == "2명의 현회원 추천 필요"
    assert leisure.clean_note("2022년 기준", "2022 fees", "2026-12-25") == "2022년 기준"                    # 오래된 요금표라는 표시는 남는다


def test_note_keeps_only_a_really_old_year():
    assert leisure.clean_note("2017년 기준", "2022 Membership Structure", "2026-12-25") == ""              # 글에 없는 연도
    assert leisure.clean_note("2026/2027년 기준", "2026/2027 fees", "2026-12-25") == ""                    # 지금 요금표
    assert leisure.clean_note("2026년 기준 30세 미만 입회비 면제", "2026 fees", "2026-12-25") == "30세 미만 입회비 면제"
    assert leisure.clean_note("2022년 기준, 전화 문의", "2022 fees", "2026-12-25") == "2022년 기준, 전화 문의"


def test_a_bot_check_page_is_not_read_and_old_values_stay():
    """확인 화면이 대신 오면 읽지 못한 것으로 보고, 같은 사이트를 더 열지 않는다. 요금·판단·확인일은 이전 그대로."""
    asked: list[str] = []

    def handler(request):
        if "nominatim" in request.url.host:
            return httpx.Response(200, json=[])
        asked.append(request.url.path)
        return httpx.Response(200, text="<html><body><p>Please wait while your request is being verified...</p></body></html>", headers={"content-type": "text/html"})

    old = {"id": "g-a", "kind": "golf", "name": "A", "ll": [-36.8, 174.7], "checked": "2026-12-01", "text_hash": "x", "status": "waitlist", "status_quote": "Waitlist is open.",
           "fees": [_fee("greenfee18", 200.0, "Visitor", period="round")], "says": {"adult": "ask", "family": "none"}}
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A", "home": "https://a.nz", "pages": ["https://a.nz/m", "https://a.nz/n"]}]}
    leisure.time.sleep = lambda s: None
    leisure.BLOCKED.clear()
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = leisure.build(src, {}, {"facilities": [old]}, client, lambda n: (_ for _ in ()).throw(AssertionError("AI")), "2026-12-26", force=True)
    leisure.BLOCKED.clear()
    got = out["facilities"][0]
    assert asked == ["/m"] and out["new_changes"] == []
    assert (got["says"], got["status"], got["checked"], len(got["fees"])) == (old["says"], "waitlist", "2026-12-01", 1) and "unread" not in got


def test_script_text_escapes_and_double_notes():
    html = '<script>self.push("\\u003cp\\u003e$145 per year\\u003c/p\\u003e")</script>'
    assert leisure.script_prices(html, "") == ["$145 per year"]
    src = {"facilities": [{"id": "g-a", "kind": "golf", "name": "A"}, {"id": "g-b", "kind": "golf", "name": "B", "note": "손으로 적은 안내"}]}
    web = {"web": {"date": "2026-12-25", "note": "직접 확인한 메모"}}
    old = {"facilities": [{"id": i, "kind": "golf", "name": i, "ll": [-36.8, 174.7], "fees": [], "note": "AI 메모"} for i in ("g-a", "g-b")]}
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[]))) as client:
        out = leisure.build(src, {"g-a": web, "g-b": web}, old, client, lambda n: None, "2026-12-26")
    assert [f["note"] for f in out["facilities"]] == ["", "손으로 적은 안내"]
