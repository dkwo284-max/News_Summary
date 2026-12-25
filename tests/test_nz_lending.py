"""뉴질랜드 새 모기지 통계(nz_lending.py): 표 머리글 읽기 → 마지막 달과 1년 전 비교 → 막히면 지난 파일 유지."""
import json
from datetime import datetime

import httpx
import pytest

import nz_lending as L

# 2026년 11월판 엑셀의 머리글 그대로 (앞 10칸과 헷갈리기 쉬운 칸들)
GROUP = (None, "Total lending", None, None, None, None, "Higher than 80% LVR lending", None, None, "Less than or equal to 80% LVR lending", None, "MEMO ITEM: Lending to investors", "Total borrowers", None)
NAME = (None, "A1. All borrower types (A2+A3+A4+A5)", "A2. First home buyers", "A3. Other owner-occupiers", "A4. Investors", "A5. Business purposes", "B1. All borrower types (B2+B3+B4+B5)", "B2. First home buyers",
        "B4. Investors", "C1. All borrower types (C2+C3+C4+C5)", "C2. First home buyers", "D1. Total lending (D2+D3)", "E1. All borrower types (E2+E3+E4+E5)", "E2. First home buyers")
UNIT = ("Unit", *["NZDm"] * 11, "no", "no")


def book(vals):
    """{(해, 달): (전체, 첫 집, 투자자, 첫 집 가운데 80% 넘는 대출)} → 시트의 줄."""
    rows = [GROUP, NAME, ("Notes", *[None] * 13), UNIT, ("Series Id", *[f"S{i}" for i in range(13)])]
    for (y, m), (t, f, i, h) in vals.items():
        rows.append((datetime(y, m, 28), t, f, 4000, i, 90, 1200, h, 30, 5900, 700, i, 20000, 2700))
    return rows


NOW = {(2025, 11): (8000, 1600, 1900, 850), (2026, 10): (7200, 1480, 1400, 808), (2026, 11): (7124, 1543, 1375, 830)}


def test_columns_are_found_by_meaning():
    t = L.table(book(NOW))
    assert t["202611"] == {"total": 7124, "fhb": 1543, "inv": 1375, "high": 830}      # 사람 수(E)·80% 이하(C) 칸을 잘못 읽지 않음
    assert L.table([GROUP[:4], NAME[:4], UNIT[:4], ("Series Id", "a", "b", "c")]) == {} and L.table([("a", "b"), (1, 2)]) == {}


def test_last_month_against_a_year_ago():
    d = L.build(L.table(book(NOW)), "2026-12-25")
    assert (d["m"], d["total"], d["totalYoy"], d["invYoy"], d["high"]) == ("202611", 7124, -11, -28, 54)
    assert d["until"] == "2027-02-19" and d["src"][0]["u"].startswith("https://www.rbnz.govt.nz/")
    assert L.build(L.table(book({k: v for k, v in NOW.items() if k != (2025, 11)})), "x") is None        # 1년 전이 없으면 짐작하지 않음
    assert L.build(L.table(book({**NOW, (2026, 11): (7124, 800, 1375, 830)})), "x") is None              # 일부가 전체보다 큼 = 칸이 어긋남
    dec = L.build(L.table(book({(2025, 12): (8000, 1600, 1900, 850), (2026, 12): (7000, 1500, 1300, 800)})), "x")
    assert dec["m"] == "202612" and dec["until"] == "2027-03-22"


def test_find_link():
    html = '<a href="/-/media/c/c30/hc30.xlsx">a</a><a href="/-/media/c/c31/hc31.xlsx?sc_lang=en&amp;rev=1">b</a>'
    assert L.find_link(html) == "https://www.rbnz.govt.nz/-/media/c/c31/hc31.xlsx?sc_lang=en&rev=1"
    assert L.find_link('<a href="/c30.xlsx">') is None


class Site:
    def __init__(self, page, status=200, xlsx=b"PK..", xstatus=200):
        self.page, self.status, self.xlsx, self.xstatus, self.seen = page, status, xlsx, xstatus, []

    def __call__(self, **k):
        self.headers = k.get("headers", {})
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url):
        self.seen.append(url)
        return httpx.Response(self.xstatus, content=self.xlsx) if ".xlsx" in url else httpx.Response(self.status, text=self.page)


PAGE = '<a href="/x/hc31.xlsx">x</a>'


@pytest.fixture
def run(tmp_path, monkeypatch):
    out = tmp_path / "nz-lending.json"

    def go(site, vals=NOW):
        monkeypatch.setattr(L, "OUT", out)
        monkeypatch.setattr(L, "PAUSE", 0)
        monkeypatch.setattr(httpx, "Client", site)
        monkeypatch.setattr(L, "sheet", lambda data: book(vals))
        before = out.read_text() if out.exists() else None
        return L.main(), (out.read_text() if out.exists() else None) != before
    go.out = out
    return go


def test_save_then_skip_the_same_month(run):
    site = Site(PAGE)
    assert run(site) == (0, True) and len(site.seen) == 2 and json.loads(run.out.read_text())["m"] == "202611"
    assert site.headers["User-Agent"].startswith("RBNZ-Automated-Agent/") and "brief" not in site.headers["User-Agent"].lower()   # 정해진 꼴. 앱 이름은 보내지 않음
    assert run(Site(PAGE)) == (0, False)
    assert run(Site(PAGE), {k: v for k, v in {**NOW, (2025, 10): (8300, 1700, 1970, 860)}.items() if k != (2026, 11)}) == (1, False)   # 더 옛 자료로 덮지 않음


@pytest.mark.parametrize("site", [Site("Just a moment...", 403), Site("<p>moved</p>"), Site(PAGE, xlsx=b"<html>blocked"), Site(PAGE, xstatus=403)])
def test_blocked_keeps_the_old_file(run, site):
    assert run(Site(PAGE)) == (0, True)
    assert run(site) == (0, False)
