"""영주권 경로 비교: 처리 기간 차이·근거 문장·그린리스트 직종 목록 변화가 누적되는지."""
import html
import json

import pathways as pw

PT = {"items": [
    {"key": "smc", "status": "ok", "p50": "3.5개월", "p90": "5개월", "pct": 80, "as_of": "2026-11-28"},
    {"key": "gl_str", "status": "ok", "p50": "10주", "p90": "4개월", "pct": 80, "as_of": "2026-11-28"},
    {"key": "wtr", "status": "ok", "p50": "10주", "p90": "3개월", "pct": 80, "as_of": "2026-11-28"},
    {"key": "pswv", "status": "ok", "p50": "3주", "p90": "4주", "pct": 80},
]}
LINES = {"smc": ["After you submit your EOI, we will tell you immediately whether you meet the requirements.",
                 "You can submit an expression of interest (EOI) if you have a job or job offer from an accredited employer, and meet the requirements.",
                 "Check if you have enough points. You need 6 points in total.",
                 "You must submit your visa application within 4 months of receiving your ITA.",
                 "You must apply under the SMC pathway that you have been invited for.",
                 "You must come to New Zealand within 12 months of the date your visa is issued, if you applied outside.",
                 "When you submit your expression of interest (EOI) you do not need to provide any documents, but you will need to provide details.",
                 "Ensure police certificates are less than 6 months old (from the issue date) when you submit your application.",
                 "Medical evidence must be less than 3 months old when you submit your application.",
                 "English language test results cannot be more than 2 years old (from the issue date) when you submit your application.",
                 "Provide certified English translations for any documents not in English.",
                 "Provide a completed declaration form if someone is submitting the application on your behalf, or if there are dependents (including your partner) that are aged 18 years or older included in your application."],
         "greenlist": ["Search the Green List to see if your role is Tier 1 for a Straight to Residence Visa or Tier 2 for a Work to Residence Visa, and what qualifications, registration or experience you need to apply."]}


def page(roles):
    schema = {"Filters": [{"Key": "filter_0", "Title": "Industry", "Items": ["ICT"]}, {"Key": "filter_1", "Title": "Role", "Items": roles}]}
    return f'<list-collection search-schema="{html.escape(json.dumps(schema))}" api-key="x"></list-collection>'


ROLES = [f"Role {i}" for i in range(60)] + ["Software Engineer ", "Developer Programmer"]


def test_roles_parsed_from_search_schema():
    r = pw.parse_roles(page(ROLES))
    assert "Software Engineer" in r and len(r) == 62
    assert pw.parse_roles("<html></html>") == []


def test_proc_gap_and_checks():
    proc = pw.proc_rows(PT)
    assert set(proc) == {"smc", "gl_str", "wtr"}
    gap = pw.gap_of(proc)
    assert gap["d90"] > 20 and gap["d50"] > 30          # 5개월 − 4개월, 3.5개월 − 10주
    checks = pw.run_checks(LINES)
    assert all(c["ok"] for c in checks), [c["id"] for c in checks if not c["ok"]]
    bad = pw.run_checks({"smc": LINES["smc"][1:], "greenlist": []})
    assert {c["id"]: c["ok"] for c in bad}["eoi_instant"] is False
    assert {c["id"]: c["ok"] for c in bad}["gl_tiers"] is None   # 원문을 못 읽은 건 '모름'


def test_first_run_is_baseline_then_changes_accumulate():
    proc = pw.proc_rows(PT)
    d1 = pw.build(None, proc, pw.run_checks(LINES), pw.parse_roles(page(ROLES)), "2026-11-29", "t")
    assert d1["log"] == [] and d1["since"] == "2026-11-29" and "Software Engineer" in d1["ict_roles"]
    # 다음 날: SMC 80% 6개월로 늘고(차이 +30일), EOI 즉시 판정 문장 사라짐, BA 직종 추가·Developer 삭제
    pt2 = json.loads(json.dumps(PT)); pt2["items"][0]["p90"] = "6개월"
    roles2 = [r for r in ROLES if r != "Developer Programmer"] + ["ICT Business Analyst"]
    d2 = pw.build(d1, pw.proc_rows(pt2), pw.run_checks({**LINES, "smc": LINES["smc"][1:]}), pw.parse_roles(page(roles2)), "2026-11-30", "t")
    kinds = {e["kind"] for e in d2["today"]}
    assert kinds == {"proc", "gap", "check", "roles"}
    r = next(e for e in d2["today"] if e["kind"] == "roles")
    assert r["added"] == ["ICT Business Analyst"] and r["removed"] == ["Developer Programmer"] and set(r["ict"]) == {"ICT Business Analyst", "Developer Programmer"}
    p = next(e for e in d2["today"] if e["kind"] == "proc")
    assert p["before"]["p90"] == "5개월" and p["after"]["p90"] == "6개월" and p["delta90"] == 30
    alerts = pw.pathways_alerts({"today": d2["today"]})
    assert len(alerts) == 3 and all(a["kind"] == "inz" for a in alerts)
    # 셋째 날: 그린리스트 페이지를 못 읽음 → 어제 목록 유지, 변화로 기록하지 않음. 이력은 계속 쌓여 있음
    d3 = pw.build(d2, pw.proc_rows(pt2), pw.run_checks({"smc": [], "greenlist": []}), None, "2026-12-01", "t")
    assert d3["today"] == [] and d3["roles"] == d2["roles"] and d3["roles_status"] == "fail" and len(d3["log"]) == 4
    assert all(c.get("stale") for c in d3["checks"])


def test_small_gap_wobble_not_logged():
    proc = pw.proc_rows(PT)
    d1 = pw.build(None, proc, [], ROLES, "2026-11-29", "t")
    pt2 = json.loads(json.dumps(PT)); pt2["items"][1]["p90"] = "17주"   # 4개월(≈121일) → 119일: 차이 2일
    d2 = pw.build(d1, pw.proc_rows(pt2), [], ROLES, "2026-11-30", "t")
    assert [e["kind"] for e in d2["today"]] == ["proc"]
