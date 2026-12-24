// 홈 화면 추가 카드: 오늘의 숫자 · 이어지는 이슈 타임라인 · 주간 날씨 · 생활비 대시보드 · 한국↔뉴질랜드 같은 주제 · 오늘 치안과 내 동네 거리 ·
// 주제 흐름 히트맵 · 3분 읽기. 모두 이미 만들어진 브리핑·데이터 파일만 읽는다 (AI 요청 없음).
import { loadIncidents, pinned, placeLabel } from "./crimemap";
import { km, loadGP } from "./gpmap";
import type { Brief, Item, SectionKey, WeatherAlert } from "./types";
import { prepPair, type Guide, type Guides } from "./prep";
import { EN } from "./ui";

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
export interface Row { it: Item; key: SectionKey; tab: string }

const safe = (u: string) => (/^https?:\/\//i.test(u) ? u : "#");
const md = (d: string) => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
const a = (h: H, url: string, text: string) => h("a", { href: safe(url), target: "_blank", rel: "noopener noreferrer" }, text);
const card = (h: H, id: string, title: string, ...children: (Node | string | null | undefined)[]) =>
  h("section", { class: "home-card", "aria-labelledby": id }, h("h2", { id }, title), ...children);

// ── 오늘의 숫자 ──
const NUM_RE = /(약\s?)?\d[\d,.]*\s?(?:%|퍼센트|억\s?(?:달러|원)?|조\s?(?:달러|원)?|만\s?(?:명|달러|원|건|가구)?|달러|원|명|건|배|가구)/;
/** 기사에서 핵심 수치 하나: AI 가 뽑은 figure 가 있으면 그것, 없으면 요약 첫 두 줄에서 단위가 붙은 첫 숫자 */
export function figureOf(it: Item): { v: string; l: string } | null {
  if (it.figure?.v && it.figure.l) return it.figure;
  for (const line of it.summary_ko.slice(0, 2)) {
    const m = line.match(NUM_RE);
    if (m) return { v: m[0].replace(/\s+/g, " ").trim(), l: it.tags[0] ?? "" };
  }
  return null;
}
/** 오늘의 숫자는 오클랜드·뉴질랜드(이민 포함) 기사로만 만든다 — 한국 뉴스(kr_*)는 제외 */
const nzOnly = (x: Row) => !x.key.startsWith("kr_");
export function numbersCard(h: H, rows: Row[]): HTMLElement | null {
  const picked: { f: { v: string; l: string }; it: Item }[] = [];
  for (const { it } of [...rows].filter((x) => !x.it.carried_from && nzOnly(x)).sort((x, y) => y.it.importance - x.it.importance)) {
    const f = figureOf(it);
    if (f && !picked.some((p) => p.f.v === f.v)) picked.push({ f, it });
    if (picked.length === 3) break;
  }
  if (!picked.length) return null;
  return card(h, "hm-num", "🔢 오늘의 숫자", h("div", { class: "num-tiles" }, ...picked.map(({ f, it }) =>
    h("a", { class: "num-tile", href: safe(it.sources[0]?.url ?? "#"), target: "_blank", rel: "noopener noreferrer" },
      h("b", {}, f.v), f.l ? h("span", { class: "num-l" }, f.l) : null, h("small", {}, it.title_ko)))));
}

// ── 이어지는 이슈 타임라인 ──
export interface WeekThread { title_ko: string; days: number; steps?: { date: string; title_ko: string; url: string }[] }
/** 오늘 기사에 붙은 지난 보도(AI 가 확인한 흐름)를 먼저, 모자라면 최근 7일 규칙 기반 묶음(weekly.json)으로 채운다 */
export function threadsCard(h: H, brief: Brief, rows: Row[], week: WeekThread[] = []): HTMLElement | null {
  type Step = { date: string; title: string; url: string };
  const list: { steps: Step[]; changed?: string }[] = rows.filter((x) => (x.it.timeline?.length ?? 0) >= 1 && !x.it.carried_from)
    .sort((x, y) => (y.it.timeline!.length - x.it.timeline!.length) || (y.it.importance - x.it.importance)).slice(0, 3)
    .map(({ it }) => ({ changed: it.changed, steps: [...(it.timeline ?? []).slice(-4).map((t) => ({ date: t.date, title: t.title_ko, url: t.url })),
      { date: brief.date, title: it.title_ko, url: it.sources[0]?.url ?? "" }] }));
  const recentDay = new Date(Date.parse(brief.date) - 2 * 864e5).toISOString().slice(0, 10);
  for (const t of week) {
    if (list.length >= 3) break;
    const steps = (t.steps ?? []).filter((s) => s.date <= brief.date);
    if (steps.length < 2 || steps[steps.length - 1].date < recentDay) continue;  // 최근 이틀 안에 이어진 이슈만
    if (list.some((l) => l.steps.some((s) => steps.some((x) => x.url && x.url === s.url)))) continue;
    list.push({ steps: steps.slice(-5).map((s) => ({ date: s.date, title: s.title_ko, url: s.url })) });
  }
  if (!list.length) return null;
  return card(h, "hm-thr", "🧵 이어지는 이슈", h("p", { class: "muted" }, "며칠째 이어지는 소식의 흐름이에요. 제목을 누르면 그날 기사로 갑니다."),
    ...list.map(({ steps, changed }) => h("div", { class: "thr" }, h("ol", { class: "thr-line" }, ...steps.map((s, i) => {
      const now = i === steps.length - 1;
      return h("li", { class: now ? "now" : "" }, h("span", { class: "thr-d" }, s.date === brief.date ? "오늘" : md(s.date)), h("i", { "aria-hidden": "true" }), s.url ? a(h, s.url, s.title) : h("span", {}, s.title));
    })), changed ? h("p", { class: "thr-ch" }, h("strong", {}, "달라진 점 "), changed) : null)));
}

// ── 주간 날씨 ──
const WICON = (c: number) => (c <= 1 ? "☀️" : c === 2 ? "🌤" : c === 3 ? "☁️" : c <= 48 ? "🌫" : c <= 67 ? "🌧" : c <= 77 ? "❄️" : c <= 82 ? "🌦" : "⛈");
const uvStep = (u: number) => (u < 3 ? 0 : u < 6 ? 1 : u < 8 ? 2 : u < 11 ? 3 : 4);
const uvKo = (u: number) => ["낮음", "보통", "높음", "매우 높음", "위험"][uvStep(u)];   // 말풍선 문장은 사전이 통째로 옮긴다
export const UV = (u: number) => (EN ? ["Low", "Moderate", "High", "Very high", "Extreme"][uvStep(u)] : uvKo(u));
/** 자외선 색: 러닝·야외 활동 좋음(초록, UV 1 이하) → 노랑(4~5) → 주황(7) → 외출 자제(빨강, 9 이상), 값에 따라 이어지는 그라데이션 (색상환 각도) */
export const uvHue = (u: number) => Math.max(0, Math.min(135, 135 - (Math.round(u) - 1) * 17));
/** 야외 활동 한마디 */
export const uvAdvice = (u: number) => (u < 3 ? "러닝·야외 활동 좋음" : u < 6 ? "선크림 바르면 야외 활동 괜찮음" : u < 8 ? "한낮 러닝은 피하세요" : "한낮 외출 자제");
/** 상단 날씨 알약용: ' · UV 9' (값에 따라 초록→빨강) */
export function uvPill(h: H, u: number | null | undefined): HTMLElement | null {
  if (u == null) return null;
  return h("span", { class: "uvp", style: `--uvh:${uvHue(u)}` }, " · ", h("b", {}, `UV ${Math.round(u)}`));
}
export const uvTitle = (u: number | null | undefined) => (u == null ? "" : ` · 자외선 ${Math.round(u)} (${uvKo(u)}) · ${uvAdvice(u)}`);
/** [13,14,15,19] → "13~16시, 19~20시" */
export function hourRanges(hs: number[]): string {
  const out: string[] = [];
  let s = -1, p = -2;
  for (const x of [...hs, 99]) {
    if (x !== p + 1) { if (s >= 0) out.push(`${s}~${p + 1}시`); s = x; }
    p = x;
  }
  return out.join(", ");
}
export interface LiveWx { uvNow?: number; uvHours?: Record<string, (number | null)[]> }
const UV_COLOR = (u: number) => `hsl(${uvHue(u)} 72% 46%)`;
/** 오클랜드 현재 날짜(YYYY-MM-DD)·시(0~23) */
function nzNow(): { date: string; hour: number } {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "Pacific/Auckland", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", hourCycle: "h23" })
    .formatToParts(new Date()).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, hour: +p.hour % 24 };
}
const H0 = 6, H1 = 20; // 시간대 그래프 범위(6~20시) — 그 밖은 자외선이 거의 0

