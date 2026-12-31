import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import company_news as C  # noqa: E402

CFG = yaml.safe_load((C.ROOT / "company_news.yaml").read_text(encoding="utf-8"))
MS = C.matchers(CFG)
NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


def who(t, s="Example"):
    return C.who(t, s, MS, CFG)


def test_company_names_are_matched_carefully():
    assert who("Fisher & Paykel Healthcare to hire 200 in Auckland") == ["Fisher & Paykel Healthcare"]
    assert who("Mercury hits new high in space probe") == [] and who("Mercury cuts 90 roles", "RNZ") == ["Mercury"]
    assert who("ANZ to cut jobs in Sydney") == [] and who("ANZ New Zealand to cut jobs") == ["ANZ"]
    assert who("Partly cloudy with series of showers", "RNZ") == [] and who("Auto parts startup Partly raises $37m") == ["Partly"]
    assert who("Rocket Lab wins new contract", "scanx.trade") == [] and who("Rocket Lab wins new contract", "SpaceNews") == ["Rocket Lab"] and who("Rocket Lab to hire 300", "NZ Herald") == ["Rocket Lab"]


def test_kinds():
    k = lambda t: C.kind(t, CFG)  # noqa: E731
    assert [k("Spark to cut 300 roles"), k("Xero hiring 100 engineers"), k("Halter raises $165m"), k("Kiwibank profit falls"), k("Air NZ names new chief executive"), k("One NZ launches satellite service")] == \
        ["cut", "hire", "invest", "result", "lead", "biz"]
    assert k("Air NZ passenger removed from flight") is None


def test_merge_and_label():
    row = lambda i, t, h, s: {"id": i, "at": C.iso(NOW - timedelta(hours=h)), "co": ["Spark New Zealand"], "src": s, "url": "https://x", "t": t, "k": "cut"}  # noqa: E731
    out = C.merge([], [row("1", "Spark to cut 300 roles in major restructure", 5, "RNZ"), row("2", "Spark cut 300 roles in restructure", 4, "Stuff")], CFG, NOW)
    assert len(out) == 1 and out[0]["srcs"] == ["Stuff"] and out[0]["also"] == ["2"]

    class L:
        def json_call(self, **k):
            return {"items": [{"id": "1", "kind": "cut", "ko": "Spark, 구조조정으로 400개 자리 감축"}]}
    assert C.label(out, CFG, L()) == 1 and "ko" not in out[0]      # 숫자가 달라 우리말 제목을 쓰지 않음


def test_queries_cover_every_company():
    q = " ".join(C.queries(CFG))
    assert all((c.get("q") or c["name"]).strip('"') in q or (c.get("q") or "") in q for c in CFG["companies"])


def test_release_dates_use_auckland_day_and_survive_failure():
    import httpx
    cfg = {"calendar": {"src": "https://x.test/econ.json", "events": [{"id": "nz-jobs", "ko": "고용 발표", "url": "https://s.test/"}]}}
    now = C.datetime(2027, 1, 1, tzinfo=C.timezone.utc)
    body = {"events": [{"id": "nz-jobs", "items": [{"at": "2027-02-02T21:45Z", "ref": "4분기"}, {"at": "2026-11-03T21:45Z", "ref": "3분기"}]}, {"id": "us-gdp", "items": [{"at": "2027-01-28T13:30Z"}]}]}
    ok = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    got = C.dates(cfg, {}, now, ok)
    assert got == [{"d": "2027-02-03", "ko": "고용 발표 (4분기)", "url": "https://s.test/"}]
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert C.dates(cfg, {"cal": [*got, {"d": "2026-11-04", "ko": "x", "url": "https://s.test/"}]}, now, bad) == got
