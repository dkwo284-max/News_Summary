"""뉴질랜드 시·구별 집값(nz_prices.py): 엑셀 줄 읽기 → 고점 대비·1년·3개월·언제 가격 → 막히면 지난 파일 유지."""
import json
from datetime import datetime

import httpx
import pytest

import housing_signal
import nz_prices as N

QS = ("all_quartiles", "quartile_1", "quartile_2", "quartile_3", "quartile_4")       # 아래 머리글은 2026년 9월판 엑셀 그대로
BASE = ("stat_type", "area_type", "area", "period")
HPI = (*BASE, *(f"residential_sales_used_for_HPI_{q}" for q in QS), *(f"house_price_index_{q}" for q in QS), *(f"house_price_index_{q}_annual_change" for q in QS))
SALES = (*BASE, "residential_sales", "lower_quartile_sale_price", "median_sale_price", "upper_quartile_sale_price")
MIX = (*BASE, "median_sale_price", "composition_quartile_1_low_percent", "composition_quartile_2_percent")
MONTHS = N.month_range("201001", "202605")


def curve(i, tilt=0.0):
    """2022년 1월(144번째)까지 오르고 그 뒤로 조금씩 내리는 지수."""
    return 1000 + 10 * min(i, 144) - (5 + tilt) * max(0, i - 144)


def book(areas, months=MONTHS, monthly=True):
    """[(종류, 이름, 기울기)] → 엑셀과 같은 두 시트의 줄."""
    h, s, x = [HPI], [SALES], [MIX]
    for kind, name, tilt in areas:
        for i, m in enumerate(months):
            d = datetime(int(m[:4]), int(m[4:]), 1)
            h.append(("3-Month rolling", kind, name, d, 30, 8, 8, 7, 7, *(curve(i, tilt + j / 10) for j in range(5)), *[0.1] * 5))
            if monthly:
                h.append(("Monthly", kind, name, d, 10, *[None] * 4, 99999, *[None] * 9))
        x.append(("12-Month rolling", kind, name, datetime(2026, 5, 1), 1, 0.5, 0.5))
        s.append(("12-Month rolling", kind, name, datetime(2026, 5, 1), 100, 700000, 800000.0, 990000))
        s.append(("3-Month rolling", kind, name, datetime(2026, 5, 1), 30, 710000, 810000, 1010000))
    return [("Instructions", [(None,) * 5, (None, "Property and Sales Statistics data extract")]), ("Sales", s), ("Sales composition", x), ("House Price Index", h)]


FULL = [("National", "New Zealand", 0), ("Region", "Auckland", 1), ("Region", "Wellington", 2), ("Region", "Waikato", 0), ("Territorial Authority", "Auckland", 1),
        ("Territorial Authority", "Christchurch City", 0)] + [("Territorial Authority", f"Town {chr(97 + i // 26)}{chr(97 + i % 26)} District", 0) for i in range(50)] \
    + [("Auckland Local Board", f"Board {chr(97 + i)}", 1) for i in range(20)]


def test_names_meet_across_files():
    assert N.area_key("National", "New Zealand") == "nz"
    assert N.area_key("Region", "Auckland") == "rg:auckland" and N.area_key("Territorial Authority", "Auckland") == "ta:aucklandcity"
    assert N.area_key("Auckland Local Board", "Ōrākei") == N.area_key("auckland  local board", "Orakei") == "lb:orakei"
    assert N.area_key("Territorial Authority", "Wanganui District") == N.area_key("Territorial Authority", "Whanganui District") == "ta:whanganuidistrict"
    assert N.area_key("Suburb", "Ponsonby") is None


@pytest.mark.parametrize("v,want", [(datetime(2026, 5, 1), "202605"), ("2026-05", "202605"), ("2026-05-01", "202605"), ("202605", "202605"), ("May 2026", "202605"),
                                    ("31/05/2026", "202605"), ("Quarter 2", None), (None, None)])
def test_period(v, want):
    assert N.period(v) == want


def test_columns():
    c = N.columns(HPI)
    assert [c[q] for q in N.Q] == [9, 10, 11, 12, 13] and c["used"] == 4      # 거래 건수나 연간 변화율 칸을 지수로 잘못 읽지 않음
    c = N.columns(SALES)
    assert (c["lq"], c["med"], c["uq"]) == (5, 6, 7)
    assert N.columns(MIX) == {} and N.columns(("Property and Sales data",)) == {} and N.columns(("area", "period")) == {}


def test_reads_only_the_rolling_series():
    raw = N.read_rows(book(FULL[:2]))
    assert max(raw["hpi"]["nz", "all"].values()) < 3000        # 한 달짜리 계열(99999)은 안 씀
    assert raw["used"]["nz"]["202605"] == 30
    assert raw["sales"][N.YEAR, "rg:auckland"]["202605"] == (700000, 800000, 990000)