/** 경보·주의보라고 나온 것만 특보로 본다 (가뭄·더위 기사 같은 날씨 소식은 아님) */
export const isWarning = (x: WeatherAlert): boolean => /경보|주의보|특보/.test(x.title_ko) || /\b(warnings?|watch(es)?|alerts?)\b/i.test(x.title_en ?? "");

/** 기상 특보 한 줄: 뉴스 목록 대신 날씨 카드에. 오클랜드 특보가 먼저, 나머지는 '외 N건'을 눌러 펼친다. */
export function weatherAlerts(h: H, list: WeatherAlert[]): HTMLElement | null {
  const items = [...list].filter((x) => x.title_ko && x.sources?.length).sort((x, y) => Number(!!y.auckland) - Number(!!x.auckland));
  if (!items.length) return null;
  // 특보가 아닌 기사는 '날씨 소식'. 규칙으로 옮긴 제목에는 영어 원문을 붙인다
  const line = (x: WeatherAlert) => h("span", { class: "wxa-line" }, h("b", {}, x.auckland ? (isWarning(x) ? "오클랜드 특보" : "오클랜드 날씨") : isWarning(x) ? "기상 특보" : "날씨 소식"), " ",
    h("a", { href: safe(x.sources[0].url), target: "_blank", rel: "noopener noreferrer", title: (x.summary_ko ?? []).join(" ") }, `${x.title_ko} ↗`),
    x.rule && x.title_en && x.title_en !== x.title_ko ? h("small", { class: "wxa-en", lang: "en" }, x.title_en) : null);
  const [first, ...rest] = items;
  if (!rest.length) return h("div", { class: `wxa${first.auckland ? " akl" : ""}`, role: "note" }, h("span", { class: "wxa-i", "aria-hidden": "true" }, isWarning(first) ? "⚠️" : "🌦"), line(first));
  return h("div", { class: `wxa${first.auckland ? " akl" : ""}`, role: "note" }, h("span", { class: "wxa-i", "aria-hidden": "true" }, isWarning(first) ? "⚠️" : "🌦"),
    h("details", { class: "wxa-more" }, h("summary", {}, line(first), h("span", { class: "wxa-n" }, ` 외 ${rest.length}건 ▾`)),
      ...rest.map((x) => h("p", {}, line(x)))));
}

