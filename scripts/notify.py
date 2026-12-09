"""알림(선택): Telegram Bot / Gmail SMTP. 비밀값은 환경변수(GitHub Secrets)에서만 읽는다."""
from __future__ import annotations

import json
import os
import smtplib
from datetime import date, timedelta
from pathlib import Path
from email.message import EmailMessage

import httpx

from common import log


def uv_grade(u: float) -> str:
    """WHO 자외선 지수 등급 (화면 home-extra.ts 의 UV() 와 같은 구간)"""
    return "낮음" if u < 3 else "보통" if u < 6 else "높음" if u < 8 else "매우 높음" if u < 11 else "위험"

def compose(brief: dict, cfg: dict) -> str:
    """알림 본문. 구성은 config.yaml 의 notify.content 로 고른다(기본값은 이전과 같은 전체 구성).
    sections: 알림에 넣을 섹션 키 목록(없으면 전체, 한국 정치 제외) / immigration_alerts / high_impact(영향 큰 기사 제목) / status_note(품질 저하 안내) / weather_fx"""
    c = (cfg.get("notify") or {}).get("content") or {}
    want = c.get("sections")
    lines = [f"☀️ Daily Brief {brief['date']}"]
    meta = brief.get("meta") or {}
    if c.get("status_note", True) and meta.get("degraded"):
        lines.append("⚠️ AI 요약이 일부 실패해 원문 중심으로 나갔어요 (자동 재시도 예정)")
    alerts = meta.get("alerts") or []
    if alerts and c.get("immigration_alerts", True):
        lines.append("🚨 이민 알림")
        lines.extend(f"  - {a['text']}" for a in alerts[:5])
    if c.get("high_impact", False):
        high = [it for sec in brief["sections"].values() for it in sec["items"] if (it.get("impact") or {}).get("level") == "high"][:3]
        if high:
            lines.append("🎯 내게 영향 큰 소식")
            lines.extend(f"  - {it['title_ko']}" for it in high)
    for key, sec in brief["sections"].items():
        if key == "kr_politics" and not want:  # 정치는 앱에서 켠 사람만 보도록 알림에서도 제외
            continue
        if want and key not in want:
            continue
        if sec["items"]:
            country = ("세계 " if key in ("kr_world", "kr_tech") else "한국 " if key.startswith("kr_") else "오클랜드 " if key.startswith("akl_")
                       else "" if key in ("nz_auckland", "nz_immigration") else "뉴질랜드 ")
            lines.append(f"• {country}{sec['label']}: {sec['briefing']}")
    ex = brief.get("extras") or {}
    if c.get("weather_fx", True):
        if ex.get("nzd_krw"):
            lines.append(f"💱 1 NZD = {ex['nzd_krw']:,}원")
        w = ex.get("auckland_weather")
        if w:
            uv = w.get("uv")
            uv_txt = f" · 자외선 {round(uv)}({uv_grade(uv)})" if isinstance(uv, (int, float)) else ""
            lines.append(f"🌤 오클랜드 {w['min']}~{w['max']}°C {w['desc']}{uv_txt}")
    if c.get("hub_digest", False):
        lines.extend(hub_digest(brief, cfg))
    lines.append(cfg["output"]["app_url"])
    return "\n".join(lines)


HUB = "https://dkwo284-max.github.io"


def _get_json(url: str) -> dict | None:
    try:
        r = httpx.get(url, timeout=15, headers={"User-Agent": "DailyBrief-notify/1.0 (personal news digest)"})
        return r.json() if r.status_code == 200 else None
    except Exception:  # noqa: BLE001 — 허브 요약은 덤이라 실패해도 알림은 나감
        return None


def hub_digest(brief: dict, cfg: dict, fetch=_get_json) -> list[str]:
    """My Hub 하루 요약: FX 방향·최근 7일 INZ 공식 페이지 변경·최근 3일 새 13F. 개인 값(목표 환율·프로필)은 기기에만 있어 넣지 않는다."""
    out: list[str] = []
    today = date.fromisoformat(brief["date"])
    fx = fetch(f"{HUB}/FX_Radar/data/fx.json") or {}
    k, sg = (fx.get("pairs") or {}).get("KRW") or {}, fx.get("signal") or {}
    if k.get("last") and sg:
        out.append(f"💱 FX: NZD/KRW {k['last']:.2f} · 한국→NZ {sg.get('to_nz', '—')} · NZ→한국 {sg.get('to_kr', '—')}")
    try:
        inz = json.loads((Path(cfg["output"]["data_dir"]) / "inz-changes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        inz = {}
    since = (today - timedelta(days=7)).isoformat()
    for e in sorted((x for x in inz.get("entries") or [] if x.get("date", "") >= since), key=lambda x: x["date"], reverse=True)[:3]:
        f = (e.get("facts") or [{}])[0]
        detail = f"{f['name']}: {f['before']} → {f['after']}" if f.get("name") else (e.get("summary_ko") or "내용 변경")
        out.append(f"🛂 INZ {e['date'][5:]} {e.get('label', '')} — {detail}")
    wh = fetch(f"{HUB}/Whale_Radar/data/dashboard.json") or {}
    names = {i.get("id"): i.get("name") for i in wh.get("investors") or []}
    recent = [a for a in (wh.get("season") or {}).get("arrived") or [] if a.get("filed", "")[:10] >= (today - timedelta(days=3)).isoformat()]
    if recent:
        out.append(f"🐋 새 13F {len(recent)}명: {', '.join(names.get(a['id'], a['id']) for a in recent[:4])}")
    if out:
        out.insert(0, "🧭 My Hub 요약")
    return out


def send_telegram(text: str) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        log.warning("telegram enabled but TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID not set")
        return
    r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                   data={"chat_id": chat, "text": text, "disable_web_page_preview": "true"}, timeout=20)
    if r.status_code >= 400:  # raise_for_status() 메시지에는 토큰이 든 URL이 찍히므로 직접 처리
        raise RuntimeError(f"telegram HTTP {r.status_code}: {r.text[:200]}")
    log.info("telegram sent")


def send_email(subject: str, text: str) -> None:
    user, pw, to = (os.environ.get(k) for k in ("SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"))
    if not (user and pw and to):
        log.warning("email enabled but SMTP_USER/SMTP_PASSWORD/EMAIL_TO not set")
        return
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(text)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)
    log.info("email sent")


def notify(brief: dict, cfg: dict) -> None:
    n = cfg.get("notify", {})
    text = compose(brief, cfg)
    for name, enabled, fn in (
        ("telegram", n.get("telegram", {}).get("enabled"), lambda: send_telegram(text)),
        ("email", n.get("email", {}).get("enabled"), lambda: send_email(f"Daily Brief {brief['date']}", text)),
    ):
        if not enabled:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001 — 알림 실패로 브리핑 생성이 실패 처리되지 않게
            log.error("%s notify failed: %s", name, e)


def notify_text(subject: str, text: str, cfg: dict) -> None:
    """브리핑이 아닌 일반 알림(예: 레저 요금 변경). config 의 notify 설정(텔레그램·이메일)을 따른다."""
    n = cfg.get("notify", {})
    for name, enabled, fn in (
        ("telegram", n.get("telegram", {}).get("enabled"), lambda: send_telegram(text)),
        ("email", n.get("email", {}).get("enabled"), lambda: send_email(subject, text)),
    ):
        if not enabled:
            continue
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log.error("%s notify failed: %s", name, e)
