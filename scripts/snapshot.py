"""선별 스냅샷: 그날 AI 선별에 들어간 후보 전체(원문 정보 + AI 판단)와 단계별 기록.

web/public/data/selection/YYYY-MM-DD.json.gz 에 남기고 keep_days(기본 30)일 뒤 지운다. AI 를 쓰지 않는다.
- scorecard.py: 지난 7일 스냅샷으로 선별 성적표(AI 채점 비율·약한 기사·사건사고 비중·생활 주제 등)
- replay.py:    스냅샷으로 AI 없이 지면 구성만 다시 돌려 본다 (가중치·규칙을 바꾼 뒤 비교)
- rerank.py:    AI 선별이 실패해 규칙으로 고른 날, 스냅샷 후보를 다시 채점해 지면을 다시 구성 (뉴스를 다시 모으지 않음)
"""
from __future__ import annotations

import gzip
import io
import json
from datetime import date, timedelta
from pathlib import Path

from common import log

KEEP_DAYS = 30


def path_for(data_dir: Path | str, day: str) -> Path:
    return Path(data_dir) / "selection" / f"{day}.json.gz"


def build(day: str, stats: dict, rank_failed: bool, generated_at: str = "") -> dict:
    return {"date": day, "generated_at": generated_at, "rank_failed": bool(rank_failed),
            "funnel": stats.get("funnel", {}), "rank": stats.get("rank", {}), "chosen": stats.get("chosen", {}),
            "covered": stats.get("covered", []), "candidates": stats.get("candidates", [])}


def write(data_dir: Path | str, day: str, snap: dict, keep_days: int = KEEP_DAYS) -> Path:
    """gzip 으로 저장 (내용이 같으면 파일도 같도록 mtime 0 — 불필요한 커밋 차이 방지)."""
    p = path_for(data_dir, day)
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=9) as gz:
        gz.write(raw)
    p.write_bytes(buf.getvalue())
    prune(data_dir, day, keep_days)
    log.info("selection snapshot: %s (%d candidates, %d KB)", p.name, len(snap.get("candidates", [])), len(buf.getvalue()) // 1024)
    return p


def load(data_dir: Path | str, day: str) -> dict | None:
    p = path_for(data_dir, day)
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except Exception as e:  # noqa: BLE001
        log.warning("selection snapshot %s unreadable: %s", p.name, e)
        return None


def prune(data_dir: Path | str, today: str, keep_days: int = KEEP_DAYS) -> None:
    d = Path(data_dir) / "selection"
    if not d.is_dir():
        return
    cutoff = (date.fromisoformat(today) - timedelta(days=keep_days)).isoformat()
    for p in d.glob("*.json.gz"):
        if p.name[:10] < cutoff:
            p.unlink(missing_ok=True)


def recent_days(data_dir: Path | str, today: str, span: int = 7) -> list[str]:
    d0 = date.fromisoformat(today)
    return [x for x in ((d0 - timedelta(days=i)).isoformat() for i in range(span)) if path_for(data_dir, x).exists()]
