"""선별 성적표: 선별 스냅샷(snapshot.py)으로 매일·지난 7일 선별 품질을 숫자로 본다. AI 를 쓰지 않는다.

하루 카드(day_card — 스냅샷을 저장할 때 계산해 스냅샷 안에 넣는다):
- ai_share      AI 가 채점한 후보 비율 (나머지는 규칙 대체). 선별 요청이 실패한 날이 바로 보인다
- weak          실린 기사 중 중요도 5 미만 (빈 칸을 약한 기사로 채운 흔적)
- incident_pct  뉴질랜드·오클랜드 지면의 사건사고 비율 / positive_pct·negative_pct 좋은·나쁜 소식 비율
- topics        뉴질랜드·오클랜드 지면이 다룬 생활 주제 수 (config assembly.topics 기준)
- left_out      뉴질랜드 후보 중 AI 중요도 8 이상인데 어느 탭에도 안 실린 기사 (같은 이슈로 합쳐진 기사는 제외)
- cut_pct       사전 선별(candidate_limit)에서 AI 가 보기도 전에 잘린 후보 비율
주간 요약(week)은 status.json 의 selection 으로 화면 '데이터 상태' 패널에 한 줄로 보인다.

  python scripts/scorecard.py            # 지난 7일 표
  python scripts/scorecard.py --days 14
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import ROOT, load_config

DAY_KEYS = ("date", "ai_share", "weak", "incident_pct", "positive_pct", "negative_pct", "topics", "left_out", "cut_pct", "rank_failed")


def _pct(n: float, d: float) -> int:
    return round(100 * n / d) if d else 0


def day_card(snap: dict, cfg: dict) -> dict:
    from rank import _kw_hits, reader_topics

    secs = cfg["sections"]
    rows: dict[str, dict] = {}
    for r in snap.get("candidates", []):
        rows.setdefault(r["id"], r)
    rank = snap.get("rank") or {}
    items = sum(int(v.get("items", 0)) for v in rank.values())
    ai = sum(int(v.get("ai", 0)) for v in rank.values())
    chosen = snap.get("chosen") or {}
    covered = set(snap.get("covered") or [i for ids in chosen.values() for i in ids])
    picked = [(k, rows[i]) for k, ids in chosen.items() for i in ids if i in rows]
    hidden = {k for k, s in secs.items() if s.get("hidden") or s.get("weather")}
    nz = [r for k, r in picked if secs.get(k, {}).get("region") == "nz" and k not in hidden]
    topics = reader_topics(cfg)
    hit = {name for r in nz for name, kws in topics if _kw_hits(f"{r.get('title', '')} {r.get('description', '')}", kws)}
    pre = (snap.get("funnel") or {}).get("preselect") or {}
    pool = sum(int(v.get("pool", 0)) for v in pre.values())
    kept = sum(int(v.get("kept", 0)) for v in pre.values())
    left = [r for r in rows.values() if secs.get(r.get("section"), {}).get("region") == "nz" and r.get("by") == "ai"
            and float(r.get("score") or 0) >= 8 and not r.get("junk") and r["id"] not in covered]
    left.sort(key=lambda r: -float(r.get("priority") or 0))
    return {
        "date": snap.get("date"),
        "rank_failed": bool(snap.get("rank_failed")),
        "candidates": items,
        "ai_share": _pct(ai, items),
        "chosen": len(picked),
        "weak": sum(1 for _, r in picked if float(r.get("score") or 0) < 5),
        "incident_pct": _pct(sum(1 for r in nz if r.get("kind") == "incident"), len(nz)),
        "positive_pct": _pct(sum(1 for r in nz if r.get("tone") == "positive"), len(nz)),
        "negative_pct": _pct(sum(1 for r in nz if r.get("tone") == "negative"), len(nz)),
        "topics": len(hit),
        "topics_total": len(topics),
        "left_out": len(left),
        "left_out_titles": [r.get("title", "")[:90] for r in left[:3]],
        "cut_pct": _pct(pool - kept, pool),
    }


def describe(c: dict) -> str:
    return (f"AI 채점 {c['ai_share']}% · 실린 {c['chosen']}건(5점 미만 {c['weak']}) · 사건사고 {c['incident_pct']}% · "
            f"좋은 소식 {c['positive_pct']}% · 생활 주제 {c['topics']}/{c['topics_total']} · 8점 이상 빠짐 {c['left_out']} · 사전 선별 컷 {c['cut_pct']}%")


def week(data_dir: Path | str, today: str, span: int = 7) -> dict:
    """지난 span 일 카드 요약 (스냅샷이 없는 날은 건너뜀)."""
    from snapshot import load, recent_days

    cards = []
    for d in recent_days(data_dir, today, span):
        snap = load(data_dir, d)
        if snap and isinstance(snap.get("card"), dict):
            cards.append(snap["card"])
    if not cards:
        return {}
    n = len(cards)
    avg = lambda k: round(sum(float(c.get(k) or 0) for c in cards) / n)  # noqa: E731
    return {
        "days": n,
        "ai_share": avg("ai_share"),
        "rule_days": sum(1 for c in cards if c.get("rank_failed")),
        "chosen": sum(int(c.get("chosen") or 0) for c in cards),
        "weak": sum(int(c.get("weak") or 0) for c in cards),
        "incident_pct": avg("incident_pct"),
        "positive_pct": avg("positive_pct"),
        "negative_pct": avg("negative_pct"),
        "topics": round(sum(float(c.get("topics") or 0) for c in cards) / n, 1),
        "topics_total": max(int(c.get("topics_total") or 0) for c in cards),
        "left_out": sum(int(c.get("left_out") or 0) for c in cards),
        "cut_pct": avg("cut_pct"),
        "by_day": [{k: c.get(k) for k in DAY_KEYS} for c in sorted(cards, key=lambda c: c.get("date") or "")],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="선별 성적표 (지난 N일)")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--today", help="기준 날짜 YYYY-MM-DD (기본: 가장 최근 스냅샷)")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    data_dir = ROOT / cfg["output"]["data_dir"]
    snaps = sorted((data_dir / "selection").glob("*.json.gz"))
    if not snaps:
        print("스냅샷이 아직 없습니다 (다음 정기 실행부터 쌓입니다).")
        return 0
    today = args.today or snaps[-1].name[:10]
    w = week(data_dir, today, args.days)
    if not w:
        print("기간 안에 스냅샷이 없습니다.")
        return 0
    print(json.dumps({k: v for k, v in w.items() if k != "by_day"}, ensure_ascii=False))
    print("date        AI%  weak  사건%  좋은%  나쁜%  주제  빠짐  컷%  규칙")
    for c in w["by_day"]:
        print(f"{c['date']}  {c['ai_share']:>3}  {c['weak']:>4}  {c['incident_pct']:>5}  {c['positive_pct']:>5}  {c['negative_pct']:>5}  "
              f"{c['topics']:>4}  {c['left_out']:>4}  {c['cut_pct']:>3}  {'예' if c['rank_failed'] else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
