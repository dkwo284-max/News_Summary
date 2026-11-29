"""영주권 경로 비교: SMC(점수제 6점) · 그린리스트 1단계(Straight to Residence) · 2단계(Work to Residence).

매일 아침 (AI 없음):
- 처리 기간: INZ 대기 시간 표에서 세 경로의 '절반 결정'·'80% 결정' 기간과 두 경로 차이(SMC − 1단계)
- 핵심 규정 문장: EOI 즉시 판정 · 인증 고용주 잡오퍼 · 초청 후 4개월 · 해외 신청 12개월 입국 · 초청받은 경로로만 신청 ·
  6점 · 그린리스트 1·2단계 안내 → 근거 원문 문장이 오늘도 그대로 있는지 (smc.py·inz_watch.py 가 저장한 원문 줄을 다시 읽음)
- 그린리스트 직종 목록(INZ 검색 화면에 들어 있는 직종 이름): 추가·삭제, 특히 IT 직종과 관심 직무(BA·데이터 등)
- 위 셋이 바뀌면 log 에 '이전 → 이후'로 쌓는다(3년 보관). 결과: data/pathways.json
"""
from __future__ import annotations

import html as htmllib
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

from common import log

FILE = "pathways.json"
BASE = "https://www.immigration.govt.nz"
GL_URL = BASE + "/work/requirements-for-work-visas/green-list-occupations-qualifications-and-skills/green-list-roles-jobs-we-need-people-for-in-new-zealand/"
SMC_URL = BASE + "/visas/skilled-migrant-category-resident-visa/"
WAIT_URL = BASE + "/process-to-apply/waiting-for-a-visa/processing-a-visa-application/how-long-it-takes-to-process-an-application/resident-visa-wait-times/"
KEEP_DAYS = 365 * 3
GAP_STEP = 14  # 두 경로 차이(80% 기준)가 마지막 기록보다 14일 이상 바뀌면 기록·알림

ROUTES = [("smc", "SMC 점수제 (6점)"), ("gl_str", "그린리스트 1단계 (Straight to Residence)"), ("wtr", "그린리스트 2단계 (Work to Residence)")]
ICT = re.compile(r"(?i)\bICT\b|software|programmer|database|systems administrator|multimedia|telecommunications|chief information")
# 지금 목록에 없지만 들어오면 알려 줄 관심 직무(정보시스템 석사가 많이 가는 직무)
WATCH = re.compile(r"(?i)business analyst|systems analyst|data (scientist|analyst|engineer)|cyber|network administrator|web developer|\bICT support")

# (id, 원문 줄 출처, 화면 문구, 근거 문장 정규식)
CHECKS = [
    ("eoi_instant", "smc", "EOI를 내면 그 자리에서 요건 충족 여부를 알려 줘요(추첨·대기 없음).", r"we will tell you immediately whether you meet the requirements"),
    ("job_offer", "smc", "EOI는 인증 고용주의 일자리·잡오퍼가 있어야 낼 수 있어요.", r"submit an expression of interest \(EOI\) if you have a job or job offer from an accredited employer"),
    ("six_points", "smc", "점수제는 합계 6점이 필요해요.", r"You need 6 points in total"),
    ("ita_4m", "smc", "초청(ITA) 후 4개월 안에 본 신청을 내야 해요.", r"submit your visa application within 4 months of receiving your ITA"),
    ("invited_path", "smc", "본 신청은 초청받은 SMC 경로로만 낼 수 있어요.", r"must apply under the SMC pathway that you have been invited for"),
    ("offshore_12m", "smc", "해외에서 신청했다면 비자 발급일로부터 12개월 안에 입국해야 해요.", r"must come to New Zealand within 12 months of the date your visa is issued"),
    ("docs_eoi", "smc", "EOI 때는 서류를 올리지 않고 정보만 적어요. 증빙은 초청 뒤 본 신청 때.", r"When you submit your expression of interest \(EOI\) you do not need to provide any documents"),
    ("docs_police", "smc", "범죄경력증명(17세 이상)은 제출 때 발급 6개월 이내.", r"police certificates are less than 6 months old \(from the issue date\) when you submit"),
    ("docs_medical", "smc", "건강검진·X-ray는 신청 전에 받고, 제출 때 3개월 이내.", r"Medical evidence must be less than 3 months old when you submit your application"),
    ("docs_english", "smc", "영어 시험 결과는 제출 때 2년 이내(예약 증빙 불가). NZ 레벨 7+ 학위는 학위증으로 증빙.", r"English language test results cannot be more than 2 years old"),
    ("docs_translate", "smc", "영어가 아닌 서류는 공인 번역본 + 원본 사본.", r"certified English translations for any documents not in English"),
    ("docs_decl", "smc", "18세 이상 가족(배우자 등)을 포함하면 신고서 INZ 1242 제출.", r"dependents \(including your partner\) that are aged 18 years or older included in your application"),
    ("gl_tiers", "greenlist", "그린리스트 1단계는 바로 거주비자(Straight to Residence), 2단계는 취업 후 거주비자(Work to Residence).",
     r"Tier 1 for a Straight to Residence Visa or Tier 2 for a Work to Residence Visa"),
    ("gl_by_role", "greenlist", "그린리스트는 학과가 아니라 '내 직무(직종)'로 정해지고, 직종마다 필요한 자격·면허·경력이 있어요.",
     r"see if your role is Tier 1 .* what qualifications, registration or experience you need"),
]
SOURCES = {"smc": SMC_URL, "greenlist": GL_URL}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("’", "'").replace("‘", "'")).strip()


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def source_lines(data_dir: Path) -> dict[str, list[str]]:
    """smc.py·inz_watch.py 가 오늘 저장한 원문 줄"""
    smc = load_json(data_dir / "smc-pages.json", {})
    inz = load_json(data_dir / "inz-pages.json", {}).get("lines", {})
    return {"smc": smc.get("visa") or inz.get("smc_visa") or [], "greenlist": inz.get("greenlist") or []}