export function weatherCard(h: H, brief: Brief, liveWx?: () => LiveWx | null): HTMLElement | null {
  const w = brief.extras?.auckland_weather;
  const alerts = weatherAlerts(h, brief.extras?.weather_alerts ?? []);
  if (!w?.days?.length) return alerts ? card(h, "hm-wx", "🌤 오클랜드 주간 날씨", alerts) : null;
  const days = w.days;
  const lo = Math.min(...days.map((d) => d.min)), hi = Math.max(...days.map((d) => d.max)), span = Math.max(1, hi - lo);
  const dow = (d: string) => "일월화수목금토"[new Date(d + "T00:00:00").getDay()];
  const dowCell = (d: string) => (EN ? ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][new Date(d + "T00:00:00").getDay()] : dow(d));   // 한 글자 요일(월)은 사전이 "달"로 읽는다
  const chips: string[] = [];
  if (w.rain_hours?.length) chips.push(`☔ 비 올 가능성 높은 시간 ${hourRanges(w.rain_hours)}`);
  else if (w.rain_chance != null) chips.push(w.rain_chance >= 50 ? `☔ 강수 확률 ${w.rain_chance}%` : "☂️ 오늘은 비 걱정 적음");
  if (w.wind != null) chips.push(`💨 최대 풍속 ${Math.round(w.wind)}km/h${w.wind >= 40 ? " · 강풍 주의" : ""}`);
  const best = [...days.slice(1)].filter((d) => (d.rain_chance ?? 0) < 40).sort((x, y) => y.max - x.max)[0];
  if (best) chips.push(`🏖 야외 활동 추천 ${dow(best.date)}요일 (${best.max}°, 비 ${best.rain_chance ?? 0}%)`);

  let sel: string | null = null; // null = 지금(실시간), 날짜 = 그날 시간대별
  const hoursOf = (date: string) => liveWx?.()?.uvHours?.[date] ?? days.find((d) => d.date === date)?.uv_hours ?? null;
  const panel = h("div", { class: "uvx", "aria-live": "polite" });
  const cells: HTMLElement[] = [];

  const summary = (hrs: (number | null)[]) => {
    const vals = hrs.map((v) => v ?? 0), peak = Math.max(...vals), at = vals.indexOf(peak);
    const strong = vals.map((v, i) => (v >= 6 ? i : -1)).filter((i) => i >= 0);
    return { peak, at, txt: EN ? `peak ${Math.round(peak)} at ${at}:00` + (strong.length ? ` · 6+ at ${hourRanges(strong).replace(/~/g, "–").replace(/시/g, ":00")} — shade, sunscreen, hat` : " · below 6 all day")
      : `최고 ${Math.round(peak)} (${at}시)` + (strong.length ? ` · 6 이상 ${hourRanges(strong)} — 그늘·선크림·모자` : " · 종일 6 미만") };
  };

  function nowView(): void {
    const now = nzNow(), lv = liveWx?.() ?? null;
    const todayHrs = hoursOf(now.date);
    let v: number | null = lv?.uvNow ?? null, src = "실시간";
    if (v == null && todayHrs) { v = todayHrs[now.hour] ?? null; src = "이 시간 예보"; }
    const today = days.find((d) => d.date === now.date);
    if (v == null) { // 지난 브리핑: 실시간 대신 그날 최고치
      const u = days[0].uv;
      panel.replaceChildren(u == null ? "" : h("p", { class: "uvx-now" }, h("span", { class: "uvx-lbl" }, "🕶 자외선 최고"), h("b", { class: "uvx-v", style: `--uv:${UV_COLOR(u)}` }, String(Math.round(u))), h("span", { class: "uvx-g" }, UV(u)),
        h("span", { class: "uvx-adv", style: `--uvh:${uvHue(u)}` }, uvAdvice(u))),
        h("p", { class: "uvx-hint" }, "요일을 누르면 시간대별 자외선을 볼 수 있어요"));
      return;
    }
    const sum = todayHrs ? summary(todayHrs) : null;
    panel.replaceChildren(
      h("p", { class: "uvx-now" }, h("span", { class: "uvx-lbl" }, "🕶 지금 자외선"), h("b", { class: "uvx-v", style: `--uv:${UV_COLOR(v)}` }, String(Math.round(v))),
        h("span", { class: "uvx-g" }, UV(v)), h("span", { class: "uvx-adv", style: `--uvh:${uvHue(v)}` }, uvAdvice(v)), h("small", { class: "uvx-src" }, `${src} · ${now.hour}시`)),
      h("p", { class: "uvx-sub" }, sum ? `오늘 ${sum.txt}` : today?.uv != null ? `오늘 최고 ${Math.round(today.uv)}` : "", v >= 6 ? h("b", {}, " · 지금 선크림 필수") : null),
      h("p", { class: "uvx-hint" }, "요일을 누르면 시간대별 자외선을 볼 수 있어요"));
  }

  function dayView(date: string): void {
    const hrs = hoursOf(date), d = days.find((x) => x.date === date)!, now = nzNow();
    const back = h("button", { class: "uvx-x", type: "button", "aria-label": "지금 자외선으로 돌아가기" }, "지금 ✕");
    back.addEventListener("click", () => pick(null));
    const head = h("div", { class: "uvx-head" }, h("b", {}, `🕶 ${date === now.date ? "오늘" : dow(date) + "요일"} ${md(date)} 시간대별 자외선`), back);
    if (!hrs) { panel.replaceChildren(head, h("p", { class: "uvx-sub" }, d.uv != null ? `이 날은 시간대별 자료가 없어요 · 최고 ${Math.round(d.uv)} (${UV(d.uv)})` : "이 날은 자외선 자료가 없어요")); return; }
    const sum = summary(hrs), top = Math.max(10, sum.peak);
    const pct = (v: number) => Math.max(v > 0 ? 3 : 0, v / top * 100).toFixed(1);
    const cap = h("p", { class: "uvx-cap" }, "막대를 누르면 그 시간 값이 보여요");
    const plot = h("div", { class: "uvx-plot", role: "img", "aria-label": `${md(date)} 시간대별 자외선 ${sum.txt}` },
      h("span", { class: "uvx-th", style: `bottom:${(6 / top * 100).toFixed(1)}%` }, h("em", {}, "6")));
    for (let hr = H0; hr <= H1; hr++) {
      const v = hrs[hr] ?? 0, isNow = date === now.date && hr === now.hour;
      const col = h("span", { class: `uvx-c${isNow ? " now" : ""}`, title: `${hr}시 자외선 ${v} (${UV(v)})` },
        h("i", { style: `height:${pct(v)}%;background:${UV_COLOR(v)}` }),
        hr === sum.at || isNow ? h("span", { class: "uvx-n", style: `bottom:calc(${pct(v)}% + 2px)` }, String(Math.round(v))) : null,
        h("span", { class: "uvx-h" }, hr % 3 === 0 ? `${hr}` : isNow ? "지금" : ""));
      col.addEventListener("click", () => { cap.textContent = `${hr}시 자외선 ${v} (${UV(v)}) · ${uvAdvice(v)}`; });
      plot.append(col);
    }
    panel.replaceChildren(head, plot, h("p", { class: "uvx-sub" }, sum.txt), cap);
  }

  function pick(date: string | null): void {
    sel = date;
    cells.forEach((c) => { const on = c.dataset.date === sel; c.classList.toggle("sel", on); c.setAttribute("aria-pressed", String(on)); });
    if (sel) dayView(sel); else nowView();
  }

  const strip = h("div", { class: "wx", role: "group", "aria-label": "요일을 누르면 그날 시간대별 자외선" }, ...days.map((d, i) => {
    const c = h("div", { class: `wx-d${i === 0 ? " today" : ""}`, role: "button", tabindex: "0", "aria-pressed": "false", "data-date": d.date,
      title: `${md(d.date)} ${d.desc} ${d.min}~${d.max}° 강수 ${d.rain_chance ?? "?"}%${uvTitle(d.uv)} — 누르면 시간대별 자외선` },
      h("span", { class: "wx-w" }, i === 0 ? "오늘" : dowCell(d.date)), h("span", { class: "wx-i", "aria-hidden": "true" }, WICON(d.code)),
      h("span", { class: "wx-bar", "aria-hidden": "true" }, h("i", { style: `top:${((hi - d.max) / span * 100).toFixed(1)}%;bottom:${((d.min - lo) / span * 100).toFixed(1)}%` })),
      h("span", { class: "wx-t" }, h("b", {}, `${d.max}°`), ` ${d.min}°`), h("span", { class: `wx-r${(d.rain_chance ?? 0) >= 50 ? " wet" : ""}` }, d.rain_chance != null ? `${d.rain_chance}%` : ""),
      h("span", { class: `wx-uv${d.uv != null ? " uvc" : ""}`, style: d.uv != null ? `--uvh:${uvHue(d.uv)}` : "" }, d.uv != null ? `UV ${Math.round(d.uv)}` : ""));
    const go = () => pick(sel === d.date ? null : d.date);
    c.addEventListener("click", go);
    c.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    cells.push(c);
    return c;
  }));
  pick(null);
  // 실시간 값이 새로 오면(1분 자동 갱신) '지금' 화면을 다시 그린다
  const onLive = () => { if (!panel.isConnected) { window.removeEventListener("db:live", onLive); return; } if (!sel) nowView(); };
  window.addEventListener("db:live", onLive);

  return card(h, "hm-wx", "🌤 오클랜드 주간 날씨", alerts, strip, panel,
    h("ul", { class: "wx-chips" }, ...chips.map((c) => h("li", {}, c))),
    h("p", { class: "board-note" }, "막대는 최저~최고 기온, 아래 숫자는 강수 확률과 그날 최고 자외선(UV)이에요. 요일을 누르면 시간대별 자외선이 나와요. 출처: Open-Meteo."));
}

