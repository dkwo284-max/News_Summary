"""계절 여행지의 달별 평균 날씨 → web/public/data/trips-climate.json

- 여행지 목록과 글(왜 이때·주의·출처)은 사람이 적는 파일 web/public/data/trips.json 에 있고, 이 스크립트는 고치지 않는다.
- 비 온 날과 기온은 가까운 관측소의 최근 20년 하루 기록(NOAA GSOD, 무료·키 없음. 기록이 짧은 곳은 있는 만큼)에서 센다. 어느 관측소를 쓸지는 trips.json 의
  "rain"(비 온 날)·"temp"(기온) 번호가 정한다. 관측소를 새로 쓰려면 아래 STATIONS 에 이름을 적는다.
- "temp" 가 없는 곳(산처럼 관측소와 높이가 다른 곳)의 기온만 Open-Meteo 과거 날씨(ERA5 재분석)로 계산한다.
  ERA5 의 '비 온 날'은 쓰지 않는다: 2016~2025년을 관측소가 있는 19곳과 비교하니 가운데값이 34% 많았다(퀸스타운 153일, 관측 93일).
- 평균은 거의 바뀌지 않아 1년에 한 번만 돈다(.github/workflows/trips.yml). AI 를 쓰지 않는다.

  python scripts/trips.py            # 관측소는 다시 세고, ERA5 는 빠진 곳·지난해까지인 곳만
  python scripts/trips.py --force    # ERA5 도 전부 다시
  python scripts/trips.py --check    # trips.json 내용만 검사(인터넷 없음)
"""
from __future__ import annotations

import csv
import io
import json
import math
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from statistics import median

