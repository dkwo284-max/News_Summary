import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import market_live as M  # noqa: E402

CFG = yaml.safe_load((M.ROOT / "market_live.yaml").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 31, 6, 0, tzinfo=timezone.utc)


def it(i, title, h, src="A", **k):
    return {"id": i, "at": M.iso(NOW - timedelta(hours=h)), "src": src, "url": f"https://x/{i}", "t": title, **k}


def test_merge_groups_tags_and_drops():
    rows = [it("1", "Fed holds rates steady, signals two hikes in 2027", 5), it("2", "Fed holds rates steady and signals two hikes", 4, "B"),
            it("3", "Nvidia shares jump 5% on new chip order", 3), it("4", "Local bakery wins pie award", 2), it("5", "원달러 환율 1,320원대로 하락", 1, "C")]
    out = {i["id"]: i for i in M.merge([], rows, CFG, NOW)}
    assert set(out) == {"1", "3", "5"} and [m["src"] for m in out["1"]["more"]] == ["B"]
    assert out["3"]["tk"] == ["NVDA"] and "USD" in out["1"]["cur"] and out["5"]["cur"] == ["KRW"]
    again = M.merge(list(out.values()), [it("2", "Fed holds rates steady and signals two hikes", 4, "B")], CFG, NOW)
    assert len(again) == 3 and len(next(i for i in again if i["id"] == "1")["more"]) == 1


def test_rules_do_not_overmatch():
    cur, topics = M.rules(CFG)
    f = lambda t: M.tag({"t": t}, cur, topics)   # noqa: E731
    x = f("He said the meta-analysis was fed to paid staff")
    assert x["tp"] == [] and x["cur"] == []
    assert "AAPL" not in f("Apple pie recipe from pineapple growers".lower())["tk"]
    assert f("Brussels weighs carbon rules")["tp"] == []
    assert "ukraine" in f("Russia launches new drone attack on Kyiv")["tp"]
    assert f("Kiwi dollar slips after RBNZ hint")["cur"] == ["NZD"]


def test_rank_change_needs_two_full_days():
    rows = [it(str(n), f"Nvidia {w} {w * 2}", 2 + n * .1) for n, w in enumerate(["amber", "birch", "cedar"])] + [it(f"o{n}", f"Oil price {w} {w * 2}", 30 + n * .1) for n, w in enumerate(["delta", "ember", "flint", "grove"])] + [it("z", "Oil jumps zeta", 3), it("y", "Crude slides eta", 4)]
    items = M.merge([], rows, CFG, NOW)
    first = M.rank(items, CFG, NOW, M.iso(NOW))
    assert first[0]["k"] == "NVDA" and first[0]["d"] is None
    late = {t["k"]: t for t in M.rank(items, CFG, NOW, M.iso(NOW - timedelta(days=3)))}
    assert late["NVDA"]["d"] == "new" and late["oil"]["d"] == -1 and late["oil"]["p"] == 4


def test_onset():
    days = [(f"2026-{7 + n // 30:02d}-{n % 30 + 1:02d}", 1.0) for n in range(100)]
    assert M.onset(days) is None
    hot = days[:90] + [(d, 5.0) for d, _ in days[90:]]
    assert days[88][0] <= M.onset(hot) <= days[92][0]


def test_issue_buttons_and_start(tmp_path):
    items = M.merge([], [it(str(n), f"Iran {w} {w * 2} strikes {w * 3}", n + 1) for n, w in enumerate(["amber", "birch", "cedar", "delta", "ember"])], CFG, NOW)
    got = M.issues(items, CFG, NOW, {"mideast": "2026-12-20"})
    assert [g["k"] for g in got] == ["iran"] and got[0]["since"] == "2026-12-20" and got[0]["n"] == 5
    assert M.onsets(tmp_path / "none.json") == {} and isinstance(M.onsets(M.ROOT / "web/public/data/tension-days.json"), dict)
    cur, topics = M.rules(CFG)
    assert M.tag({"t": "김정남 신한은행장 취임"}, cur, topics)["cur"] == [] and M.tag({"t": "한은 기준금리 동결"}, cur, topics)["cur"] == ["KRW"]