// ── 생활비 대시보드 ──
export function costsCard(h: H, brief: Brief, recent: Brief[] | null): HTMLElement | null {
  const ex = brief.extras ?? ({} as Brief["extras"]);
  const past = [...(recent ?? [])].filter((b) => b.date < brief.date).sort((x, y) => x.date.localeCompare(y.date))[0];
  const ago = past ? `${Math.round((Date.parse(brief.date) - Date.parse(past.date)) / 864e5)}일 전` : "";
  const tiles: HTMLElement[] = [];
  const tile = (icon: string, label: string, value: string, delta: string, cls: string, note: string) =>
    tiles.push(h("div", { class: "cost-tile" }, h("span", { class: "cost-l" }, `${icon} ${label}`), h("b", {}, value), delta ? h("small", { class: cls }, delta) : null, note ? h("small", { class: "muted" }, note) : null));
  const dir = (d: number, unit: string, digits = 0) => (d === 0 ? "변동 없음" : `${d > 0 ? "▲" : "▼"}${Math.abs(d).toFixed(digits)}${unit}`);
  const cls = (d: number) => (d > 0 ? "up" : d < 0 ? "down" : "flat");
  const rent = ex.living_costs?.rent;
  if (rent) tile("🏠", `오클랜드 중위 렌트 (${rent.month})`, `주 $${rent.median}`, rent.yoy_pct != null ? `1년 전보다 ${dir(rent.yoy_pct, "%", 1)}` : "", cls(rent.yoy_pct ?? 0), `한 달 약 $${Math.round(rent.median * 52 / 12).toLocaleString("en-NZ")}`);
  const f = ex.living_costs?.fuel?.petrol91, pf = past?.extras?.living_costs?.fuel?.petrol91;
  if (f) {
    const d = pf ? Math.round((f.nzd_per_l - pf.nzd_per_l) * 100) : f.wow_cents ?? 0;
    tile("⛽", "휘발유 91", `$${f.nzd_per_l.toFixed(2)}/L`, `${pf ? ago : "지난주"}보다 ${dir(d, "센트")}`, cls(d), `50L 주유 약 $${(f.nzd_per_l * 50).toFixed(0)}${d ? ` (${d > 0 ? "+" : "−"}$${Math.abs(d * 0.5).toFixed(1)})` : ""}`);
  }
  if (ex.nzd_krw) {
    const p = past?.extras?.nzd_krw, d = p ? ex.nzd_krw - p : 0;
    tile("💱", "NZD/KRW", `${ex.nzd_krw.toLocaleString("ko-KR")}원`, p ? `${ago}보다 ${dir(d, "원", 1)}` : "", cls(d),
      p && d ? `1,000달러 환전 시 ${d > 0 ? "+" : "−"}${Math.abs(Math.round(d * 1000)).toLocaleString("ko-KR")}원` : "1뉴질랜드달러 기준");
  }
  const nz = ex.policy_rates?.rates?.NZ;
  if (nz) {
    const d = nz.previous != null ? nz.value - nz.previous : 0;
    tile("🏦", "NZ 기준금리 (OCR)", `${nz.value}%`, nz.previous != null ? `직전 ${nz.previous}% → ${dir(d, "%p", 2)}` : "", cls(d), nz.changed_on ? `${nz.changed_on} 변경` : "");
  }
  if (tiles.length < 2) return null;
  return card(h, "hm-cost", "💸 생활비 한눈에", h("div", { class: "cost-tiles" }, ...tiles),
    h("p", { class: "board-note" }, "렌트는 Tenancy Services 신규 보증금 기준, 유가는 MBIE 전국 평균이에요. ▲는 올랐다(부담 증가)는 뜻이고, 환율 ▲는 원화로 바꿀 때 유리합니다."));
}

