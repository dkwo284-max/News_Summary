"""앞으로 시행되는 이민 규정 날짜(rule-dates.json): 매일 브리핑 뒤에 규칙으로 모은다 (AI 요청 0회).

자료: ① INZ 공식 페이지 원문 줄(inz-pages.json) ② 누적 이민 정책 기사(policy-news.json) ③ 최근 31일 브리핑의 이민 기사
원칙: 날짜가 문장에 실제로 적혀 있고 그 문장에 시행·중단·인상·변경 같은 말이 있을 때만 싣는다. 지난 날짜는 뺀다.
      모든 항목에 출처 링크를 붙이고, INZ 공식 자료가 있으면 official: true 로 구분한다. 같은 날짜·같은 주제는 하나로 묶는다.

    python scripts/rule_dates.py    # 지금 자료로 만들어 내용만 출력
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

from common import outlet_name

MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_MON = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
KO_DAY = re.compile(r"(?:(20\d\d)년\s*)?(?<!\d)(\d{1,2})월\s*(\d{1,2})(?:일|(?=\s*부터|\s*까지))")
KO_MONTH = re.compile(r"(20\d\d)년\s*(\d{1,2})월(?!\s*\d)")
EN_DAY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON}\s+(20\d\d)\b|\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
EN_MONTH = re.compile(rf"(?<!\d )(?<!\d\d )\b{_MON}\s+(20\d\d)\b", re.I)
# 규정이 바뀌는 문장인지 (날짜만 있는 문장 — 추첨 결과·통계·전망 — 은 뺀다)
ACT = re.compile(r"시행|적용|중단|종료|폐지|인상|인하|변경|개정|도입|신설|마감|제한|금지|의무|강화|완화|상향|하향|바뀌|바뀝|달라|접수|신청 가능|까지 신청|"
                 r"suspend|will end|ending|clos(?:e|ing)|increase|decrease|chang|introduc|effective|take effect|come into force|remov|new requirement|must apply|will be", re.I)
NOT = re.compile(r"추첨|총선|선거|전망|예상치|통계|조사 결과|draw result|election|forecast", re.I)

# (열쇠, 찾는 말, 한국어 이름, 영어 이름, 관련도 0~2: 취업·영주권 준비와 얼마나 가까운가)
TOPICS = [
    ("prv", r"\bPRV\b|영구\s*영주권|영주\s*비자|영주권 확정|permanent resident|commitment to new zealand|헌신 증명", "영구영주권(PRV)", "Permanent resident visa", 2),
    ("greenlist", r"그린\s*리스트|green\s*list", "그린리스트 직종", "Green List", 1),
    ("smc", r"\bSMC\b|숙련\s*이민|기술\s*이민|skilled migrant", "숙련 이민(SMC)", "Skilled Migrant Category", 2),
    ("pswv", r"\bPSWV\b|졸업\s*후\s*취업|post[- ]study", "졸업 후 취업비자(PSWV)", "Post Study Work Visa", 2),
    ("aewv", r"\bAEWV\b|인증\s*고용주|accredited employer", "취업비자(AEWV)", "Accredited Employer Work Visa", 1),
    ("vac", r"\bVAC\b|비자\s*(?:신청|접수)\s*센터|visa application cent", "비자센터(VAC)", "Visa application centre (VAC)", 0),
    ("crew", r"선원|승무원|\bcrew\b", "선원 비자", "Crew visa", 0),
    ("wage", r"중위\s*임금|임금\s*기준|median wage|wage (?:rate|threshold)", "임금 기준", "Wage threshold", 2),
    ("student", r"학생\s*비자|유학생|student visa|international student", "학생비자", "Student visa", 1),
    ("partner", r"파트너\s*비자|배우자\s*비자|partner(?:ship)? visa", "파트너 비자", "Partner visa", 1),
    ("parent", r"부모\s*(?:초청|비자)|parent (?:category|resident|boost)", "부모 비자", "Parent visa", 0),
    ("invest", r"투자(?:자|이민)?\s*비자|투자이민|active investor|\bAIP\b", "투자 비자", "Investor visa", 0),
    ("visitor", r"방문\s*비자|visitor visa|NZeTA|무비자", "방문 비자", "Visitor visa", 0),
    ("citizen", r"시민권|citizenship", "시민권", "Citizenship", 1),
    ("residence", r"거주\s*비자|영주권|resident visa|residence", "영주권", "Residence", 1),
]
# 무엇이 바뀌는지 (위에서부터 먼저 맞는 것)
CHANGES = [
    (r"중단|폐지|종료|suspend|will end|the end of|closing", "중단", "suspended"),
    (r"수수료[^.]{0,20}(?:인상|오르|변경)|fees?\b[^.]{0,30}(?:increase|rise|go up)|(?:increase|rise)[^.]{0,30}\bfees?\b", "수수료 인상", "fees go up"),
    (r"신청\s*방식|접수\s*방식|온라인[^.]{0,20}접수|crew visa applications", "신청 방식 변경", "applications change"),
    (r"인상|상향|increase", "인상", "increase"), (r"도입|신설|introduc", "도입", "introduced"), (r"마감|까지 신청|must apply|closes", "마감", "deadline"),
    (r"변경|개정|바뀌|바뀝|chang", "변경", "changes"),
]
INZ = "Immigration New Zealand"
PAGE_TOPIC = {"smc": "SMC", "pswv": "PSWV", "aewv": "AEWV", "prv": "PRV"}   # 공식 페이지 줄에 비자 이름이 없어도 어느 비자 이야기인지
BROAD = {"residence", "citizen", "visitor"}                                 # 넓은 말로만 적힌 기사 — 같은 날짜의 구체적인 주제가 있으면 합친다


def find_dates(text: str, pub: date) -> list[tuple[str, str]]:
    """문장에 적힌 날짜 → [(YYYY-MM-DD 또는 YYYY-MM, 'day'|'month')]. 연도가 없으면 기사 날짜 뒤로 가장 가까운 해."""
    out: list[tuple[str, str]] = []

    def day(y, m, d):
        try:
            out.append((date(int(y), int(m), int(d)).isoformat(), "day"))
        except ValueError:
            pass
    for m in KO_DAY.finditer(text):
        y, mo, d = m.groups()
        if not y:
            try:
                guess = date(pub.year, int(mo), int(d))
            except ValueError:
                continue
            y = pub.year if guess >= pub - timedelta(days=60) else pub.year + 1
        day(y, mo, d)
    for m in EN_DAY.finditer(text):
        d1, m1, y1, m2, d2, y2 = m.groups()
        day(y1 or y2, MONTHS[(m1 or m2)[:3].lower()], d1 or d2)
    for m in KO_MONTH.finditer(text):
        if 1 <= int(m.group(2)) <= 12:
            out.append((f"{m.group(1)}-{int(m.group(2)):02d}", "month"))
    for m in EN_MONTH.finditer(text):
        out.append((f"{m.group(2)}-{MONTHS[m.group(1)[:3].lower()]:02d}", "month"))
    return list(dict.fromkeys(out))


def topic_of(text: str) -> tuple[str, str, str, int] | None:
    for key, pat, ko, en, lv in TOPICS:
        if re.search(pat, text, re.I):
            return key, ko, en, lv
    return None


def _clean_title(t: str) -> str:
    t = re.sub(r"(?:오는\s*)?(?:20\d\d년\s*)?\d{1,2}월(?:\s*\d{1,2}일?)?\s*(?:부터|까지|에)?\s*(?:시행될|적용되는|변경되는)?\s*", "", t)
    return re.sub(r"\s*,\s*(?=중단|변경|인상)|\s{2,}", " ", t).strip(" ,·")


def rows_from(data_dir: Path, today: date, span: int = 31) -> list[dict]:
    """모든 자료를 같은 모양의 줄로: {text, text_en, title, title_en, source, url, seen, official}"""
    rows: list[dict] = []
    try:
        from inz_watch import PAGES

        snap = json.loads((data_dir / "inz-pages.json").read_text(encoding="utf-8")).get("lines") or {}
        meta = {p["key"]: p for p in PAGES}
        for key, lines in snap.items():
            pg = meta.get(key)
            if not pg:
                continue
            for ln in lines:
                if re.search(r"20\d\d", ln) and len(ln) <= 400:
                    rows.append({"text": ln, "text_en": ln, "title": ln, "title_en": ln, "source": f"INZ · {pg['label']}", "url": pg["url"], "seen": today.isoformat(),
                                 "official": True, "page": True, "ctx": f"{pg['label']} {PAGE_TOPIC.get(pg['topic'], '')}"})
    except Exception:  # noqa: BLE001 — 공식 페이지 기록이 없어도 기사로 만든다
        pass
    try:
        for x in json.loads((data_dir / "policy-news.json").read_text(encoding="utf-8")).get("items", []):
            rows.append({"text": x["title"], "text_en": x.get("title_en", ""), "title": x["title"], "title_en": x.get("title_en", ""), "source": x.get("source", ""),
                         "url": x.get("url", ""), "seen": x.get("date", today.isoformat()), "official": x.get("source") == INZ})
    except Exception:  # noqa: BLE001
        pass
    for i in range(span):
        d = (today - timedelta(days=i)).isoformat()
        try:
            b = json.loads((data_dir / f"{d}.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for it in ((b.get("sections") or {}).get("nz_immigration") or {}).get("items", []):
            src = (it.get("sources") or [{}])[0]
            base = {"title": it.get("title_ko", ""), "title_en": it.get("title_en") or it.get("original_title", ""), "source": src.get("name", ""), "url": src.get("url", ""),
                    "seen": d, "official": src.get("name") == INZ, "ctx": f"{it.get('title_ko', '')} {it.get('original_title', '')}"}
            en = it.get("summary_en") or []
            rows.append({**base, "text": it.get("title_ko", ""), "text_en": base["title_en"]})
            for n, line in enumerate(it.get("summary_ko") or []):
                rows.append({**base, "text": line, "text_en": en[n] if n < len(en) else ""})
    return rows


def build_rule_dates(data_dir: Path, today: date, cap: int = 12) -> dict:
    groups: dict[tuple[str, str], dict] = {}
    for r in rows_from(Path(data_dir), today):
        if not ACT.search(r["text"]) or NOT.search(r["text"]):
            continue
        ctx = f"{r['text']} {r.get('ctx') or r['title']}"
        tp = topic_of(r["text"]) or topic_of(ctx)
        for when, prec in find_dates(r["text"], date.fromisoformat(r["seen"])):
            if when < (today.isoformat() if prec == "day" else today.isoformat()[:7]):
                continue
            key = tp[0] if tp else "etc:" + _clean_title(r["title"])[:16]
            g = groups.setdefault((when, key), {"date": when, "prec": prec, "topic": key, "tp": tp, "rows": []})
            g["rows"].append({**r, "ctx": ctx})
    # '1월부터' 처럼 달만 적힌 것은 같은 주제의 정확한 날짜가 같은 달에 있으면 거기에 합친다
    for (when, key), g in list(groups.items()):
        if g["prec"] != "month":
            continue
        days = [k for k in groups if k[1] == key and k[0].startswith(when) and groups[k]["prec"] == "day"]
        if days:
            groups[sorted(days)[0]]["rows"] += g["rows"]
            del groups[(when, key)]
    for (when, key), g in list(groups.items()):   # '영주권'처럼 넓게만 적힌 기사는 같은 날짜의 구체적인 규정에 합친다
        if key in BROAD or key.startswith("etc:"):
            same = [k for k in groups if k[0] == when and k[1] not in BROAD and not k[1].startswith("etc:")]
            if len(same) == 1:
                groups[same[0]]["rows"] += g["rows"]
                del groups[(when, key)]
    items = []
    for g in groups.values():
        rows, tp = g["rows"], g["tp"]
        allt = " ".join(f"{r['text']} {r['text_en']} {r['title']}" for r in rows)
        chg = next(((ko, en) for pat, ko, en in CHANGES if re.search(pat, allt, re.I)), ("변경", "changes"))
        if tp:
            extra = (" 투자·사업 방식", ": investment and business options") if tp[0] == "prv" and re.search(r"투자|사업|헌신|investment|business", allt, re.I) else ("", "")
            title, title_en = f"{tp[1].replace('(PRV)', '') if extra[0] else tp[1]}{extra[0]} {chg[0]}", f"{tp[2]}{extra[1]} {chg[1]}"   # 길어지면 괄호 이름은 뺀다
            if re.search(r"한국|Korea", allt):
                title, title_en = title + " · 한국 포함", title_en + " (Korea included)"
        else:
            best = min(rows, key=lambda r: (not r["official"], len(r["title"])))
            title, title_en = _clean_title(best["title"])[:44], best["title_en"][:80]
        # 설명 한 줄: 날짜가 든 한국어 문장(기사 본문 > 제목), 공식 원문은 영어로 함께
        ko = [r for r in rows if re.search(r"[가-힣]", r["text"])]
        ko.sort(key=lambda r: (r["text"] == r["title"], not r["official"], -len(r["text"])))
        page = next((r for r in rows if r.get("page")), None)
        note = _polish(ko[0]["text"] if ko else (page or rows[0])["text"])
        note_en = page["text"] if page else next((r["text_en"] for r in ko if r["text_en"]), "")
        srcs: list[dict] = []
        for r in sorted(rows, key=lambda r: (not r.get("page"), not r["official"], r["seen"])):
            if r["url"] and all(s["url"] != r["url"] and s["name"] != r["source"] for s in srcs):
                srcs.append({"name": outlet_name(r["source"]), "url": r["url"]})
        items.append({"date": g["date"], "prec": g["prec"], "topic": g["topic"], "title": title, "title_en": title_en, "level": tp[3] if tp else 0,
                      "official": any(r["official"] for r in rows), "note": note, **({"note_en": note_en} if note_en else {}), "sources": srcs[:3]})
    items.sort(key=lambda x: (x["date"], -x["level"]))
    return {"updated": today.isoformat(), "items": items[:cap]}


def _polish(t: str) -> str:
    """기사 요약의 직역투를 이민 용어로: 헌신 증명 → 정착 의지(commitment) 증명, '5월 30부터' → '5월 30일부터'"""
    t = re.sub(r"헌신\s*증명", "정착 의지(commitment) 증명", t)
    return re.sub(r"(\d{1,2}월 \d{1,2})(?=부터|까지)", r"\1일", t)


def write_rule_dates(data_dir: Path, today: date) -> dict:
    r = build_rule_dates(data_dir, today)
    (Path(data_dir) / "rule-dates.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return r


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent / "web" / "public" / "data"
    print(json.dumps(build_rule_dates(root, date.fromisoformat(json.loads((root / "latest.json").read_text(encoding="utf-8"))["date"])), ensure_ascii=False, indent=1))