DATA = Path(__file__).resolve().parent.parent / "web" / "public" / "data"
SRC, OUT = DATA / "trips.json", DATA / "trips-climate.json"
GSOD = "https://noaa-gsod-pds.s3.amazonaws.com/{y}/{s}099999.csv"      # 미국 해양대기청의 세계 관측소 하루 기록
ERA5 = "https://archive-api.open-meteo.com/v1/archive"
YEARS, ERA_YEARS = 20, 10
WET_MM, WET_IN = 1.0, 0.04   # 비 온 날: 하루 1mm 이상 (기상청들이 쓰는 기준). GSOD 는 인치를 소수 둘째 자리까지 적는다
MIN_DAYS = 90                # 달마다 쓸 수 있는 날이 이보다 적은 관측소는 쓰지 않는다(약 3년 치)
MDAYS = (31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
STATIONS = {   # GSOD 관측소 번호: 화면에 쓰는 이름(한글, 영어)
    "93004": ("케이프 레잉가", "Cape Reinga"), "93021": ("케리케리 공항", "Kerikeri Airport"), "93057": ("황가레이 공항", "Whangārei Airport"),
    "93110": ("오클랜드 공항", "Auckland Airport"), "93129": ("휘티앙가 비행장", "Whitianga Aerodrome"), "93173": ("해밀턴 공항", "Hamilton Airport"),
    "93201": ("타하로아", "Port Taharoa"), "93245": ("타우포 공항", "Taupō Airport"), "93309": ("뉴플리머스 공항", "New Plymouth Airport"),
    "93339": ("와이오루", "Waiouru"), "93373": ("네이피어 공항", "Napier Airport"), "93439": ("웰링턴 공항", "Wellington Airport"),
    "93546": ("넬슨 공항", "Nelson Airport"), "93614": ("호키티카 공항", "Hokitika Airport"), "93678": ("카이코우라", "Kaikōura"),
    "93721": ("밀포드 사운드", "Milford Sound"), "93738": ("마운트쿡 비행장", "Mount Cook Aerodrome"), "93747": ("오마라마", "Tara Hills (Omarama)"),
    "93781": ("크라이스트처치 공항", "Christchurch Airport"), "93792": ("르본스 베이", "Le Bons Bay"), "93796": ("오아마루 공항", "Oamaru Airport"),
    "93800": ("세크리터리섬", "Secretary Island"), "93831": ("퀸스타운 공항", "Queenstown Airport"), "93891": ("더니든 공항", "Dunedin Airport"),
    "93909": ("사우스웨스트곶", "South West Cape"),
}
THEMES = {"beach", "walk", "wildlife", "flower", "star", "snow", "spa", "cruise", "city", "food"}
BY = {"car", "fly", "boat"}
ART = DATA.parent.parent / "src" / "trip-art.ts"   # 그림 이름(scene)은 이 파일의 SCENES 에 있어야 한다


def mean(box: list[list[float]]) -> list[float]:
    return [round(sum(x) / len(x), 1) for x in box]


def station(rows: list[dict]) -> dict:
    """관측소의 하루 기록(°F·인치) → 달별 평균 최고·최저 기온과 비 온 날 수.
    비는 24시간 합계가 다 있는 날(표시 D·F·G)만 세고, 그 비율로 한 달 치를 낸다. 몇 시간 치만 있는 날(A·B·C·E·H·I)은 뺀다.
    비 온 날이 다른 해의 60% 아래거나 170% 위인 해는 우량계 고장으로 보고 뺀다(세크리터리섬 2022년은 1년에 26일로 적혀 있다)."""
    hi: list[list[float]] = [[] for _ in range(12)]
    lo: list[list[float]] = [[] for _ in range(12)]
    rain: dict[int, list[tuple[int, bool]]] = {}   # 해 → (달, 비 온 날인지)
    for r in rows:
        m = int(r["DATE"][5:7]) - 1
        for box, k in ((hi, "MAX"), (lo, "MIN")):
            if (v := float(r[k])) < 9000:   # 9999.9 = 값 없음
                box[m].append((v - 32) / 1.8)
        if (p := float(r["PRCP"])) < 99 and r["PRCP_ATTRIBUTES"].strip() in ("D", "F", "G"):   # 99.99 = 값 없음
            rain.setdefault(int(r["DATE"][:4]), []).append((m, p >= WET_IN))
    share = {y: sum(w for _, w in v) / len(v) for y, v in rain.items() if len(v) >= 180}
    if not share:
        raise ValueError("관측이 모자라요(반년 넘게 잰 해가 없음)")
    mid = median(share.values())
    good = [y for y, x in share.items() if 0.6 * mid <= x <= 1.7 * mid]
    days, wet = [0] * 12, [0] * 12
    for y, v in rain.items():
        if y in good or y not in share:
            for m, w in v:
                days[m] += 1
                wet[m] += w
    if min(min(days), *map(len, hi), *map(len, lo)) < MIN_DAYS:
        raise ValueError(f"관측이 모자라요(가장 적은 달 {min(days)}일)")
    return {"ll": [round(float(rows[-1][k]), 3) for k in ("LATITUDE", "LONGITUDE")], "years": [min(good), max(good)],
            "hi": mean(hi), "lo": mean(lo), "wet": [round(w / d * n) for w, d, n in zip(wet, days, MDAYS)]}


def monthly(daily: dict) -> dict:
    """ERA5 하루 값 → 달별 평균 최고·최저 기온"""
    out = {}
    for name, k in (("hi", "temperature_2m_max"), ("lo", "temperature_2m_min")):
        box: list[list[float]] = [[] for _ in range(12)]
        for d, v in zip(daily["time"], daily[k]):
            if v is not None:
                box[int(d[5:7]) - 1].append(v)
        if not all(box):
            raise ValueError("값이 없는 달이 있어요")
        out[name] = mean(box)
    return out


def get(client, url: str, **kw):
    """접속이 끊기면 5초, 바쁘다고 하면(429·5xx) 65초 쉬고 다시. 다섯 번까지"""
    import httpx
    for i in range(5):
        try:
            r = client.get(url, **kw)
        except httpx.TransportError as e:
            why, nap = type(e).__name__, 5
        else:
            if r.status_code != 429 and r.status_code < 500:
                return r
            why, nap = str(r.status_code), 65
        print(f"  {why} — {nap}초 쉬고 다시 ({i + 1}/5)", flush=True)
        time.sleep(nap)
    raise RuntimeError(f"{url.split('/')[2]} 이(가) 계속 안 돼요")


def gsod(client, sid: str, y0: int, y1: int) -> list[dict]:
    rows: list[dict] = []
    for y in range(y0, y1 + 1):
        r = get(client, GSOD.format(y=y, s=sid))
        if r.status_code != 404:   # 404 = 그해 기록이 없음
            r.raise_for_status()
            rows += csv.DictReader(io.StringIO(r.text))
    return rows


def era5(client, ll: list[float], y0: int, y1: int) -> dict:
    r = get(client, ERA5, params={"latitude": ll[0], "longitude": ll[1], "start_date": f"{y0}-01-01", "end_date": f"{y1}-12-31",
                                  "daily": "temperature_2m_max,temperature_2m_min", "timezone": "Pacific/Auckland"})
    r.raise_for_status()
    return monthly(r.json()["daily"])


def km(a: list[float], b: list[float]) -> int:
    (x, y), (u, v) = (map(math.radians, p) for p in (a, b))
    return round(12742 * math.asin(math.sqrt(math.sin((u - x) / 2) ** 2 + math.cos(x) * math.cos(u) * math.sin((v - y) / 2) ** 2)))


def scenes() -> set[str]:
    return set(re.findall(r"^  (\w+): \(", ART.read_text(encoding="utf-8"), re.M))


def check(doc: dict) -> list[str]:
    """trips.json 이 화면에서 쓰는 모양인지. 문제를 문장으로 돌려준다(없으면 빈 목록)."""
    bad: list[str] = []
    art = scenes()
    ids = [p["id"] for p in doc["places"]]
    if len(set(ids)) != len(ids):
        bad.append("같은 id 가 두 번 있어요")
    iso = re.compile(r"\d{4}-\d{2}-\d{2}")
    for p in doc["places"]:
        w = p["id"]
        if not re.fullmatch(r"[0-3]{12}", p["m"]):
            bad.append(f"{w}: m 은 1~12월 점수 12자리(0~3)")
            continue   # 아래 검사는 12자리일 때만 뜻이 있다
        if p["island"] not in ("N", "S") or p["lab"] not in ("L", "R") or p["stay"] not in (0, 1, 2, 3) or p["kids"] not in (0, 1, 2):
            bad.append(f"{w}: island·lab·stay·kids 값")
        go, then = p["go"], p["go"].get("then", {"by": "car", "min": 1})
        if go["by"] not in BY or not go["min"] > 0 or not (then.get("km", 0) > 0 or (then.get("by") in BY and then.get("min", 0) > 0)):
            bad.append(f"{w}: go 값")
        if not (-47.5 < p["ll"][0] < -34 and 166 < p["ll"][1] < 179):
            bad.append(f"{w}: 좌표가 뉴질랜드 밖")
        if not {p[k] for k in ("rain", "temp") if k in p} <= set(STATIONS) or ("temp" in p and p.get("rain") != p["temp"]):
            bad.append(f"{w}: 관측소 번호(rain·temp)")
        if not set(p["themes"]) <= THEMES or not p["themes"]:
            bad.append(f"{w}: themes")
        if p["scene"] not in art:
            bad.append(f"{w}: scene {p['scene']}")
        for k in ("why", "warn"):
            for x in p.get(k, []):
                if not x["m"] or not all(1 <= m <= 12 for m in x["m"]):
                    bad.append(f"{w}: {k} 의 달")
        covered = {m for x in p["why"] for m in x["m"]}
        for m in range(1, 13):
            if p["m"][m - 1] == "3" and m not in covered:
                bad.append(f"{w}: {m}월이 3점인데 이유(why)가 없어요")
            if p["m"][m - 1] == "0" and m not in {n for x in p.get("warn", []) for n in x["m"]}:
                bad.append(f"{w}: {m}월이 0점인데 까닭(warn)이 없어요")
        if not p["src"]:
            bad.append(f"{w}: 출처가 없어요")
        for s in p["src"]:
            if not s["u"].startswith("https://"):
                bad.append(f"{w}: 출처 주소 {s['u']}")
            if re.search("[가-힣]", s["n"]):
                bad.append(f"{w}: 한글 출처 이름 {s['n']} (영어 화면에도 그대로 나와요)")
    for m in range(1, 13):
        picks = doc["picks"][str(m)]
        for x in picks:
            if x not in ids:
                bad.append(f"{m}월 추천에 없는 곳 {x}")
                continue
            p = next(q for q in doc["places"] if q["id"] == x)
            if p["m"][m - 1:m] != "3":
                bad.append(f"{m}월 추천 {x} 의 점수가 3이 아니에요")
        if not any(next(q for q in doc["places"] if q["id"] == x)["go"]["by"] != "fly" for x in picks if x in ids):
            bad.append(f"{m}월 추천에 비행기 없이 가는 곳이 없어요")
        if doc["months"][str(m)]["pic"] in picks or doc["months"][str(m)]["pic"] not in ids:
            bad.append(f"{m}월 소개 그림(pic)은 추천 네 곳이 아닌 다른 곳이어야 해요")
    for e in doc["events"]:
        if not iso.fullmatch(e["from"]) or not iso.fullmatch(e["to"]) or e["to"] < e["from"]:
            bad.append(f"행사 날짜 {e['title']}")
        if e["place"] not in ids or not e["u"].startswith("https://"):
            bad.append(f"행사 장소·출처 {e['title']}")
    bad += [f"영어가 없어요: {x}" for x in untranslated(doc)]
    return bad


def untranslated(o, at: str = "") -> list[str]:
    """화면에 나오는 한글 문장에는 영어 짝(xxx_en)이 있어야 한다. 출처 이름(src)은 두 화면에 똑같이 보여 준다."""
    if isinstance(o, list):
        return [x for i, v in enumerate(o) for x in untranslated(v, f"{at}[{v.get('id', i) if isinstance(v, dict) else i}]")]
    if not isinstance(o, dict):
        return []
    out = []
    for k, v in o.items():
        if k in ("src", "maps", "orig") or k.endswith("_en"):
            continue
        if re.search("[가-힣]", v if isinstance(v, str) else " ".join(v) if isinstance(v, list) and all(isinstance(x, str) for x in v) else ""):
            en = o.get(k + "_en")
            if not en or re.search("[가-힣]", str(en)) or (isinstance(v, list) and len(v) != len(en)):
                out.append(f"{at}.{k}")
        else:
            out += untranslated(v, f"{at}.{k}")
    return out


def main() -> int:
    doc = json.loads(SRC.read_text(encoding="utf-8"))
    bad = check(doc)
    for b in bad:
        print("✗", b)
    if bad:
        return 1
    if "--check" in sys.argv:
        print(f"여행지 {len(doc['places'])}곳 · 행사 {len(doc['events'])}개, 문제 없음")
        return 0
    import httpx
    y1 = date.today().year - 1
    y0 = y1 - ERA_YEARS + 1
    had = json.loads(OUT.read_text(encoding="utf-8")).get("places", {}) if OUT.exists() else {}
    with httpx.Client(timeout=httpx.Timeout(60, connect=15), headers={"User-Agent": "open-data-reader/1.0"}) as c:
        ids = sorted({p["rain"] for p in doc["places"] if "rain" in p})
        with ThreadPoolExecutor(8) as ex:   # 관측소 기록을 못 받으면 여기서 실패로 끝나고 지난 파일이 그대로 남는다
            obs = dict(zip(ids, ex.map(lambda s: station(gsod(c, s, y1 - YEARS + 1, y1)), ids)))
        places: dict[str, dict] = {}
        todo = []
        for p in doc["places"]:
            w = places[p["id"]] = {"ll": p["ll"]}
            if "rain" in p:
                w |= {"rain": p["rain"], "km": km(p["ll"], obs[p["rain"]]["ll"]), "wet": obs[p["rain"]]["wet"]}
            if "temp" in p:
                w |= {k: obs[p["temp"]][k] for k in ("hi", "lo")}
                continue
            old = had.get(p["id"], {})
            if "era" in old and old["ll"] == p["ll"]:   # era = ERA5 평균의 마지막 해
                w |= {k: old[k] for k in ("era", "hi", "lo")}
            if w.get("era") != y1 or "--force" in sys.argv:
                todo.append((p, w))

        def save() -> None:
            out = {"years": [y0, y1], "source": "NOAA GSOD(관측소) · Open-Meteo ERA5(era 가 있는 곳의 기온, CC BY 4.0)", "checked": date.today().isoformat(),
                   "stations": {s: {"n": STATIONS[s][0], "n_en": STATIONS[s][1], "years": obs[s]["years"]} for s in ids},
                   "places": {i: w for i, w in places.items() if "hi" in w}}
            OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

        save()
        print(f"관측소 {len(ids)}곳, ERA5 로 받을 곳 {len(todo)}곳: {' '.join(p['id'] for p, _ in todo)}", flush=True)
        failed = []
        for i, (p, w) in enumerate(todo):   # 받을 때마다 저장한다. 안 된 곳은 지난 값을 두고 다음 실행이 다시 받는다
            if i:
                time.sleep(12)   # 무료 한도(1분 600회 환산)
            try:
                w |= {"era": y1, **era5(c, p["ll"], y0, y1)}
                save()
                print("✓", p["id"], w["hi"], w["lo"], flush=True)
            except Exception as e:
                print("✗", p["id"], e, flush=True)
                failed.append(p["id"])
    if failed:
        print("못 받은 곳:", *failed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
