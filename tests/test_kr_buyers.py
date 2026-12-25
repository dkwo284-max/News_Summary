"""'사는 사람들' 카드 계산(kr_buyers.py)과 손으로 고치는 발표 숫자 파일(buyers.json)."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import kr_buyers as B

DATA = Path(__file__).resolve().parents[1] / "web" / "public" / "data"
ASOF = date(2026, 12, 23)


def row(home, d, price, area=84.9):
    return ("동", str(home), f"단지{home}", area, B.ymd(d), price, 10)


def test_price_cuts_follow_the_order_of_deals():
    q = B.cuts(list(range(1000, 0, -1)))
    assert q["n"] == 1000 and len(q["q"]) == B.CUTS + 1
    assert q["q"][0] == 1 and q["q"][-1] == 1000 and abs(q["q"][20] - 500) <= 1 and q["q"] == sorted(q["q"])
    assert B.cuts([1] * (B.FEW - 1)) is None                    # 거래가 적으면 비움


def test_pairs_use_only_recent_resales_of_the_same_home():
    d = ASOF - timedelta(days=40)
    rows = [row(1, d, 100), row(1, d + timedelta(days=10), 103),                       # 비싸게
            row(2, d, 100), row(2, d + timedelta(days=10), 100.5),                     # 1% 안
            row(3, d, 100), row(3, d + timedelta(days=10), 95),                        # 싸게
            row(4, ASOF - timedelta(days=B.GAP + 5), 100), row(4, ASOF, 130),          # 너무 오래전 거래와는 견주지 않음
            row(5, d, 100, 59.9), row(5, d + timedelta(days=10), 150, 84.9)]           # 면적이 다르면 다른 집
    p = B.pairs(rows)
    assert [sum(x[j] for x in p.values()) for j in range(3)] == [1, 1, 1]
    assert B.pairs([row(1, d, 100), row(1, d, 140)]) == {}                             # 같은 날 두 건은 앞뒤를 알 수 없음
    same = [row(1, d, 100), row(1, d, 140), row(1, d + timedelta(days=9), 120)]        # 같은 날 여러 건은 평균(120)과 견줌
    assert list(B.pairs(same).values()) == [[0, 1, 0]]


def test_mood_is_share_up_minus_share_down_over_three_months():
    m = B.mood({"202610": [10, 0, 0], "202611": [20, 10, 10], "202612": [0, 0, 10], "202609": [0, 0, 100]}, ["202611", "202612"])
    assert m == {"n": 60, "up": 30, "dn": 20, "v": [round((30 - 110) * 100 / 150), round(10 * 100 / 60)]}
    assert B.mood({"202612": [B.MOOD_N - 1, 0, 0]}, ["202612"])["v"] == [None]
    assert B.back("202601", 2) == "202511"


def test_build_adds_groups_and_family_size():
    a = [row(i, ASOF - timedelta(days=i % 60), 50000 + i, 49.9 if i % 2 else 84.9) for i in range(60)]
    b = [row(i, ASOF - timedelta(days=i % 60), 90000 + i) for i in range(40)] + [row(99, ASOF - timedelta(days=200), 1)]
    x = B.build({"1": a, "2": b}, {"all2": ["1", "2", "없는 구"]}, ASOF)
    assert x["price"]["all"]["1"]["n"] == 60 and x["price"]["fam"]["1"]["n"] == 30
    assert x["price"]["all"]["all2"]["n"] == 100 and x["price"]["all"]["all2"]["q"][0] == 50000     # 200일 전 거래는 빠짐
    assert x["mood"]["months"][0] == "202512" and x["mood"]["months"][-1] == "202612" and len(x["mood"]["areas"]["all2"]["v"]) == B.MONTHS


# ── buyers.json: 새 발표가 나올 때 손으로 고치는 숫자 ─────────────────

def every(x, f):
    f(x)
    for y in (x.values() if isinstance(x, dict) else x if isinstance(x, list) else ()):
        every(y, f)


def test_published_numbers_are_well_formed():
    d = json.loads((DATA / "buyers.json").read_text(encoding="utf-8"))
    f = d["kr"]["funds"]
    assert abs(sum(v for _, v in f["rows"]) - 100) < 0.2                               # 자금 구성의 합은 100%
    codes = {a["k"] for a in json.loads((DATA / "kr-shapes.json").read_text(encoding="utf-8"))["areas"]}
    assert {r[0] for r in d["kr"]["loan"]["rows"]} <= codes

    def check(x):
        if isinstance(x, dict):
            if "u" in x:
                assert x["u"].startswith("https://") and x["t"] and x["en"]
            if "until" in x:
                date.fromisoformat(x["until"])
                assert x["src"]                                                       # 날짜가 있는 숫자는 출처가 있어야 함
            if "ko" in x:
                assert x["en"] and not re.search("[가-힣]", x["en"])
            if "pts" in x:
                assert [p[0] for p in x["pts"]] == sorted(p[0] for p in x["pts"])
    every(d, check)
