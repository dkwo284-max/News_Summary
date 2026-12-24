"""최근 14일 가벼운 기사 목록(recent.json): 매일 브리핑 뒤에 규칙으로 만든다 (AI 요청 0회).

앱을 처음 열 때 14일치 브리핑 전체(약 950KB)를 받던 것을 이 파일 하나(약 70KB)로 줄인다.
새 소식 판단·지난 방문 이후 소식·이민 트래커·환율 추이·생활비 비교에 쓰는 항목만 남긴다 (모양은 브리핑과 같아서 화면 코드가 그대로 읽는다).
- 영어 제목·원문 제목은 이민 기사와 최근 3일(오늘은 브리핑 전체를 따로 받으므로 어제부터)만 — 새 소식 판단과 영어 화면에 쓴다
- 기사 링크는 이민 기사와 지난 한 주의 날마다 중요한 기사 8건만 — '지난 방문 이후' 목록에서 바로 열 수 있게
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from common import outlet_name

DAYS = 14
TOP_DAYS = 7       # 이 기간에는 날마다 중요한 기사 TOP_N 건의 링크·영어 제목도 남긴다
TOP_N = 8
IMM = "nz_immigration"


def top_ids(b: dict, n: int = TOP_N) -> set[str]:
    """그날 중요한 기사 n건 (화면의 '오늘 핵심'과 같은 점수: 중요도 ×10 + 영향 높음 18·보통 6). 이어 온 기사는 뺀다"""
    seen: dict[str, float] = {}
    for s in b.get("sections", {}).values():
        for it in s.get("items", []):
            if not it.get("carried_from"):
                seen[it["id"]] = it.get("importance", 0) * 10 + {"high": 18, "medium": 6}.get((it.get("impact") or {}).get("level"), 0)
    return set(sorted(seen, key=lambda i: -seen[i])[:n])


def light_item(it: dict, key: str, age: int, top: bool = False) -> dict:
    imm = key == IMM
    names = imm or 1 <= age <= 3
    out = {"id": it["id"], "title_ko": it["title_ko"], "importance": it.get("importance", 0)}
    if (names or top) and it.get("title_en"):
        out["title_en"] = it["title_en"]
    if (it.get("impact") or {}).get("level"):
        out["impact"] = {"level": it["impact"]["level"]}
    if it.get("carried_from"):
        out["carried_from"] = it["carried_from"]
    src = (it.get("sources") or [{}])[0]
    out["sources"] = [{"name": outlet_name(src.get("name", "")), "url": src.get("url", "") if imm or top else ""}]
    if names and it.get("original_title"):
        out["original_title"] = it["original_title"]
    if imm:
        out["tags"] = it.get("tags", [])
        out.update({k: it[k] for k in ("figure", "published_at") if it.get(k)})
    return out


def light_brief(b: dict, age: int) -> dict:
    ex = b.get("extras") or {}
    fuel = ((ex.get("living_costs") or {}).get("fuel") or {}).get("petrol91")
    top = top_ids(b) if 1 <= age <= TOP_DAYS else set()
    return {
        "date": b["date"],
        "sections": {k: {"label": s.get("label", ""), "items": [light_item(i, k, age, i["id"] in top) for i in s.get("items", [])]} for k, s in b.get("sections", {}).items()},
        "extras": {"nzd_krw": ex.get("nzd_krw"), **({"living_costs": {"fuel": {"petrol91": fuel}}} if fuel else {})},
    }


def build_series(data_dir: Path, today: date, days: int = 31) -> dict:
    """홈의 접힌 카드에 그리는 한 달 추이: 환율·휘발유 91 [[날짜, 값], …] (오래된 순)"""
    out: dict[str, list] = {"nzd_krw": [], "petrol91": []}
    for age in range(days - 1, -1, -1):
        d = (today - timedelta(days=age)).isoformat()
        try:
            ex = json.loads((Path(data_dir) / f"{d}.json").read_text(encoding="utf-8")).get("extras") or {}
        except Exception:  # noqa: BLE001
            continue
        if isinstance(ex.get("nzd_krw"), (int, float)):
            out["nzd_krw"].append([d, ex["nzd_krw"]])
        p = (((ex.get("living_costs") or {}).get("fuel") or {}).get("petrol91") or {}).get("nzd_per_l")
        if isinstance(p, (int, float)):
            out["petrol91"].append([d, p])
    return out


def build_recent(data_dir: Path, today: date, days: int = DAYS) -> dict | None:
    out = []
    for age in range(days):
        try:
            b = json.loads((Path(data_dir) / f"{(today - timedelta(days=age)).isoformat()}.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — 빠진 날은 건너뛴다
            continue
        out.append(light_brief(b, age))
    return {"updated": today.isoformat(), "briefs": out, "series": build_series(data_dir, today)} if out else None


def write_recent(data_dir: Path, today: date) -> None:
    r = build_recent(data_dir, today)
    if r:
        (Path(data_dir) / "recent.json").write_text(json.dumps(r, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    import gzip

    root = Path(__file__).resolve().parent.parent / "web" / "public" / "data"
    write_recent(root, date.fromisoformat(json.loads((root / "latest.json").read_text(encoding="utf-8"))["date"]))
    body = (root / "recent.json").read_bytes()
    print(f"recent.json: {len(body) // 1024}KB (gzip {len(gzip.compress(body, 6)) // 1024}KB)")