def test_area_numbers():
    s = {m: curve(i) for i, m in enumerate(MONTHS)}
    a = N.area(s, "202605")
    now = s["202605"]
    assert a["peak"] == {"m": "202201", "v": round((now / s["202201"] - 1) * 100, 1)}
    assert a["m3"] == round((now / s["202602"] - 1) * 100, 1) and a["y1"] == round((now / s["202505"] - 1) * 100, 1)
    w = a["when"]
    assert w["st"] == "below" and w["dir"] == "down" and abs(s[w["m"]] / now - 1) < 0.005 and w["m"] < "202201"
    assert a["ix"][-1] == 100 and len(a["ix"]) == len(N.month_range(N.FIRST, "202605"))


def test_missing_months_are_not_replaced_by_neighbours():
    """작은 시군은 거래가 적은 달의 값이 비어 있다. 12개월 전 값이 없으면 13개월 전으로 채우지 않고 비워 둔다."""
    s = {m: curve(i) for i, m in enumerate(MONTHS) if m != "202505"}
    a = N.area(s, "202605")
    assert a["y1"] is None and a["m3"] is not None and a["ix"][-13] is None
    assert N.area({m: v for m, v in s.items() if m != "202605"}, "202605") is None


def test_build_and_validate():
    d = N.build(N.read_rows(book(FULL)), "x.xlsx", "2026-06-20")
    assert N.validate(d) == [] and d["period"] == "202605"
    assert "rg:wellington" not in d["areas"] and d["areas"]["rg:auckland"]["med"] == 800000
    assert [t["ko"] for t in d["tiers"]["reg"]] == ["전국", "오클랜드", "웰링턴", "크라이스트처치", "와이카토"]
    t = d["tiers"]["reg"][0]
    assert d["tiers"]["months"][-1] == "202605" and len(t["rows"]) == 5 and all(len(r["d"]) == N.N_TIERS for r in t["rows"])
    assert t["price"] == [710000, 810000, 1010000]
    few = N.build(N.read_rows(book(FULL[:12])), "x.xlsx", "2026-06-20")
    assert any("시군" in e for e in N.validate(few)) and any("로컬보드" in e for e in N.validate(few))


def test_find_link():
    html = '<a href="/other/notes.xlsx">n</a><a class="x" href="/assets/Property-and-Sales-data-download-June-2026.xlsx?a=1&amp;b=2">Download</a>'
    assert N.find_link(html) == "https://www.hud.govt.nz/assets/Property-and-Sales-data-download-June-2026.xlsx?a=1&b=2"
    assert N.find_link("<p>no file</p>") is None


class Site:
    """httpx.Client 대신: 주소 끝이 .xlsx 면 파일, 아니면 안내 화면."""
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
        return httpx.Response(self.xstatus, content=self.xlsx) if url.endswith(".xlsx") else httpx.Response(self.status, text=self.page)


LINK = '<a href="/f/Property-and-Sales-data-download-%s-2026.xlsx">x</a>'


@pytest.fixture
def run(tmp_path, monkeypatch):
    out = tmp_path / "nz-prices.json"
    out.write_text(json.dumps({"file": "Property-and-Sales-data-download-May-2026.xlsx", "period": "202604"}))
    before = out.read_text()

    def go(site, sheets=None):
        monkeypatch.setattr(N, "OUT", out)
        monkeypatch.setattr(housing_signal, "HIST", tmp_path / "hist.json")
        monkeypatch.setattr(N.sys, "argv", ["nz_prices.py"])
        monkeypatch.setattr(httpx, "Client", site)
        monkeypatch.setattr(N, "workbook", lambda data: sheets)
        return N.main(), out.read_text() != before
    go.out = out
    return go


@pytest.mark.parametrize("site", [Site("Request unsuccessful. Incapsula incident", 200), Site("no", 403), Site("<p>moved</p>"), Site(LINK % "June", xlsx=b"<html>blocked")])
def test_blocked_or_missing_keeps_the_old_file(run, site):
    assert run(site) == (0, False)


def test_same_file_is_not_downloaded_again(run):
    site = Site(LINK % "May")
    assert run(site) == (0, False) and len(site.seen) == 1


def test_new_file_replaces_the_old_one(run):
    site = Site(LINK % "June")
    assert run(site, book(FULL)) == (0, True)
    d = json.loads(run.out.read_text())
    assert d["period"] == "202605" and d["file"].endswith("June-2026.xlsx")
    assert "brief" not in json.dumps(site.headers).lower()      # 바깥 사이트에 앱 이름을 보내지 않음


def test_unknown_layout_or_older_data_is_refused(run):
    assert run(Site(LINK % "June"), [("Sheet1", [("a", "b"), (1, 2)])]) == (1, False)
    assert run(Site(LINK % "June"), book(FULL, months=N.month_range("201001", "202603"))) == (1, False)