// ── 한국 ↔ 뉴질랜드 같은 주제 ──
const PAIR_TOPICS = ["금리", "부동산", "주거", "렌트", "물가", "환율", "고용", "임금", "교육", "의료", "이민", "비자", "증시", "기술", "교통", "재난", "날씨", "치안", "안보"];
// 태그 말고 섹션·같은 뜻 태그로도 짝을 찾는 주제 (한국 부동산 칸 ↔ 오클랜드 부동산 칸 등)
const PAIR_EXTRA: Record<string, { tags: string[]; kr?: SectionKey[]; nz?: SectionKey[] }> = {
  부동산: { tags: ["집값", "주택", "아파트", "전세", "주거"], kr: ["kr_realestate"], nz: ["akl_property"] },
  안보: { tags: ["국방", "군사", "북한", "전쟁", "안보", "비상 대비", "사이버 공격", "해킹"] },
};
const PINNED = ["부동산", "안보"];   // 짝이 있으면 점수와 상관없이 먼저 보여 주는 주제
export function pairs(rows: Row[]): { topic: string; kr: Item; nz: Item }[] {
  const out: { topic: string; kr: Item; nz: Item }[] = [];
  const used = new Set<string>();
  for (const topic of PAIR_TOPICS) {
    const ex = PAIR_EXTRA[topic];
    const fit = (x: Row, side: "kr" | "nz") => x.it.tags.includes(topic) || !!ex?.tags.some((t) => x.it.tags.includes(t)) || !!ex?.[side]?.includes(x.key);
    const has = (x: Row, side: "kr" | "nz") => fit(x, side) && !x.it.carried_from && !used.has(x.it.id);
    const best = (side: "kr" | "nz") => rows.filter((x) => (side === "kr") === x.key.startsWith("kr_") && x.key !== "kr_world" && x.key !== "kr_tech" && has(x, side))
      .sort((x, y) => y.it.importance - x.it.importance)[0];
    const kr = best("kr"), nz = best("nz");
    if (kr && nz) {
      out.push({ topic, kr: kr.it, nz: nz.it });
      used.add(kr.it.id).add(nz.it.id);
    }
  }
  const score = (p: { topic: string; kr: Item; nz: Item }) => (PINNED.includes(p.topic) ? 100 : 0) + p.kr.importance + p.nz.importance;
  return out.sort((x, y) => score(y) - score(x)).slice(0, 4);
}
export function pairsCard(h: H, rows: Row[], guides: Guides | null = null, goSecurity?: () => void): HTMLElement | null {
  const ps = pairs(rows);
  const pg = guides ? prepPair(guides) : null;
  if (!ps.length && !pg) return null;
  const side = (flag: string, it: Item) => h("div", { class: "pair-side" }, h("span", { class: "pair-flag" }, flag), h("div", {}, h("strong", {}, it.sources[0] ? a(h, it.sources[0].url, it.title_ko) : it.title_ko), h("p", {}, it.summary_ko[0] ?? "")));
  const gSide = (g: Guide) => h("div", { class: "pair-side" }, h("span", { class: "pair-flag" }, g.flag),
    h("div", {}, h("strong", {}, g.days == null ? "며칠분인지 명시 없음" : `${g.days}일분${g.days_ideal ? ` (가능하면 ${g.days_ideal}일)` : ""} 자급 권고`), h("p", {}, `${g.agency} · 물 ${g.water} · 현금 ${g.cash}`)));
  const rowsEl = ps.map((p) => h("div", { class: "pair" }, h("span", { class: "pair-topic" }, p.topic), side("🇰🇷", p.kr), side("🇳🇿", p.nz)));
  if (pg) {
    const more = goSecurity ? h("button", { type: "button", class: "link-btn" }, `${guides!.countries.length}개국 비교 보기 ›`) : null;
    if (more && goSecurity) more.addEventListener("click", goSecurity);
    rowsEl.push(h("div", { class: "pair" }, h("span", { class: "pair-topic" }, "비상 대비"), gSide(pg.kr), gSide(pg.nz)));
    if (more) rowsEl.push(h("p", { class: "muted" }, "식량·물·현금을 며칠치 준비하라고 하나 — 세계 › 안보 ", more));
  }
  return card(h, "hm-pair", "🇰🇷↔🇳🇿 같은 주제, 두 나라", ...rowsEl);
}