def run_checks(lines: dict[str, list[str]]) -> list[dict]:
    out = []
    for cid, src, ko, pat in CHECKS:
        ls = lines.get(src) or []
        text = " \n".join(_norm(x) for x in ls)
        m = re.search(pat, text, re.I) if ls else None
        quote = ""
        if m:
            quote = next((_norm(x) for x in ls if re.search(pat, _norm(x), re.I)), m.group(0))[:300]
        out.append({"id": cid, "src": src, "ko": ko, "ok": bool(m) if ls else None, "quote": quote, "url": SOURCES[src]})
    return out


def parse_roles(raw: str) -> list[str]:
    """그린리스트 검색 화면(search-schema)에 들어 있는 직종 이름 목록"""
    m = re.search(r'search-schema="(\{.*?\})"', raw, re.S)
    if not m:
        return []
    try:
        d = json.loads(htmllib.unescape(m.group(1)))
    except ValueError:
        return []
    for f in d.get("Filters") or []:
        if str(f.get("Title", "")).strip().lower() == "role":
            names = [(x.get("Title") if isinstance(x, dict) else x) for x in f.get("Items") or []]
            return sorted({_norm(n) for n in names if isinstance(n, str) and _norm(n)})
    return []


def fetch_roles(cfg: dict, client: httpx.Client | None = None) -> list[str] | None:
    own = client is None
    client = client or httpx.Client(timeout=cfg["fetch"]["timeout_seconds"], follow_redirects=True, headers={"User-Agent": cfg["fetch"]["user_agent"]})
    try:
        for attempt in range(3):   # INZ 방화벽이 가끔 한 번씩 막음 → 잠깐 쉬고 다시
            try:
                r = client.get(GL_URL)
                r.raise_for_status()
                roles = parse_roles(r.text)
                if len(roles) >= 50:
                    return roles
                log.warning("pathways: green list has %d role(s) (attempt %d)", len(roles), attempt + 1)
            except Exception as e:  # noqa: BLE001
                log.warning("pathways: green list fetch failed: %s", e)
            time.sleep(4 * (attempt + 1))
        return None   # 너무 적거나 못 읽음 → 어제 목록 유지
    finally:
        if own:
            client.close()


def proc_rows(pt: dict | None) -> dict[str, dict]:
    from processing import to_days

    out = {}
    for it in (pt or {}).get("items", []):
        if it.get("key") in dict(ROUTES) and it.get("status") in ("ok", "stale"):
            out[it["key"]] = {"name": dict(ROUTES)[it["key"]], "p50": it.get("p50", ""), "p90": it.get("p90", ""), "pct": it.get("pct") or 80,
                              "d50": to_days(it.get("p50", "")), "d90": to_days(it.get("p90", "")), "as_of": it.get("as_of", "")}
    return out


def gap_of(proc: dict) -> dict | None:
    a, b = proc.get("smc"), proc.get("gl_str")
    if not a or not b or None in (a["d50"], a["d90"], b["d50"], b["d90"]):
        return None
    return {"d50": round(a["d50"] - b["d50"]), "d90": round(a["d90"] - b["d90"])}


