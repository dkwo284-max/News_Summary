"""재선별: AI 선별이 실패해 규칙으로 기사를 고른 날, 저장해 둔 후보(선별 스냅샷)를 AI 로 다시 채점해 지면을 다시 짠다.

- 뉴스를 다시 모으지 않는다: 스냅샷의 후보(원문 제목·설명·출처)를 그대로 다시 채점한다.
- 실패했던 지역(뉴질랜드·한국)만 다시 채점한다 (지역당 AI 1회). 다시 채점한 점수는 스냅샷에 저장해 두므로
  다음 시도에서는 채점을 되풀이하지 않고 남은 요약만 한다.
- 기사 구성이 바뀐 탭 묶음(llm.summary_groups)만 다시 요약한다 (묶음당 AI 1회, 오클랜드 → 뉴질랜드 → 이민 → 한국 순).
  요청 몫이 모자라거나 요약이 실패한 묶음은 원래 지면을 그대로 둔다 → 브리핑이 나빠지지 않는다.
  구성은 같고 순서·점수만 바뀐 탭은 AI 없이 순서·중요도·'고른 이유'만 고친다.
- 다시 채점도 실패하면 아무것도 바꾸지 않는다. 하루 최대 MAX_TRIES 번 (meta.rank_retries).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

import snapshot
from common import log

MAX_TRIES = 2


def wanted(brief: dict, data_dir) -> bool:
    """오늘 브리핑이 규칙 선별로 나갔고, 재선별 횟수가 남았고, 스냅샷이 있으면 True."""
    m = brief.get("meta") or {}
    return (bool(m.get("rank_fallback")) and int(m.get("rank_retries", 0)) < MAX_TRIES
            and bool(brief.get("date")) and snapshot.path_for(data_dir, brief["date"]).exists())


def _refresh(it: dict, a) -> None:
    """요약은 그대로 두고 채점 결과(중요도·레이더·논조·4축·고른 이유)만 바꾼다."""
    from summarize import pick_reason

    it["importance"] = int(max(1, min(10, round(a.score or 1))))
    if a.radar_score:
        it["radar"] = int(a.radar_score)
    else:
        it.pop("radar", None)
    if a.tone in ("positive", "neutral", "negative"):
        it["tone"] = a.tone
    if len(a.axes or []) == 4:
        it["axes"] = [int(x) for x in a.axes]
    pk, pe = pick_reason(a)
    if pk:
        it["pick"], it["pick_en"] = pk, pe
    else:
        it.pop("pick", None)
        it.pop("pick_en", None)


def rerank(brief: dict, cfg: dict, llm, data_dir, now: datetime | None = None, fetch_bodies: bool = True) -> dict:
    """brief 를 제자리에서 고친다. 돌려주는 것: {rescored: [지역…], sections: [다시 요약한 섹션…], reordered: [...], pending: [...], requests: n}."""
    import rank
    from scorecard import day_card
    from summarize import attach_excerpts, group_rank, summarize_region

    day = brief["date"]
    m = brief.setdefault("meta", {})
    res = {"rescored": [], "sections": [], "reordered": [], "pending": [], "dropped": {}, "requests": 0}
    snap = snapshot.load(data_dir, day)
    if not snap or not snap.get("candidates"):
        log.warning("rerank: no selection snapshot for %s", day)
        return res
    secs = cfg["sections"]
    now = now or datetime.now(timezone.utc)
    before = llm.requests
    arts = [rank.from_snap(row) for row in snap["candidates"]]
    by_section: dict[str, list] = defaultdict(list)
    for a in arts:
        by_section[a.section].append(a)
    stats = {r: dict(v) for r, v in (snap.get("rank") or {}).items()}
    failed = [r for r, v in stats.items() if v.get("failed")]

    left = llm.max_requests - llm.requests
    if left < (2 if failed else 1):   # 다시 채점 1 + 요약 1 이상 (몫이 모자라면 시도 횟수를 쓰지 않고 다음에)
        log.warning("rerank: not enough AI requests left (%d) — trying later", left)
        return res
    m["rank_retries"] = int(m.get("rank_retries", 0)) + 1
    rank.STATS.clear()
    rank.FAILED = False
    rank._configure(cfg)
    if failed:
        redo: dict[str, list] = {r: [] for r in failed}
        for key, sec in secs.items():
            if not sec.get("from") and sec["region"] in redo:
                redo[sec["region"]].extend(a for a in by_section.get(key, []) if a.scored_by != "ai")
        rank.score_regions({r: v for r, v in redo.items() if v}, cfg, llm, now)
        new = rank.STATS.get("rank", {})
        fixed = [r for r in failed if r in new and not new[r].get("failed") and new[r].get("ai")]
        if not fixed:
            res["requests"] = llm.requests - before
            log.warning("rerank: AI selection failed again (%s) — keeping today's selection", "; ".join(new.get(r, {}).get("failed", "") for r in failed)[:200])
            return res
        for r in fixed:
            old = stats.get(r, {})
            stats[r] = {**old, "ai": int(old.get("ai", 0)) + int(new[r]["ai"]), "rules": max(0, int(old.get("rules", 0)) - int(new[r]["ai"])),
                        "calls": int(old.get("calls", 0)) + int(new[r].get("calls", 0)), "split": int(old.get("split", 0)) + int(new[r].get("split", 0)), "failed": ""}
        for r in failed:
            if r not in fixed:
                stats[r] = {**stats.get(r, {}), "failed": new.get(r, {}).get("failed") or stats.get(r, {}).get("failed", "")}
        res["rescored"] = fixed
        log.info("rerank: re-scored %s with AI", ", ".join(fixed))

    # 다시 구성 (AI 없음). 후보 기록은 구성 전에 (구성이 한국 기사의 섹션을 바꾼다)
    rows = [rank.snap_row(a) for items in by_section.values() for a in items]
    chosen = rank.assemble(by_section, cfg, None, now)
    cur = brief["sections"]
    hidden = {k for k, s in secs.items() if s.get("hidden")}
    keys = [k for k in chosen if not secs[k].get("pool") and k not in hidden and k in cur]
    old_ids = {k: [it["id"] for it in cur[k].get("items", []) if not it.get("carried_from")] for k in keys}
    changed = [k for k in keys if {a.id for a in chosen[k]} != set(old_ids[k])]
    # 순서·점수만 바뀐 탭: AI 없이 고친다
    for k in keys:
        if k in changed:
            continue
        by_id = {it["id"]: it for it in cur[k].get("items", []) if not it.get("carried_from")}
        carried = [it for it in cur[k].get("items", []) if it.get("carried_from")]
        for a in chosen[k]:
            _refresh(by_id[a.id], a)
        new_items = [by_id[a.id] for a in chosen[k]] + carried
        if [it["id"] for it in new_items] != [it["id"] for it in cur[k].get("items", [])]:
            res["reordered"].append(k)
        cur[k]["items"] = new_items
    # 구성이 바뀐 탭: 요약 묶음 단위로 다시 요약 (몫이 남는 만큼, 앞 묶음부터)
    groups: list[list[str]] = []
    for g in cfg.get("llm", {}).get("summary_groups", []):
        gk = [k for k in g if k in changed]
        if gk:
            groups.append(gk)
    rest = [k for k in changed if not any(k in g for g in groups)]
    groups += [[k] for k in rest]
    groups.sort(key=lambda g: min(group_rank(k, cfg) for k in g))
    kept: set[str] = set()
    for g in groups:
        if llm.max_requests - llm.requests < 1:
            kept.update(g)
            continue
        region = secs[g[0]]["region"]
        sub = {k: chosen[k] for k in g}
        if fetch_bodies:
            try:
                attach_excerpts(sub, cfg)
            except Exception as e:  # noqa: BLE001
                log.warning("rerank: excerpts failed: %s", e)
        try:
            out = summarize_region(region, g, sub, cfg, llm)
        except Exception as e:  # noqa: BLE001
            log.warning("rerank: summary failed for %s: %s", ",".join(g), e)
            out = {}
        if not all(out.get(k) and not out[k].get("error") for k in g):
            log.warning("rerank: summary for %s did not complete — keeping the previous sections", ",".join(g))
            kept.update(g)
            continue
        for k in g:
            cur[k] = out[k]
        res["sections"] += g
    # 다시 요약하지 못해 옛 구성을 둔 탭과 겹치는 기사는 새 탭에서 뺀다 (탭 간 중복 방지)
    if kept and res["sections"]:
        old = {i for k in kept for i in old_ids.get(k, [])}
        for k in res["sections"]:
            cur[k]["items"] = [it for it in cur[k]["items"] if it["id"] not in old]
    # 요약 몫이 모자라 옛 구성을 둔 탭이라도, AI 가 다시 채점해 '싣지 않음'(해외 기사·광고 등 junk, 0점)으로 본 기사는
    # AI 없이 뺀다 (12/11: 규칙 선별로 들어온 엔비디아·캐나다 기사가 재채점 뒤에도 뉴질랜드 탭에 남던 문제). 탭이 비지는 않게 한다.
    res["dropped"] = {}
    if kept and res["rescored"]:
        by_id = {a.id: a for a in arts}
        for k in sorted(kept):
            items = cur[k].get("items", [])
            bad = [it["id"] for it in items if not it.get("carried_from") and (a := by_id.get(it["id"])) is not None
                   and a.scored_by == "ai" and (a.junk or not a.score)]
            if bad and len(bad) < len(items):
                cur[k]["items"] = [it for it in items if it["id"] not in bad]
                res["dropped"][k] = bad
        if res["dropped"]:
            log.info("rerank: dropped %s from kept sections (AI marked not for print)", res["dropped"])
    res["pending"] = sorted(kept)
    res["requests"] = llm.requests - before
    still_failed = [r for r, v in stats.items() if v.get("failed")]
    m["rank_fallback"] = bool(still_failed or kept)
    m["reranked"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rescored": res["rescored"],
                     "sections": res["sections"], "pending": res["pending"], "dropped": res["dropped"], "requests": res["requests"]}
    # 스냅샷 갱신: 다시 채점한 점수·새 구성 (다음 시도는 채점을 되풀이하지 않는다)
    snap.update({"candidates": rows, "rank": stats, "rank_failed": bool(still_failed),
                 "chosen": rank.STATS.get("chosen", {}), "covered": rank.STATS.get("covered", []),
                 "funnel": {**(snap.get("funnel") or {}), "sections": rank.STATS.get("funnel", {}).get("sections", {})},
                 "reranked": m["reranked"]})
    try:
        snap["card"] = day_card(snap, cfg)
    except Exception as e:  # noqa: BLE001
        log.warning("rerank: scorecard failed: %s", e)
    snapshot.write(data_dir, day, snap)
    log.info("rerank: re-summarized %s · reordered %s · kept %s · AI requests %d",
             res["sections"] or "-", res["reordered"] or "-", res["pending"] or "-", res["requests"])
    return res
