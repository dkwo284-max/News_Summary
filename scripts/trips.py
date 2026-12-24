"""계절 여행지의 달별 기후 평균 → web/public/data/trips-climate.json

- 여행지 목록과 글(왜 이때·주의·출처)은 사람이 적는 파일 web/public/data/trips.json 에 있고, 이 스크립트는 고치지 않는다.
- 기후: Open-Meteo 과거 날씨(ERA5 계열 재분석, 무료·키 없음)에서 최근 10년의 하루 값을 받아 달마다 평균을 낸다.
  격자 자료라 산·피오르드의 비는 실제 관측보다 적게 나올 수 있다(화면에도 그렇게 적는다).
- 평균은 거의 바뀌지 않아 1년에 한 번만 돈다(.github/workflows/trips.yml). 새 여행지를 넣으면 그 곳만 받는다. AI 를 쓰지 않는다.

  python scripts/trips.py            # 빠진 곳·오래된 곳만
  python scripts/trips.py --force    # 전부 다시
  python scripts/trips.py --check    # trips.json 내용만 검사(인터넷 없음)
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "web" / "public" / "data"
SRC, OUT = DATA / "trips.json", DATA / "trips-climate.json"
API = "https://archive-api.open-meteo.com/v1/archive"
YEARS = 10
DAILY = "temperature_2m_max,temperature_2m_min,precipitation_sum"
BUDGET = 28 * 60   # 초. Actions 제한(40분) 안에서 끝내고, 못 받은 곳은 다음 실행이 이어받는다
WET_MM = 1.0   # 비 온 날: 하루 1mm 이상 (기상청들이 쓰는 기준)
THEMES = {"beach", "walk", "wildlife", "flower", "star", "snow", "spa", "cruise", "city", "food"}
BY = {"car", "fly", "boat"}
ART = DATA.parent.parent / "src" / "trip-art.ts"   # 그림 이름(scene)은 이 파일의 SCENES 에 있어야 한다


def monthly(daily: dict) -> dict:
    """하루 값 → 달별 평균. hi/lo 는 그 달 하루 최고·최저 기온의 평균, mm 는 한 달 비의 양, wet 은 비 온 날 수(둘 다 연도별 합의 평균)."""
    hi: dict[int, list[float]] = {m: [] for m in range(1, 13)}
    lo: dict[int, list[float]] = {m: [] for m in range(1, 13)}
    mm: dict[tuple[int, int], float] = {}
    wet: dict[tuple[int, int], int] = {}
    n: dict[tuple[int, int], int] = {}
    for d, a, b, p in zip(daily["time"], daily["temperature_2m_max"], daily["temperature_2m_min"], daily["precipitation_sum"]):
        y, m = int(d[:4]), int(d[5:7])
        if a is not None:
            hi[m].append(a)
        if b is not None:
            lo[m].append(b)
        if p is not None:
            k = (y, m)
            mm[k] = mm.get(k, 0.0) + p
            wet[k] = wet.get(k, 0) + (p >= WET_MM)
            n[k] = n.get(k, 0) + 1
    out: dict[str, list] = {"hi": [], "lo": [], "mm": [], "wet": []}
    for m in range(1, 13):
        full = [k for k in mm if k[1] == m and n[k] >= 27]   # 며칠 빠진 달은 합계에서 뺀다
        if not hi[m] or not lo[m] or not full:
            raise ValueError(f"{m}월 값이 없어요")
        out["hi"].append(round(sum(hi[m]) / len(hi[m]), 1))
        out["lo"].append(round(sum(lo[m]) / len(lo[m]), 1))
        out["mm"].append(round(sum(mm[k] for k in full) / len(full)))
        out["wet"].append(round(sum(wet[k] for k in full) / len(full)))
    return out


def fetch(client, ll: list[float], y0: int, y1: int) -> dict:
    """한 곳의 하루 값. 무료 한도(1분 600회 환산)에 걸리면 1분 쉬고 다시."""
    q = {"latitude": ll[0], "longitude": ll[1], "start_date": f"{y0}-01-01", "end_date": f"{y1}-12-31", "daily": DAILY, "timezone": "Pacific/Auckland"}
    for i in range(5):
        r = client.get(API, params=q)
        if r.status_code == 429 or r.status_code >= 500:
            print(f"  {r.status_code} — 65초 쉬고 다시 ({i + 1}/5)", flush=True)
            time.sleep(65)
            continue
        r.raise_for_status()
        return r.json()["daily"]
    raise RuntimeError("Open-Meteo 가 계속 바쁘다고 해요")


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
    y0 = y1 - YEARS + 1
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    had, had_y = old.get("places") or {}, (old.get("years") or [0, 0])[1]
    places: dict[str, dict] = {}
    failed: list[str] = []
    t0, busy = time.monotonic(), 0

    def save() -> None:
        """한 곳 받을 때마다 저장한다. 도중에 멈춰도 받은 곳은 남고, 다음 실행은 빠진 곳만 받는다."""
        out = {"years": [y0, y1], "wet_mm": WET_MM, "source": "Open-Meteo 과거 날씨(ERA5 재분석, CC BY 4.0)", "checked": date.today().isoformat(),
               "places": {p["id"]: places[p["id"]] for p in doc["places"] if p["id"] in places}}
        OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")

    todo = []
    for p in doc["places"]:   # 지난 값부터 깔아 둔다. 다른 해까지의 값이면 y(마지막 해)를 붙여 다음 실행이 다시 받게 한다
        keep = had.get(p["id"])
        if keep and keep.get("ll") == p["ll"]:
            y = keep.get("y", had_y)
            places[p["id"]] = {k: v for k, v in keep.items() if k != "y"} | ({} if y == y1 else {"y": y})
            if y == y1 and "--force" not in sys.argv:
                continue
        todo.append(p)
    with httpx.Client(timeout=120, headers={"User-Agent": "daily-brief/1.0"}) as c:
        for i, p in enumerate(todo):
            if busy >= 2 or time.monotonic() - t0 > BUDGET:   # 계속 바쁘거나 시간이 다 되면 나머지는 다음 실행에
                failed += [x["id"] for x in todo[i:]]
                print("여기서 멈춤 — 나머지는 다음 실행에:", *[x["id"] for x in todo[i:]], flush=True)
                break
            try:
                places[p["id"]] = {"ll": p["ll"], **monthly(fetch(c, p["ll"], y0, y1))}
                print("✓", p["id"], places[p["id"]]["hi"], places[p["id"]]["wet"], flush=True)
                busy = 0
                save()
            except Exception as e:   # 한 곳이 안 되면 지난 값을 두고 다음 곳으로
                print("✗", p["id"], e, flush=True)
                failed.append(p["id"])
                busy += 1
            if i < len(todo) - 1:
                time.sleep(12)
    if not places:
        return 1
    save()
    print(f"{len(places)}곳 저장 ({y0}~{y1})", "못 받은 곳:" if failed else "", *failed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
