"""집값 흐름 신호 — 뉴질랜드·한국 집값 화면의 '집값 흐름 신호' 카드용 (web/src/hsignal.ts).

신호는 지역마다 하나:
  d 내릴 위험    3개월 금리가 반년 새 0.5%p 이상 올랐고, 그 지역 거래가 1년 전보다 10% 넘게 줄었거나 값이 반년 새 1% 넘게 내린 때
  u 오르는 흐름  (위험이 아니면서) 값이 반년 새 1% 넘게 오른 때
  m 지켜보기     나머지

시험 방법: 자료가 발표되는 때(뉴질랜드는 자료 달 + 3개월, 한국은 + 1개월)에 신호를 받았다고 보고 그 뒤 12개월 변화를 센다. 미래 자료는 쓰지 않는다.
합격 기준은 결과를 보기 전에 정했다: 여러 시기(1980·90·2000·2010·2020년대)에서 같은 시기의 '신호 없이 본 평균'보다 나아야 한다.
2026-12-26 시험 결과 (뉴질랜드 85곳, 1981년~):
  - '금리가 오르면 내릴 위험'만으로는 불합격 — 전국 기준 17번 켜져 3번만 내렸다.
  - 거래 감소나 값 하락을 함께 보면 다섯 시기 모두 평균보다 덜 오르고 더 자주 내렸다. 금리 0.25·1%p, 거래 −5~−20%, 값 0~−2%로 바꿔도 방향은 같았지만
    금리 0.75%p에서는 2000·2010년대에 평균보다 나을 것이 없었다. 그래도 신호가 켜진 달의 절반 가까이는 1년 뒤 올랐다(전국 10번 중 내림 2번).
  - 값이 오르던 곳은 다섯 시기 모두 평균보다 더 자주 올랐다.
  여러 규칙을 시험해 고른 것이라 앞으로의 성적은 이보다 낮을 수 있다. 지역·달은 서로 겹쳐서(전국이 함께 움직임) 건수만큼 확실한 것이 아니다.
한국은 2020년부터의 자료뿐이라 오르내림을 한 번만 겪었다 → '참고 수준'. '오르는 흐름'은 한국에서 평균보다 나을 것이 없었다. 거래 건수 기록이 짧아 금리와 값만 본다.

달마다 나온 신호를 data/housing-signal-log.json 에 적어 두고, 1년 뒤 값이 발표되면 스스로 채점한다.
화면에는 '사고팔 때를 정해 주는 신호가 아니고 투자 조언이 아니다'를 함께 적는다.

    python scripts/housing_signal.py              # 금리를 새로 받고 신호 계산
    python scripts/housing_signal.py --offline    # 저장해 둔 금리로만
출력: web/public/data/housing-signal.json
"""
from __future__ import annotations

import csv
import io
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HIST = ROOT / "data" / "nz-hpi-history.json"             # nz_prices.py 가 새 엑셀이 나올 때마다 저장 (1980년부터의 지수·거래 건수)
RATES = ROOT / "data" / "rates-3m.json"
LOG = ROOT / "data" / "housing-signal-log.json"
SEOUL = ROOT / "web" / "public" / "data" / "seoul-housing.json"
OUT = ROOT / "web" / "public" / "data" / "housing-signal.json"
# 기준금리(OCR)는 1999년에 시작했고 그 전에는 없었다 → 처음부터 끝까지 한 가지로 볼 수 있는 은행 간 3개월 금리 (OECD 월간 금융시장 통계)
IR3_URL = ("https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0/"
           "NZL+KOR.M.IR3TIB.PA.....?startPeriod=1980-01&format=csvfilewithlabels")
IR3_PAGE = "https://www.oecd.org/en/data/indicators/short-term-interest-rates.html"

AHEAD = 12                     # 몇 달 뒤와 견주나
R_UP, V_DN, C_UP, C_DN = 0.5, -10.0, 1.0, -1.0
MOVE = 1.0                     # 1년 뒤 ±1% 안은 '제자리'
SHOW_FROM = "201501"           # 그래프에 싣는 첫 달 (nz-prices.json 과 같음)
SKIP = {"ta:aucklandcity"}     # 로컬보드 21곳과 겹치는 옛 오클랜드 시