// ── 오늘 치안: 내 동네에서 얼마나 떨어져 있나 ──
export async function safetyCard(h: H, brief: Brief, suburbs: string[], goTab: () => void): Promise<HTMLElement | null> {
  const [inc, gp] = await Promise.all([loadIncidents(), loadGP()]);
  if (!inc) return null;
  const all = inc.incidents.filter((e) => e.date === brief.date);
  const today = all.filter(pinned);  // 거리 계산은 장소가 확인된 사건만
  const loose = all.filter((e) => !pinned(e));
  if (!all.length) return null;
  const homes = suburbs.filter((s) => gp?.suburbs[s]).map((s) => [s, gp!.suburbs[s]] as const);
  const rows = today.map((e) => {
    const near = homes.map(([s, ll]) => ({ s, d: km(ll, e.latlon as [number, number]) })).sort((x, y) => x.d - y.d)[0];
    return { e, near };
  }).sort((x, y) => (x.near?.d ?? 999) - (y.near?.d ?? 999));
  const go = h("button", { type: "button", class: "link-btn" }, "지도에서 보기");
  go.addEventListener("click", goTab);
  const closest = rows[0]?.near;
  return card(h, "hm-safe", "🚓 오늘 치안 소식과 내 동네",
    h("p", {}, `오늘 장소가 확인된 사건 ${rows.length}건`, closest ? ` · 가장 가까운 곳은 ${closest.s}에서 약 ${closest.d.toFixed(closest.d < 10 ? 1 : 0)}km` : "",
      loose.length ? ` · 위치가 불확실한 사건 ${loose.length}건은 거리 계산에서 제외` : ""),
    h("ul", { class: "safe-list" }, ...rows.slice(0, 5).map(({ e, near }) => {
      const pct = near ? Math.max(4, Math.min(100, 100 - (near.d / 30) * 100)) : 0;
      return h("li", {}, h("span", { class: "safe-t" }, h("span", { class: `sev sev-${e.severity}` }, e.crime || "사건"), " ", a(h, e.url, e.title_ko), h("small", { class: "muted" }, ` ${e.suburb || ""}`)),
        near ? h("span", { class: "safe-d", title: `${near.s} 기준 직선 거리` }, h("i", { "aria-hidden": "true" }, h("b", { style: `width:${pct.toFixed(0)}%` })), `${near.d.toFixed(near.d < 10 ? 1 : 0)}km`) : null);
    }), ...loose.slice(0, 4).map((e) => h("li", {}, h("span", { class: "safe-t" }, h("span", { class: `sev sev-${e.severity}` }, e.crime || "사건"), " ", a(h, e.url, e.title_ko)),
      h("span", { class: "safe-d muted" }, placeLabel(e))))), go,
    h("p", { class: "board-note" }, "거리는 관심 동네 중심에서 사건 위치까지의 직선 거리예요(막대가 길수록 가까움). 위치는 기사에 나온 지명 기준입니다."));
}