def build(prev: dict | None, proc: dict, checks: list[dict], roles: list[str] | None, today: str, now: str) -> dict:
    prev = prev or {}
    first = not prev
    log_ = list(prev.get("log", []))
    entries: list[dict] = []

    if not first:
        for k, name in ROUTES:
            a, b = (prev.get("proc") or {}).get(k), proc.get(k)
            if a and b and (a["p50"], a["p90"]) != (b["p50"], b["p90"]):
                entries.append({"kind": "proc", "key": k, "name": name, "before": {"p50": a["p50"], "p90": a["p90"]}, "after": {"p50": b["p50"], "p90": b["p90"]},
                                "delta90": round((b["d90"] or 0) - (a["d90"] or 0)) if a.get("d90") is not None and b.get("d90") is not None else None})
    gap = gap_of(proc)
    gap_base = prev.get("gap_base")
    if gap and (gap_base is None):
        gap_base = gap
    elif gap and abs(gap["d90"] - gap_base["d90"]) >= GAP_STEP:
        entries.append({"kind": "gap", "before": gap_base, "after": gap})
        gap_base = gap

    old_checks = {c["id"]: c for c in prev.get("checks", [])}
    for c in checks:
        o = old_checks.get(c["id"])
        if c["ok"] is None and o:            # 오늘 원문을 못 읽음 → 어제 결과 유지
            c.update(ok=o.get("ok"), quote=o.get("quote", ""), stale=True)
        elif o and o.get("ok") is not None and c["ok"] is not None and o["ok"] != c["ok"]:
            entries.append({"kind": "check", "id": c["id"], "ko": c["ko"], "ok": c["ok"], "url": c["url"]})

    roles_status = "ok" if roles else "fail"
    old_roles = prev.get("roles") or []
    if not roles:
        roles = old_roles
    elif old_roles and not first:
        added, removed = sorted(set(roles) - set(old_roles)), sorted(set(old_roles) - set(roles))
        if added or removed:
            entries.append({"kind": "roles", "added": added, "removed": removed,
                            "ict": [r for r in added + removed if ICT.search(r) or WATCH.search(r)]})

    for e in entries:
        e["date"] = today
    log_ = entries[::-1] + log_
    cutoff = (date.fromisoformat(today) - timedelta(days=KEEP_DAYS)).isoformat()
    log_ = [e for e in log_ if e.get("date", "") >= cutoff]
    return {
        "updated": today, "checked_at": now, "since": prev.get("since") or today,
        "proc": proc, "gap": gap, "gap_base": gap_base, "checks": checks,
        "roles": roles, "roles_status": roles_status, "roles_ok_at": today if roles_status == "ok" else prev.get("roles_ok_at"),
        "ict_roles": [r for r in roles if ICT.search(r)], "watch_roles": [r for r in roles if WATCH.search(r)],
        "today": entries, "log": log_,
        "links": {"wait": WAIT_URL, "greenlist": GL_URL, "smc": SMC_URL, "str": BASE + "/visas/straight-to-residence-visa/", "wtr": BASE + "/visas/work-to-residence-visa/"},
    }


def update_pathways(cfg: dict, data_dir: Path, today: str, processing_times: dict | None, client: httpx.Client | None = None) -> dict | None:
    f = data_dir / FILE
    prev = load_json(f, None)
    proc = proc_rows(processing_times)
    if not proc and prev:
        proc = prev.get("proc") or {}
    checks = run_checks(source_lines(data_dir))
    roles = fetch_roles(cfg, client)
    out = build(prev, proc, checks, roles, today, datetime.now(timezone.utc).isoformat(timespec="seconds"))
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("pathways: %d route(s), gap %s, %d role(s) (%s), %d change(s) today", len(out["proc"]), out["gap"], len(out["roles"]), out["roles_status"], len(out["today"]))
    return {"today": out["today"], "missing": [c["ko"] for c in out["checks"] if c["ok"] is False]}


def pathways_alerts(pw: dict | None) -> list[dict]:
    """'오늘의 이민 알림'용: 경로 차이 급변·관련 직종 추가/삭제·근거 문장 사라짐 (처리 기간 자체 변화는 processing 알림이 냄)"""
    if not pw:
        return []
    out = []
    for e in pw.get("today", []):
        if e["kind"] == "gap":
            out.append({"kind": "inz", "text": f"SMC와 그린리스트 1단계 처리 기간 차이(80% 기준) {e['before']['d90']}일 → {e['after']['d90']}일", "url": WAIT_URL})
        elif e["kind"] == "roles" and e.get("ict"):
            add = [r for r in e["ict"] if r in e["added"]]
            rem = [r for r in e["ict"] if r in e["removed"]]
            txt = " · ".join(([f"추가: {', '.join(add[:3])}"] if add else []) + ([f"삭제: {', '.join(rem[:3])}"] if rem else []))
            out.append({"kind": "inz", "text": f"그린리스트 IT·관심 직종 변경 — {txt}", "url": GL_URL})
        elif e["kind"] == "check" and e["ok"] is False:
            out.append({"kind": "inz", "text": f"영주권 경로 규정 원문 확인 필요: {e['ko'][:40]}", "url": e["url"]})
    return out
