"""할 일 모아보기(todos.json): 기사마다 붙은 '할 일' 가운데 날짜나 신청·예약·갱신이 걸린 것만 모은다 (매일 브리핑 뒤, AI 요청 0회).

- 최근 14일 브리핑에서 모으고, 같은 이야기는 가장 최근 것 하나로 묶는다
- '예의주시하세요' 같은 막연한 문장, 신고 번호 숙지 같은 상식은 뺀다. 영향 낮음은 날짜가 있을 때만
- 날짜가 적힌 것은 그 날짜가 지나면 빠지고, 날짜가 없는 것은 7일 뒤에 빠진다
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path

from common import outlet_name
from rule_dates import find_dates

DAYS, KEEP_UNDATED, CAP = 14, 7, 8
ACT = re.compile(r"신청|제출|등록|예약|갱신|마감|납부|가입|접수|청구|환불|연장|해지|교체|반납|투표|응시|재계약|렌트 계약|발급")
WHEN = re.compile(r"\d{1,2}월|\d{1,2}일(?!\d)|내일까지|이번 주 안|이번 달 안|기한|마감")
VAGUE = re.compile(r"예의주시|꾸준히|동향|추이|숙지|자제|유의|염두|관심을|지켜보|철저히 준비$|정확성 유지|회원증")
TOPICS = [("visa", r"비자|영주권|이민|시민권|INZ|NZQA|VAC"), ("home", r"렌트|임대|집주인|주택|부동산|모기지|아파트|세입자|공청회|요율"),
          ("health", r"병원|GP|의료|건강|검사|접종|진료"), ("money", r"세무|세금|IRD|보험|환불|은행|요금|키위세이버|납부")]
LEVEL = {"high": 2, "medium": 1, "low": 0}


def _keys(t: str) -> set[str]:
    return {w[:2] for w in re.findall(r"[가-힣]{2,}", t)} | {w.lower() for w in re.findall(r"[A-Za-z]{2,}", t)}


def topic_of(text: str) -> str:
    return next((k for k, pat in TOPICS if re.search(pat, text)), "life")


def due_of(text: str, pub: date) -> str | None:
    """할 일 문장의 날짜. '내년 2월'은 다음 해로. 달만 적히면 YYYY-MM"""
    t = re.sub(r"내년\s*(?=\d{1,2}월)", f"{pub.year + 1}년 ", text)
    got = find_dates(t, pub)
    return got[0][0] if got else None


def pick(text: str, level: str, pub: date) -> tuple[bool, str | None]:
    if VAGUE.search(text):
        return False, None
    due = due_of(text, pub) if WHEN.search(text) else None
    if due:
        return True, due
    return bool(ACT.search(text)) and LEVEL.get(level, -1) >= 1, None


def build_todos(data_dir: Path, today: date) -> dict:
    rows: list[dict] = []
    for age in range(DAYS):
        d = today - timedelta(days=age)
        try:
            b = json.loads((Path(data_dir) / f"{d.isoformat()}.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — 빠진 날은 건너뛴다
            continue
        for key, sec in (b.get("sections") or {}).items():
            for it in sec.get("items", []):
                imp = it.get("impact") or {}
                en = imp.get("actions_en") or []
                for n, a in enumerate(imp.get("actions") or []):
                    ok, due = pick(a, imp.get("level", ""), d)
                    if not ok or (due and due < today.isoformat()[:len(due)]) or (not due and age >= KEEP_UNDATED):
                        continue
                    src = (it.get("sources") or [{}])[0]
                    rows.append({"id": hashlib.sha1(re.sub(r"\W", "", a).encode()).hexdigest()[:10], "text": a, **({"text_en": en[n]} if n < len(en) and en[n] else {}),
                                 **({"due": due} if due else {}), "topic": "visa" if key == "nz_immigration" else topic_of(a), "level": imp.get("level", ""), "seen": d.isoformat(),
                                 "title": it.get("title_ko", ""), **({"title_en": it["title_en"]} if it.get("title_en") else {}), "url": src.get("url", ""), "source": outlet_name(src.get("name", ""))})
    # 날짜 있는 것 → 영향 큰 것 → 최근 것. 핵심어가 절반 넘게 겹치는 같은 주제는 앞의 하나만
    rows.sort(key=lambda r: (r["seen"]), reverse=True)
    rows.sort(key=lambda r: ("due" not in r, -LEVEL.get(r["level"], 0)))
    out: list[dict] = []
    for r in rows:
        k = _keys(r["text"])
        if any(r["topic"] == o["topic"] and "due" in r and r.get("due") == o.get("due") for o in out):   # 같은 달의 같은 주제는 하나로
            continue
        if any(r["topic"] == o["topic"] and len(k & _keys(o["text"])) >= max(2, 0.45 * min(len(k), len(_keys(o["text"])))) for o in out):
            continue
        out.append(r)
    return {"updated": today.isoformat(), "items": out[:CAP]}


def write_todos(data_dir: Path, today: date) -> dict:
    r = build_todos(data_dir, today)
    (Path(data_dir) / "todos.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return r


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent / "web" / "public" / "data"
    for x in write_todos(root, date.fromisoformat(json.loads((root / "latest.json").read_text(encoding="utf-8"))["date"]))["items"]:
        print(x.get("due", "-"), x["topic"], x["level"], x["seen"], "|", x["text"], "|", x.get("text_en", "")[:70])