def mi(ym: str) -> int:
    return int(ym[:4]) * 12 + int(ym[4:6]) - 1


def ym(i: int) -> str:
    return f"{i // 12}{i % 12 + 1:02d}"


# ── 자료 ─────────────────────────────────────────────────

def save_history(raw: dict, file: str) -> None:
    """nz_prices.read_rows() 결과에서 신호 계산에 쓸 것만 저장"""
    hp = {k: s for (k, q), s in raw["hpi"].items() if q == "all" and (k[:2] != "rg" or k == "rg:auckland")}
    first, last = min(min(s) for s in hp.values()), max(hp["nz"])
    ms = [ym(i) for i in range(mi(first), mi(last) + 1)]
    out = {"file": file, "first": first, "last": last,
           "ix": {k: [round(s[m], 1) if m in s else None for m in ms] for k, s in hp.items()},
           "used": {k: [raw["used"].get(k, {}).get(m) for m in ms] for k in hp}}
    HIST.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def parse_rates(text: str) -> dict[str, dict[str, float]]:
    """OECD CSV → {'NZL': {'198001': 13.2, …}, 'KOR': …}"""
    out: dict[str, dict[str, float]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        t = r.get("TIME_PERIOD") or ""
        try:
            out.setdefault(r.get("REF_AREA") or "", {})[t[:4] + t[5:7]] = round(float(r.get("OBS_VALUE") or ""), 2)
        except ValueError:
            continue
    return {k: dict(sorted(v.items())) for k, v in out.items()}


def load_rates(offline: bool) -> dict[str, dict[str, float]]:
    old = json.loads(RATES.read_text(encoding="utf-8")) if RATES.exists() else {}
    if offline:
        return old
    import httpx
    for k in range(3):
        try:
            r = httpx.get(IR3_URL, timeout=60, follow_redirects=True, headers={"User-Agent": "open-data-reader/1.0"})
            r.raise_for_status()
            new = parse_rates(r.text)
            if all(len(new.get(c, {})) > 100 and max(new[c]) >= max(old.get(c) or ["0"]) for c in ("NZL", "KOR")):
                RATES.write_text(json.dumps(new, separators=(",", ":")), encoding="utf-8")
                return new
            print("warn: 금리 자료가 비었거나 지난 자료보다 짧음 — 지난 자료 사용", file=sys.stderr)
            return old
        except httpx.HTTPError as e:
            print(f"warn: 금리를 받지 못함 ({type(e).__name__})", file=sys.stderr)
            time.sleep(15 * (k + 1))
    return old


# ── 신호 ─────────────────────────────────────────────────

class Market:
    """한 나라의 지역별 지수·거래와 금리. 달은 '연 × 12 + 월' 번호로 다룬다."""

    def __init__(self, first: str, ix: dict[str, list], used: dict[str, list] | None, rates: dict[str, float], lag: int, last: str | None = None):
        self.f, self.ix, self.used, self.lag = mi(first), ix, used or {}, lag
        self.rates = {mi(k): v for k, v in rates.items()}
        self.last = mi(last) if last else self.f + max(len(s) for s in ix.values()) - 1    # 마지막 자료 달

    def v(self, k: str, i: int) -> float | None:
        s = self.ix[k]
        return s[i - self.f] if 0 <= i - self.f < len(s) and i <= self.last else None

    def chg(self, k: str, a: int, b: int) -> float | None:
        x, y = self.v(k, a), self.v(k, b)
        return (y / x - 1) * 100 if x and y else None

    def rate(self, i: int) -> tuple[int, float, float] | None:
        """자료 달 i 의 신호가 나오는 때(i + lag)에 이미 아는 금리: (달, 금리, 여섯 달 전 금리)"""
        for m in (i + self.lag - 1, i + self.lag - 2):
            if m in self.rates and m - 6 in self.rates:
                return m, self.rates[m], self.rates[m - 6]
        return None

    def vol(self, k: str, i: int) -> float | None:
        """최근 6개월 거래(3개월 묶음 두 개)가 1년 전 같은 때보다 몇 % 많은가"""
        u = self.used.get(k)
        if not u:
            return None
        g = lambda j: u[j - self.f] if 0 <= j - self.f < len(u) else None   # noqa: E731
        q = [g(i), g(i - 3), g(i - 12), g(i - 15)]
        return ((q[0] + q[1]) / (q[2] + q[3]) - 1) * 100 if all(q) else None

    def state(self, k: str, i: int) -> str | None:
        c6 = self.chg(k, i - 6, i)
        if c6 is None:
            return None
        r, v = self.rate(i), self.vol(k, i)
        if r and r[1] - r[2] >= R_UP - 1e-9 and (c6 < C_DN or (v is not None and v < V_DN)):
            return "d"
        return "u" if c6 > C_UP else "m"

    def after(self, k: str, i: int) -> float | None:
        return self.chg(k, i + self.lag, i + self.lag + AHEAD)


def tally(xs: list[float]) -> list:
    """[건수, 1% 넘게 오름 %, 1% 넘게 내림 %, 평균 변화 %]"""
    n = len(xs)
    return [n, round(100 * sum(x > MOVE for x in xs) / n), round(100 * sum(x < -MOVE for x in xs) / n), round(sum(xs) / n, 1) + 0.0] if n else [0, None, None, None]


def backtest(m: Market, keys: list[str], eras: list[tuple[str, int, int]]) -> dict:
    rows = [(i, s, a) for k in keys for i in range(m.f, m.last + 1) if (s := m.state(k, i)) and (a := m.after(k, i)) is not None]
    pack = lambda rs: {"b": tally([a for _, _, a in rs]), **{c: tally([a for _, s, a in rs if s == c]) for c in "umd"}}   # noqa: E731
    return {"areas": len({k for k in keys if any(m.state(k, i) for i in range(m.f, m.last + 1))}), "all": pack(rows),
            "eras": [[n, pack([r for r in rows if a <= r[0] <= b])] for n, a, b in eras]}


def episodes(m: Market, k: str) -> list[dict]:
    """한 지역(전국)에서 '내릴 위험'이 켜진 때마다 [처음 신호가 나온 달, 마지막 달, 그 뒤 1년 변화]. 6달 안에 다시 켜지면 한 번으로 본다."""
    out: list[list[int]] = []
    for i in range(m.f, m.last + 1):
        if m.state(k, i) == "d":
            if out and i - out[-1][1] <= 6:
                out[-1][1] = i
            else:
                out.append([i, i])
    return [{"a": ym(a + m.lag), "b": ym(b + m.lag), "r": None if (x := m.after(k, a)) is None else round(x, 1) + 0.0} for a, b in out]


def now(m: Market, keys: list[str], since: str) -> dict:
    """지역마다 지금 신호와 까닭, 그리고 since 부터 달마다 (그달에 알 수 있던) 신호"""
    out = {}
    for k in keys:
        s = m.state(k, m.last) if k in m.ix else None
        if not s:
            continue
        c6, v = m.chg(k, m.last - 6, m.last), m.vol(k, m.last)
        out[k] = {"s": s, "c6": round(c6, 1) + 0.0, "v": None if v is None else round(v),
                  "h": "".join(m.state(k, t - m.lag) or "-" for t in range(mi(since), m.last + m.lag + 1))}
    return out


def rate_out(m: Market) -> dict | None:
    r = m.rate(m.last)
    return {"m": ym(r[0]), "v": r[1], "p": r[2]} if r else None


# ── 달마다 기록하고 1년 뒤 채점 ─────────────────────────────

def keep_log(log: list[dict], m: Market, cur: dict, today: str) -> list[dict]:
    p = ym(m.last)
    if cur and not any(e["p"] == p for e in log):
        log.append({"p": p, "on": today, "s": {k: x["s"] for k, x in cur.items()}})
    for e in log:
        i = mi(e["p"])
        if "r" not in e and i + m.lag + AHEAD <= m.last:
            res = {k: a for k in e["s"] if k in m.ix and k[:2] not in ("nz", "rg") and (a := m.after(k, i)) is not None}   # 전국·오클랜드 전체는 시군과 겹쳐서 세지 않음
            e["r"] = {"on": today, "b": tally(list(res.values())), **{c: tally([a for k, a in res.items() if e["s"][k] == c]) for c in "umd"}}
    return sorted(log, key=lambda e: e["p"])


def log_out(log: list[dict], lag: int) -> dict:
    """화면용: 몇 번 적었고 다음 채점은 언제인가, 채점한 결과"""
    wait = [e for e in log if "r" not in e]
    return {"n": len(log), "first": ym(mi(log[0]["p"]) + lag) if log else None,
            "next": ym(mi(wait[0]["p"]) + lag * 2 + AHEAD) if wait else None,
            "done": [{"at": ym(mi(e["p"]) + lag), **{c: e["r"][c] for c in "bumd"}} for e in log if "r" in e][-12:]}


# ── 실행 ─────────────────────────────────────────────────

NZ_ERAS = [("1981~89", "198101", "198912"), ("1990~99", "199001", "199912"), ("2000~09", "200001", "200912"), ("2010~19", "201001", "201912"), ("2020~", "202001", "209912")]


def nz_part(h: dict, rates: dict[str, float]) -> tuple[Market, dict]:
    m = Market(h["first"], h["ix"], h["used"], rates, lag=3)
    small = [k for k in h["ix"] if k[:2] in ("ta", "lb") and k not in SKIP]
    t = backtest(m, small, [(n, mi(a), mi(b)) for n, a, b in NZ_ERAS])
    end = max(i for i in range(m.f, m.last + 1) if m.after("nz", i) is not None)
    t["eras"][-1][0] = f"2020~{ym(end)[2:4]}"
    return m, {"period": ym(m.last), "rate": rate_out(m), "areas": now(m, ["nz", "rg:auckland", *small], SHOW_FROM), "test": {"from": "1981", **t, "ep": episodes(m, "nz"), "epb": backtest(m, ["nz"], [])["all"]["b"]}}


def kr_part(d: dict, rates: dict[str, float]) -> tuple[Market, dict]:
    P, last = d["price"], (date.fromisoformat(d["asof"]) - timedelta(days=50)).strftime("%Y%m")   # 계약 신고는 30일 안에 들어옴 → 그달 자료가 거의 다 모인 다음 달 20일쯤 넘어감
    m = Market(P["first"], {k: a["ix"] for k, a in P["areas"].items()}, None, rates, lag=1, last=last)
    t = backtest(m, list(m.ix), [])
    return m, {"period": last, "rate": rate_out(m), "areas": now(m, list(m.ix), P["first"]), "test": {"from": P["first"][:4], **t}}


def main() -> int:
    today = datetime.now(timezone.utc).date().isoformat()
    rates = load_rates("--offline" in sys.argv)
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    log = json.loads(LOG.read_text(encoding="utf-8")) if LOG.exists() else {}
    out = {"updated": today, "rule": {"r": R_UP, "v": V_DN, "up": C_UP, "dn": C_DN, "move": MOVE}, "rates": IR3_PAGE}
    parts = {"nz": (HIST, "NZL", nz_part, 3), "kr": (SEOUL, "KOR", kr_part, 1)}
    for c, (file, area, fn, lag) in parts.items():
        try:
            m, x = fn(json.loads(file.read_text(encoding="utf-8")), rates.get(area) or {})
            if not x["rate"] or not x["areas"]:
                raise ValueError("금리나 지역 자료가 비어 있음")
            log[c] = keep_log(log.get(c) or [], m, x["areas"], today)
            out[c] = {**x, "log": log_out(log[c], lag)}
            n = {s: sum(a["s"] == s for a in x["areas"].values()) for s in "umd"}
            print(f"{c}: {x['period']} · 오르는 흐름 {n['u']} · 지켜보기 {n['m']} · 내릴 위험 {n['d']} · 금리 {x['rate']} · 시험 {x['test']['all']}")
        except Exception as e:  # noqa: BLE001 — 한 나라가 안 돼도 다른 나라는 갱신
            print(f"warn: {c} 신호를 계산하지 못함 ({type(e).__name__}: {str(e)[:160]}) — 지난 값 유지", file=sys.stderr)
            if c in old:
                out[c] = old[c]
    if {k: v for k, v in out.items() if k != "updated"} == {k: v for k, v in old.items() if k != "updated"}:
        print("새 신호 없음")
        return 0
    LOG.write_text(json.dumps(log, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT.name}: {OUT.stat().st_size // 1024}KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