// ── 주제 흐름 히트맵 ──
export interface Topics { dates: string[]; rows: { tag: string; counts: number[]; total: number }[] }
export function topicsHeat(h: H, t: Topics | undefined): HTMLElement | null {
  if (!t?.rows?.length || t.dates.length < 5) return null;
  const max = Math.max(1, ...t.rows.flatMap((r) => r.counts));
  const n = t.dates.length;
  const grid = h("div", { class: "heat", style: `--n:${n}`, role: "img", "aria-label": `최근 ${n}일 주제별 기사 수: ${t.rows.map((r) => `${r.tag} ${r.total}건`).join(", ")}` });
  grid.append(h("span", {}), ...t.dates.map((d, i) => h("span", { class: "heat-h" }, i === 0 || d.slice(8) === "01" || i === n - 1 ? md(d) : "")));
  for (const r of t.rows) {
    grid.append(h("span", { class: "heat-l" }, r.tag), ...r.counts.map((c, i) => h("i", { style: `--a:${(c / max).toFixed(2)}`, title: `${md(t.dates[i])} ${r.tag} ${c}건` })));
  }
  const rising = t.rows.map((r) => ({ tag: r.tag, d: r.counts.slice(-7).reduce((x, y) => x + y, 0) - r.counts.slice(-14, -7).reduce((x, y) => x + y, 0) })).sort((x, y) => y.d - x.d)[0];
  return h("div", { class: "heat-wrap" }, h("p", {}, h("strong", {}, "🗓 주제 흐름 "), `최근 ${n}일 동안 어떤 주제가 많이 나왔는지 (진할수록 많음)`,
    rising && rising.d > 0 ? ` · 이번 주 늘어난 주제: ${rising.tag} (+${rising.d}건)` : ""), h("div", { class: "heat-scroll" }, grid));
}

