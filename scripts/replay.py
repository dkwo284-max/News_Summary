"""재현 도구: 선별 스냅샷으로 지면 구성만 다시 돌려 본다 (AI 요청 없음, 브리핑 파일은 건드리지 않음).

가중치·규칙(config 의 scoring·assembly·slots·diversity)을 바꾼 뒤, 그날 실제 후보와 AI 점수 그대로 무엇이 달라지는지 비교한다.

  python scripts/replay.py                                   # 가장 최근 스냅샷, 현재 config
  python scripts/replay.py --date 2026-12-10
  python scripts/replay.py --set assembly.overlap_penalty=20 --set scoring.axes.relevance=8
  python scripts/replay.py --days 7                          # 지난 7일 전부 (성적표 비교만)
"""
from __future__ import annotations

import argparse
import copy
from collections import defaultdict
from datetime import datetime, timezone

import yaml

from common import ROOT, load_config


def override(cfg: dict, items: list[str]) -> dict:
    """'a.b.c=값' 목록을 config 에 덮어쓴다 (값은 YAML 로 해석: 20, true, [4, 6])."""
    cfg = copy.deepcopy(cfg)
    for it in items or []:
        path, _, raw = it.partition("=")
        if not path or not _:
            raise SystemExit(f"--set 형식: 키.경로=값 ({it})")
        node = cfg
        keys = path.strip().split(".")
        for k in keys[:-1]:
            node = node.setdefault(k, {})
        node[keys[-1]] = yaml.safe_load(raw)
    return cfg


def replay(snap: dict, cfg: dict) -> tuple[dict, dict]:
    """스냅샷 후보로 지면 구성 → ({섹션: [Article…]}, 성적표용 스냅샷 사본). 4축 가중치가 바뀌었을 수 있어 정렬 점수는 다시 계산."""
    import rank

    rank.STATS.clear()
    arts = [rank.from_snap(row) for row in snap.get("candidates", [])]
    for a in arts:
        if a.scored_by == "ai" and a.score:
            a.priority = rank.priority_of(a.score, a.axes, cfg)
        elif a.scored_by == "rules":
            a.priority = round(rank.RULES_FLOOR + rank.RULES_SLOPE * a.score, 1)
    by_section: dict[str, list] = defaultdict(list)
    for a in arts:
        by_section[a.section].append(a)
    rows = [rank.snap_row(a) for items in by_section.values() for a in items]
    chosen = rank.assemble(by_section, cfg, None, datetime.now(timezone.utc))
    out = {**snap, "candidates": rows, "chosen": rank.STATS.get("chosen", {}), "covered": rank.STATS.get("covered", [])}
    return chosen, out


def diff(snap: dict, chosen: dict, cfg: dict) -> list[str]:
    titles = {r["id"]: r.get("title", "") for r in snap.get("candidates", [])}
    lines = []
    before = snap.get("chosen") or {}
    for k, sec in cfg["sections"].items():
        if sec.get("pool") or k not in chosen:
            continue
        old, new = before.get(k, []), [a.id for a in chosen[k]]
        add, drop = [i for i in new if i not in old], [i for i in old if i not in new]
        mark = "=" if old == new else ("~" if not add and not drop else "*")
        lines.append(f"{mark} {k:<17} {len(old):>2} → {len(new):>2}")
        lines += [f"    + {titles.get(i, i)[:100]}" for i in add]
        lines += [f"    - {titles.get(i, i)[:100]}" for i in drop]
    return lines


def main(argv: list[str] | None = None) -> int:
    import scorecard
    import snapshot

    ap = argparse.ArgumentParser(description="선별 스냅샷으로 지면 구성 다시 돌려 보기 (AI 없음)")
    ap.add_argument("--config", default=str(ROOT / "config.yaml"))
    ap.add_argument("--date", help="YYYY-MM-DD (기본: 가장 최근 스냅샷)")
    ap.add_argument("--days", type=int, default=0, help="지난 N일 전부 비교 (성적표만)")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="config 덮어쓰기 (여러 번 가능)")
    args = ap.parse_args(argv)
    base = load_config(args.config)
    cfg = override(base, args.set)
    data_dir = ROOT / base["output"]["data_dir"]
    snaps = sorted((data_dir / "selection").glob("*.json.gz"))
    if not snaps:
        print("스냅샷이 아직 없습니다 (다음 정기 실행부터 web/public/data/selection/ 에 쌓입니다).")
        return 0
    days = [p.name[:10] for p in snaps][-args.days:] if args.days else [args.date or snaps[-1].name[:10]]
    for day in days:
        snap = snapshot.load(data_dir, day)
        if not snap:
            print(f"{day}: 스냅샷 없음")
            continue
        chosen, out = replay(snap, cfg)
        before = scorecard.day_card(snap, base)
        after = scorecard.day_card(out, cfg)
        print(f"── {day}{' (AI 선별 실패일: 규칙 점수)' if snap.get('rank_failed') else ''}")
        print(f"  저장된 구성: {scorecard.describe(before)}")
        print(f"  다시 구성:   {scorecard.describe(after)}")
        if not args.days:
            print("\n".join(diff(snap, chosen, cfg)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