def yahoo(last, prev=700.0):
    t0 = int((NOW - timedelta(days=60)).timestamp())
    ts_ = [t0 + n * 86400 for n in range(61)]
    c = [prev * (1.004 if n % 2 else 1) for n in range(59)] + [prev, last]
    return {"chart": {"result": [{"meta": {"regularMarketPrice": last, "regularMarketTime": int(NOW.timestamp())}, "timestamp": ts_, "indicators": {"quote": [{"close": c}]}}]}}


def client(last):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=yahoo(last)) if "yahoo" in r.url.host else httpx.Response(429)))


def test_fx_alert_only_when_unusual_and_keeps_first_time():
    items = M.merge([], [it("5", "원달러 환율 급락, 한국은행 개입 경계", 1, "C")], CFG, NOW)
    assert "alert" not in M.fx(CFG, client(701.0), NOW, items, {})
    a = M.fx(CFG, client(720.0), NOW, items, {})
    assert a["alert"]["c"] > 2 and a["alert"]["news"][0]["src"] == "C"
    b = M.fx(CFG, client(721.0), NOW + timedelta(minutes=30), items, a)
    assert b["alert"]["key"] == a["alert"]["key"] and b["alert"]["first"] == a["alert"]["first"]
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert M.fx(CFG, bad, NOW, items, a)["pairs"]["NZDKRW"]["stale"] is True


class LLM:
    def __init__(self, rows):
        self.rows = rows

    def json_call(self, **k):
        return {"items": self.rows}


def test_translate_drops_invented_numbers():
    items = M.merge([], [it("1", "Fed holds rates steady at 4%", 2), it("2", "Nvidia jumps 5% after earnings", 1)], CFG, NOW)
    M.translate(items, CFG, LLM([{"id": "1", "ok": True, "ko": "엔비디아, 실적 발표 뒤 9% 급등", "en": "Nvidia jumps 5%"}, {"id": "2", "ok": False, "ko": "연준 금리 4% 동결", "en": "Fed holds at 4%"}]), NOW, {})
    by = {i["id"]: i for i in items}
    assert "ko" not in by["2"] and by["2"]["en"] == "Nvidia jumps 5%" and by["1"]["ko"].startswith("연준") and by["1"]["hide"] == 1


def test_build_end_to_end():
    rss = ('<rss version="2.0"><channel><title>x</title><item><title>Iran tension lifts oil prices {n}</title><link>https://e/{n}</link><pubDate>Thu, 31 Dec 2026 0{n}:00:00 GMT</pubDate></item></channel></rss>')
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=yahoo(701.0)) if "yahoo" in r.url.host else httpx.Response(429) if "gdelt" in r.url.host
                                                   else httpx.Response(200, text=rss.replace("{n}", "3")) if "cnbc" in r.url.host else httpx.Response(403)))
    out = M.build(CFG, {}, NOW, c, None, M.GoogleGate(gap=0, sleep=lambda s: None))
    assert out["items"] and out["sources"]["ok"] == 2 and out["fx"]["pairs"]["NZDKRW"]["c"]
    assert json.dumps(out)


def test_seen_range_remembers_the_low_after_it_bounces():
    def coin(v):
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": {"rates": {"KRW": str(v)}}})))
    cfg, d = {"fx": {"seen": {"NZDKRW": {NOW.date().isoformat(): [708.10, 708.24]}}}}, NOW.date().isoformat()
    a = M.seen_range(cfg, coin(709.5), NOW, {})
    assert a["NZDKRW"] == {d: [708.10, 709.5]}            # 올라가도 먼저 찍은 최저는 그대로
    assert M.seen_range(cfg, coin(3.0), NOW, a)["NZDKRW"] == a["NZDKRW"]      # 잘못 찍힌 값은 버림
    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert M.seen_range(cfg, bad, NOW, a) == a
    later = M.seen_range({"fx": {}}, coin(712), NOW + timedelta(days=366), a)["NZDKRW"]
    assert list(later.values()) == [[708.10, 709.5], [712.0, 712.0]]
    assert list(M.seen_range({"fx": {}}, coin(712), NOW + timedelta(days=367), a)["NZDKRW"].values()) == [[712.0, 712.0]]