// ── 3분 읽기 ──
export function quickRead(h: H, brief: Brief, rows: Row[], top: Row[]): HTMLElement {
  const high = rows.filter((x) => x.it.impact?.level === "high" && !top.some((t) => t.it.id === x.it.id)).slice(0, 4);
  const w = brief.extras?.auckland_weather;
  const head = [w ? `${WICON((w as { code?: number }).code ?? 3)} ${w.desc} ${w.min}~${w.max}°${w.rain_chance != null ? ` · 비 ${w.rain_chance}%` : ""}` : "",
    brief.extras?.nzd_krw ? `💱 ${brief.extras.nzd_krw.toLocaleString("ko-KR")}원` : ""].filter(Boolean).join("  ·  ");
  // 핵심 3에 이미 들어 있는 이민 알림은 되풀이하지 않는다
  const alerts = (brief.meta?.alerts ?? []).filter((x) => !top.some((t) => t.it.sources.some((s) => s.url === x.url)));
  const body = h("div", { class: "quick" });
  if (head) body.append(h("p", { class: "quick-head" }, head));
  if (alerts.length) body.append(h("p", { class: "quick-alert" }, `🚨 ${alerts[0].text}${alerts.length > 1 ? ` 외 ${alerts.length - 1}건` : ""}`));
  body.append(h("ol", { class: "quick-top" }, ...top.map(({ it }) => {
    const act = it.impact?.actions?.[0];
    return h("li", {}, h("strong", {}, it.sources[0] ? a(h, it.sources[0].url, it.title_ko) : it.title_ko), h("p", {}, it.summary_ko[0] ?? ""), act ? h("p", { class: "todo" }, `👉 ${act}`) : null);
  })));
  if (high.length) body.append(h("p", { class: "quick-sub" }, "내게 영향 큰 소식"), h("ul", { class: "hm-list" }, ...high.map(({ it }) =>
    h("li", {}, h("strong", {}, it.title_ko), it.impact?.actions?.[0] ? h("small", { class: "muted" }, ` — 👉 ${it.impact.actions[0]}`) : it.impact?.reason ? h("small", { class: "muted" }, ` — ${it.impact.reason}`) : null))));
  const nums = rows.filter((x) => !x.it.carried_from && nzOnly(x)).sort((x, y) => y.it.importance - x.it.importance).map((x) => figureOf(x.it)).filter((f): f is { v: string; l: string } => !!f && !!f.l).slice(0, 3);
  if (nums.length) body.append(h("p", { class: "quick-sub" }, "오늘의 숫자"), h("p", {}, nums.map((f) => `${f.l} ${f.v}`).join("  ·  ")));
  const chars = (body.textContent ?? "").length;
  const mins = Math.max(1, Math.round(chars / 500));
  return h("section", { class: "home-card quick-card", "aria-labelledby": "hm-quick" }, h("h2", { id: "hm-quick" }, `⚡ 3분 읽기 `, h("small", { class: "muted" }, `약 ${mins}분 · ${chars.toLocaleString("ko-KR")}자`)), body);
}

// ── 한 달 변화: 내 상황 기준 ──
export interface Monthly {
  from: string; to: string; days: number; good: number; bad: number;
  rows: { key: string; label: string; from: string; to: string; verdict: "good" | "bad" | "flat" | "info"; note: string }[];
  immigration: { high: { date: string; title_ko: string; url: string; reason: string }[]; n_high: number; n_alerts: number };
}
const VERDICT = { good: "유리해짐", bad: "불리해짐", flat: "변동 없음", info: "참고" } as const;
export function monthlyCard(h: H, m: Monthly | null | undefined): HTMLElement | null {
  if (!m?.rows?.length) return null;
  const head = m.good > m.bad ? "전체적으로 조금 나아진 한 달" : m.bad > m.good ? "전체적으로 부담이 늘어난 한 달" : "좋아진 것과 나빠진 것이 비슷한 한 달";
  const order = { bad: 0, good: 1, info: 2, flat: 3 } as const;
  return card(h, "hm-month", "🗓 한 달 변화 — 우리 가족 기준",
    h("p", {}, h("strong", {}, head), h("span", { class: "muted" }, ` · 유리해진 항목 ${m.good} · 불리해진 항목 ${m.bad} (${md(m.from)} ~ ${md(m.to)}, ${m.days}일치)`)),
    h("ul", { class: "mon-list" }, ...[...m.rows].sort((x, y) => order[x.verdict] - order[y.verdict]).map((r) =>
      h("li", {}, h("span", { class: `mon-v ${r.verdict}` }, VERDICT[r.verdict]), h("span", { class: "mon-l" }, r.label),
        h("span", { class: "mon-c" }, r.from ? `${r.from} → ` : "", h("b", {}, r.to)), r.note ? h("small", { class: "muted" }, r.note) : null))),
    m.immigration.n_high || m.immigration.n_alerts ? h("details", {}, h("summary", {}, `🛂 이민 정책: 영향 높은 소식 ${m.immigration.n_high}건 · 알림 ${m.immigration.n_alerts}건`),
      h("ul", { class: "hm-list" }, ...m.immigration.high.map((x) => h("li", {}, h("small", { class: "muted" }, `${md(x.date)} `), x.url ? a(h, x.url, x.title_ko) : x.title_ko,
        x.reason ? h("small", { class: "muted" }, ` — ${x.reason}`) : null)))) : null,
    h("p", { class: "board-note" }, "판정 기준: 비자 처리 기간은 짧아지면 유리, 환율은 원화를 뉴질랜드달러로 바꿔 쓰는 입장에서 내려가면 유리, 렌트·유가는 내려가면 유리. 규칙으로 계산한 값이며 AI 를 쓰지 않습니다."));
}
