"""Shared config loading, data model and time helpers."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.yaml"

log = logging.getLogger("brief")


def load_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for feed in cfg.get("feeds", []):
        feed.setdefault("enabled", True)
        feed.setdefault("fallbacks", [])
        feed.setdefault("google_news", False)
        if feed["section"] not in cfg["sections"]:
            raise ValueError(f"feed {feed['id']}: unknown section {feed['section']}")
    return cfg


def tz(cfg: dict) -> ZoneInfo:
    return ZoneInfo(cfg.get("timezone", "Asia/Seoul"))


def now_local(cfg: dict) -> datetime:
    return datetime.now(timezone.utc).astimezone(tz(cfg))


# 구글 뉴스가 언론사 이름 자리에 주소를 넣어 줄 때 쓰는 이름 (이름이 확실한 곳만 — 모르면 짧은 주소로)
OUTLETS = {"franklintimes.co.nz": "Franklin Times", "futurefive.co.nz": "FutureFive", "dt.co.kr": "디지털타임스", "decenter.kr": "디센터",
           "news.sbs.co.kr": "SBS 뉴스", "sbs.co.kr": "SBS", "nzherald.co.nz": "NZ Herald", "stuff.co.nz": "Stuff", "rnz.co.nz": "RNZ", "1news.co.nz": "1News"}


def outlet_name(name: str) -> str:
    """언론사 이름이 'https://awaaz.co.nz/' 처럼 주소로 오면 이름(아는 곳) 또는 짧은 주소로 바꾼다. 'Interest.co.nz' 같은 진짜 이름은 그대로."""
    raw = (name or "").strip()
    host = re.sub(r"^(?:www\d?|m)\.", "", re.sub(r"^https?://", "", raw, flags=re.I), flags=re.I).split("/")[0].strip()
    if not re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", host, re.A):
        return raw
    known = OUTLETS.get(host.lower())
    if raw == host:   # 접두사가 없던 이름: 아는 소문자 주소만 바꾼다
        return known if known and host == host.lower() else raw
    return known or host.lower()


@dataclass
class Source:
    name: str
    url: str

    def to_dict(self) -> dict:
        return {"name": self.name, "url": self.url}


@dataclass
class Article:
    """One story. After dedupe an Article may carry several sources."""

    id: str
    section: str
    title: str
    url: str
    source: str
    published: datetime | None
    description: str = ""
    feed_id: str = ""
    publisher_domain: str = ""  # 실제 언론사 도메인 (Google News 는 <source url>, 그 외는 기사 링크)
    extra_sources: list[Source] = field(default_factory=list)
    # filled by rank.py
    score: float = 0.0
    is_immigration: bool = False
    is_auckland: bool = False   # 오클랜드 지역 소식인지 (NZ 기사만)
    same_as: str = ""           # AI 가 같은 사건이라고 판단한 다른 기사 id
    related: list[str] = field(default_factory=list)  # 하나로 묶인 관련 기사 제목 (요약 입력용)
    merged_ids: list[str] = field(default_factory=list)  # 이 카드로 합쳐진 다른 기사 id (탭 간 중복 제거용)
    radar_score: int = 0        # 이민 레이더 관련도 0~10 (독자 프로필 기준, NZ 기사만)
    junk: bool = False          # 개인 사연·매물·광고성 기사 (AI 판단) → 제외
    category: str = ""          # 뉴질랜드 전국 기사 분류: society | education | economy | politics
    kind: str = ""              # 기사 성격: incident(사건사고·범죄) | weather(날씨·기상 특보) | other — 한 섹션 쏠림 제한용
    akl_topic: str = ""         # 오클랜드 기사 주제: life | health | education | safety | property | local(동네: 시의회·교통 변경·행사·커뮤니티)
    tone: str = ""              # 기사 논조: positive(좋은 소식) | neutral | negative — 탭마다 좋은 소식 칸 보장·'좋은 소식' 표시용
    axes: list[int] = field(default_factory=list)  # AI 4축 [관련, 범위, 새로움, 쓸모] 각 0~3 (규칙 대체면 빈 목록)
    priority: float = 0.0       # 정렬 점수 0~100: 중요도×10 + 4축 가감 (규칙 대체는 상한 65). 지면 구성·동점 처리에 사용
    scored_by: str = ""         # "ai" | "rules" — 측정용 (규칙 대체 비율)
    pinned: bool = False        # 이민성 공식 발표(imm_live.add_official): AI 채점이 낮거나 실패해도 이민 레이더 자리를 보장
    # transient: article body excerpt used only as summary input, never written out
    excerpt: str = ""

    @property
    def sources(self) -> list[Source]:
        seen, names, out = set(), set(), []
        for s in [Source(self.source, self.url), *self.extra_sources]:
            if s.url in seen or s.name in names:  # 같은 언론사의 다른 URL 은 첫 번째만 표시
                continue
            seen.add(s.url)
            names.add(s.name)
            out.append(s)
        return out


def finite(obj):
    """JSON 에 NaN·Infinity 가 들어가면 브라우저가 파일을 못 읽으므로 None 으로 바꾼다."""
    import math

    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: finite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [finite(v) for v in obj]
    return obj
