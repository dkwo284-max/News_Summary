// 부동산 시장판: 뉴질랜드·오클랜드 집값·렌트, 호주와의 동조 (자료: housing.json, scripts/housing.py)
import { sparkline } from "./home";
import { regionMap, ymFull, type KindCfg, type Trend } from "./regionmap";
import { loadNzPrices, loadNzShapes, nzPriceView, nzWhenLine } from "./nzprice";
import { loadBuyers, loadLending, nzBuyers, pirCard } from "./buyers";
import { loadSignal, signalCard, signalLine } from "./hsignal";
import { checkCard, loadCheck, tempLine } from "./hcheck";
import { byPop, regionPop } from "./nzpop";

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

/** as_of: 일별 자료의 마지막 날, changed_on: 지금 값으로 바뀐 날 (없으면 월말 자료뿐) */
interface Rate { value: number; month: string; year_ago?: number | null; changed?: string; previous?: number; as_of?: string; changed_on?: string }
interface Index { quarter: string; peak_quarter: string; from_peak: number | null; yoy: number | null; yoy_real: number | null; real_from_peak: number | null; hist: [string, number][] }
interface Val { q: string; v: number; hist: [string, number][] }
interface Region { name: string; ko: string; month: string; median: number; yoy: number | null; lodged_yoy: number | null; hist: number[]; hist60?: [string, number][]; code?: string; trend?: Record<"rent" | "lodged", Trend> }
interface City { name: string; ko: string; house: number; house_qoq: number | null; house_yoy: number | null; unit: number | null; unit_yoy: number | null; hist: number[] }
interface Mortgage { banks: { bank: string; special?: Record<string, number>; standard?: Record<string, number> }[]; median: Record<string, number>; url: string;
  /** [날짜, 변동, 6개월, 1년, 2년, 3년, 5년] 중간값 기록 (한 달 두 번) */ hist?: (string | number | null)[][]; stale?: boolean }
type Nums = (number | null)[];
interface Official { years: number[]; kinds: string[]; house: Nums; cpi?: Nums; unemp?: Nums; bill90?: Nums; bond10?: Nums; url?: string; name?: string; name_ko?: string }
interface Fc { who: string; title: string; outlet: string; date: string; url: string; dir: string | null; ko?: string }
interface Signal { key: string; label: string; value: number; state: "good" | "mid" | "bad"; text: string; rule: string }
export interface Housing {
  updated: string;
  nz?: { index?: Index; valuation?: { income?: Val; rent?: Val };
    qv?: { month?: string; avg?: number; chg3m?: number; summary?: string; report_url?: string; url: string;
      auckland?: { chg_q?: number; avg?: number; period?: string; ytd?: number; y12?: number; from_peak?: number };
      cities?: { name: string; ko: string; avg: number; chg3m: number | null; yoy: number | null }[]; stale?: boolean } };
  au?: { index?: Index; valuation?: { income?: Val; rent?: Val };
    abs?: { period?: string; quarter?: string; mean_price?: number; mean_change?: number; mean_change_pct?: number; cities?: City[]; url: string } };
  sync: { basis: string; corr_5y: number | null; corr_10y: number | null; corr_all: number | null; corr_10y_real: number | null;
    lag_q: number; lag_corr: number | null; label: string; series: { q: string; nz: number; au: number }[];
    rolling_5y: { q: string; c: number }[]; latest?: { q: string; nz: number; au: number; gap: number } };
  rates?: { nz: Rate | null; au: Rate | null; series: { m: string; nz: number; au: number | null }[] };
  rent?: { month: string; regions: Region[]; url: string; months?: string[]; recent?: string[]; prev?: string[]; min_n?: number };
  mortgage?: Mortgage; outlook?: { official?: Official; nz?: Fc[]; au?: Fc[] }; signals?: Signal[];
  commentary?: { rule: { ko: string[]; en: string[] }; ai?: { ko: string[]; en: string[]; model?: string | null } };
  notes: string[]; sources: { label: string; url: string }[]; warnings: string[];
}

const isEN = (): boolean => !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;
const T = (ko: string, en: string) => (isEN() ? en : ko);
const MON_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const moneyS = (v: number) => `${v < 0 ? "−" : ""}${money(Math.abs(v))}`;
const pct = (v: number | null | undefined, d = 1) => (v == null ? "–" : `${v.toFixed(d)}%`);

let cache: Promise<Housing | null> | null = null;
export function loadHousing(): Promise<Housing | null> {
  cache ??= fetch("./data/housing.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<Housing>) : null)).catch(() => null);
  return cache;
}

const NS = "http://www.w3.org/2000/svg";
const svgEl = (tag: string, attrs: Record<string, string | number>) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
};
const sign = (v: number | null | undefined, d = 1) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
const arrow = (v: number | null | undefined) => (v == null || Math.abs(v) < 0.05 ? "" : v > 0 ? "▲ " : "▼ ");
/** 상승(+)·하락(−)을 색으로: 빨강 ▲ / 파랑 ▼ (한국 시세표 관례), 0 근처는 회색 */
const dirCls = (v: number | null | undefined) => (v == null ? "" : Math.abs(v) < 0.05 ? "flat" : v > 0 ? "up" : "dn");
type Kid = string | Node | null | undefined;
const chg = (h: H, v: number | null | undefined, d = 1, unit = "%"): HTMLElement =>
  h("span", { class: `hz-chg ${dirCls(v)}` }, v == null ? "–" : `${arrow(v)}${sign(v, d).replace(/%$/, unit)}`);
const money = (v: number | null | undefined) => (v == null ? "–" : v >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : `$${Math.round(v / 1000)}k`);
const qLabel = (q: string) => q.replace(/^(\d{4})-Q(\d)$/, "$1년 $2분기");
const ext = (h: H, href: string, label: string) => h("a", { href, target: "_blank", rel: "noopener noreferrer" }, label);

export interface Line { key: string; name: string; cls: string; pts: (number | null)[] }
/** 같은 단위의 선 1~2개 (축 하나). 가로축 라벨은 연도, 0 또는 기준선, 끝 라벨, 마우스를 올리면 그 시점 값. */
/** 그래프 위 세로 표시 (정책 발표 등): x 는 x축 값과 같은 형식, n 은 원 안 번호 */
export interface Mark { x: string; n: number; title: string }
export function lineChart(h: H, x: string[], lines: Line[], o: { label: string; unit: string; ref?: number; refLabel?: string; fmt?: (v: number) => string; minY?: number; maxY?: number; bands?: boolean;
  xTick?: (x: string, i: number) => string | null; xLabel?: (x: string) => string; marks?: Mark[] }): HTMLElement {
  // 화면 폭에 맞춰 그려서 휴대폰에서도 글자가 줄어들지 않게
  const W = Math.round(Math.min(640, Math.max(300, (document.querySelector("main")?.clientWidth ?? innerWidth) - 40)));
  // 세로 표시가 있으면 그래프 위에 번호 줄(22px)을 따로 둠
  const MK = (o.marks ?? []).some((m) => x.includes(m.x)) ? 22 : 0;
  const Hh = (W < 480 ? 200 : 220) + MK, L = 36, R = 58, T = 12 + MK, B = 24;
  const fmt = o.fmt ?? ((v: number) => `${v.toFixed(1)}${o.unit}`);
  const vals = lines.flatMap((l) => l.pts.filter((v): v is number => v != null));
  let lo = Math.min(...vals, o.ref ?? Infinity, o.minY ?? Infinity), hi = Math.max(...vals, o.ref ?? -Infinity, o.maxY ?? -Infinity);
  const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const X = (i: number) => L + (i / Math.max(1, x.length - 1)) * (W - L - R);
  const Y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (Hh - T - B);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "hz-chart", role: "img", "aria-label": o.label });
  // 눈금: 위·아래·기준선 근처 3~4개
  const step = niceStep((hi - lo) / 4);
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "hz-grid" }));
    const t = svgEl("text", { x: L - 6, y: Y(v) + 4, class: "hz-tick", "text-anchor": "end" }); const av = Math.abs(v); t.textContent = av >= 1e6 ? `${+(v / 1e6).toFixed(1)}M` : av >= 1e4 ? `${Math.round(v / 1000)}k` : `${+v.toFixed(2)}`; svg.append(t);
  }
  // 기준선 위(상승)·아래(하락) 배경 구분
  if (o.bands && o.ref != null) {
    const yr = Math.max(T, Math.min(Hh - B, Y(o.ref)));
    svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: yr - T, class: "hz-band up" }),
      svgEl("rect", { x: L, y: yr, width: W - L - R, height: Hh - B - yr, class: "hz-band dn" }));
    const tu = svgEl("text", { x: L + 4, y: T + 11, class: "hz-band-t up" }); tu.textContent = "▲ 상승";
    const td = svgEl("text", { x: L + 4, y: Hh - B - 4, class: "hz-band-t dn" }); td.textContent = "▼ 하락";
    svg.append(tu, td);
  }
  if (o.ref != null) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(o.ref), y2: Y(o.ref), class: "hz-ref" }));
    if (o.refLabel) { const t = svgEl("text", { x: L + 4, y: Y(o.ref) - 4, class: "hz-tick" }); t.textContent = o.refLabel; svg.append(t); }
  }
  let lastYear = "";
  x.forEach((q, i) => {
    const y = q.slice(0, 4);
    const lab = o.xTick ? o.xTick(q, i) : y !== lastYear && +y % 5 === 0 && /(-Q1|-01)$/.test(q) ? y : null;
    if (lab) {
      const t = svgEl("text", { x: X(i), y: Hh - 6, class: "hz-tick", "text-anchor": i === 0 ? "start" : "middle" }); t.textContent = lab; svg.append(t);
    }
    lastYear = y;
  });
  const ends: { y: number; text: string; cls: string }[] = [];
  for (const l of lines) {
    const d = l.pts.map((v, i) => (v == null ? "" : `${X(i).toFixed(1)},${Y(v).toFixed(1)}`)).filter(Boolean).join(" ");
    svg.append(svgEl("polyline", { points: d, class: `hz-line ${l.cls}` }));
    const li = l.pts.map((v, i) => [v, i] as const).filter(([v]) => v != null).pop();
    if (li) {
      svg.append(svgEl("circle", { cx: X(li[1]), cy: Y(li[0]!), r: 4, class: `hz-dot ${l.cls}` }));
      ends.push({ y: Y(li[0]!), text: fmt(li[0]!), cls: o.bands ? dirCls(li[0]) : "" });   // 이름은 범례에, 끝에는 값만
    }
  }
  // 끝 라벨 겹치지 않게
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
  for (const e of ends) { const t = svgEl("text", { x: W - R + 8, y: e.y + 4, class: `hz-end ${e.cls}` }); t.textContent = e.text; svg.append(t); }
  // 세로 표시: 점선 + 위쪽 번호 줄의 번호 원. 가까우면 번호를 옆으로 펼치고 짧은 선으로 제자리와 이음
  const mk = (o.marks ?? []).map((m) => ({ ...m, i: x.indexOf(m.x) })).filter((m) => m.i >= 0).sort((a, b) => a.i - b.i || a.n - b.n);
  const lx = mk.map((m) => X(m.i)), gap = 15, rb = W - 8, cy = 12;
  for (let k = 1; k < lx.length; k++) lx[k] = Math.max(lx[k], lx[k - 1] + gap);
  if (lx.length && lx[lx.length - 1] > rb) { lx[lx.length - 1] = rb; for (let k = lx.length - 2; k >= 0; k--) lx[k] = Math.min(lx[k], lx[k + 1] - gap); }
  mk.forEach((m, k) => {
    const cx = X(m.i);
    svg.append(svgEl("line", { x1: cx, x2: cx, y1: T, y2: Hh - B, class: "hz-mark" }),
      svgEl("line", { x1: lx[k], y1: cy + 6.5, x2: cx, y2: T, class: "hz-mark-lead" }));
    const g = svgEl("g", { class: "hz-markn" });
    g.append(svgEl("circle", { cx: lx[k], cy, r: 6.5 }));
    const t = svgEl("text", { x: lx[k], y: cy + 3.3, "text-anchor": "middle" }); t.textContent = String(m.n); g.append(t);
    svg.append(g);
  });
  // 마우스 올리면 세로선 + 값
  const cross = svgEl("line", { y1: T, y2: Hh - B, class: "hz-cross", visibility: "hidden" });
  const hit = svgEl("rect", { x: L, y: T, width: W - L - R, height: Hh - T - B, fill: "transparent" });
  svg.append(cross, hit);
  const tip = h("div", { class: "hz-tip", hidden: "" });
  const wrap = h("div", { class: "hz-wrap" }, svg as unknown as Node, tip);
  const show = (ev: PointerEvent) => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(x.length - 1, Math.round(((px - L) / (W - L - R)) * (x.length - 1))));
    cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(h("b", {}, (o.xLabel ?? qLabel)(x[i])), ...lines.map((l) => h("span", {}, h("i", { class: `hz-key ${l.cls}` }), l.name, " ",
      o.bands ? h("span", { class: `hz-chg ${dirCls(l.pts[i])}` }, l.pts[i] == null ? "–" : fmt(l.pts[i]!)) : l.pts[i] == null ? "–" : fmt(l.pts[i]!))),
    ...mk.filter((m) => m.i === i).map((m) => h("span", { class: "hz-tipmark" }, `${m.n}. ${m.title}`)));
    tip.hidden = false;
    const left = (X(i) / W) * r.width;
    tip.style.left = `${Math.min(Math.max(left + 10, 0), r.width - 150)}px`;
  };
  hit.addEventListener("pointermove", show as EventListener);
  hit.addEventListener("pointerdown", show as EventListener);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  const legend = lines.length > 1 ? h("div", { class: "hz-legend" }, ...lines.map((l) => h("span", {}, h("i", { class: `hz-key ${l.cls}` }), l.name))) : null;
  return h("figure", { class: "hz-fig" }, legend, wrap);
}

function niceStep(raw: number): number {
  const p = 10 ** Math.floor(Math.log10(raw || 1));
  const m = raw / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
}

function tile(h: H, label: string, value: Kid | Kid[], sub: Kid | Kid[], note?: Kid | Kid[]): HTMLElement {
  const kids = (x: Kid | Kid[]) => (Array.isArray(x) ? x : [x]).filter((k) => k != null && k !== "") as (string | Node)[];
  return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, label), h("b", { class: "hz-tv" }, ...kids(value)), h("span", { class: "hz-ts" }, ...kids(sub)),
    note != null && note !== "" ? h("span", { class: "hz-tn" }, ...kids(note)) : null);
}

function lagText(s: Housing["sync"]): string {
  if (s.lag_q === 0 || s.lag_corr == null) return "뚜렷한 앞뒤 없이 거의 같은 시기에 움직였어요.";
  const n = Math.abs(s.lag_q);
  return s.lag_q > 0 ? `호주가 보통 ${n}분기쯤 먼저 움직이고 뉴질랜드가 따라갔어요 (상관 ${s.lag_corr}).`
    : `뉴질랜드가 보통 ${n}분기쯤 먼저 움직이고 호주가 따라갔어요 (상관 ${s.lag_corr}).`;
}

function valText(v?: Val): string {
  if (!v) return "–";
  const d = Math.round(v.v - 100);
  return d === 0 ? "장기 평균 수준" : `장기 평균보다 ${Math.abs(d)}% ${d > 0 ? "높음" : "낮음"}`;
}

/** 오클랜드 '주거·생활비' 칩 위 요약 카드 */
export function housingSummary(h: H, d: Housing, onMore: () => void): HTMLElement {
  const qv = d.nz?.qv, akl = qv?.auckland, rentA = d.rent?.regions.find((r) => r.name === "Auckland Region");
  const tiles = [
    akl?.avg ? tile(h, "오클랜드 평균 집값 (QV)", money(akl.avg), [`${akl.period ? "최근 3개월" : "분기"} `, chg(h, akl.chg_q)], akl.from_peak != null ? `2021년 고점보다 약 ${Math.abs(akl.from_peak)}% 낮음` : undefined) : null,
    rentA ? tile(h, `오클랜드 주간 렌트 (${+rentA.month.slice(5)}월 신규)`, `$${rentA.median}`, ["1년 전보다 ", chg(h, rentA.yoy)]) : null,
    d.sync.latest ? tile(h, "호주와 동조 (최근 5년)", d.sync.label, ["지금은 뉴질랜드 ", chg(h, d.sync.latest.nz), " · 호주 ", chg(h, d.sync.latest.au)], `1년 변화율 기준, ${qLabel(d.sync.latest.q)}`) : null,
  ].filter(Boolean) as HTMLElement[];
  const more = h("button", { type: "button", class: "hz-more" }, "집값·흐름 신호·전망·계산기 전체 보기 →");
  more.addEventListener("click", onMore);
  const whenSlot = h("div", {});
  void loadNzPrices().then((p) => { const l = p && nzWhenLine(h, p); if (l) whenSlot.replaceWith(l); });
  const flowSlot = h("div", {});
  void loadSignal().then((g) => { const l = g && signalLine(h, g, "nz", FLOW()); if (l) flowSlot.replaceWith(l); });
  return h("section", { class: "costs hz-sum", "aria-labelledby": "hz-sum-t" },
    h("div", { class: "board-head" }, h("h2", { id: "hz-sum-t" }, "🏠 부동산 시장 한눈에"), h("span", { class: "board-meta" }, qv?.month ? `QV ${qv.month}` : "")),
    h("div", { class: "hz-tiles" }, ...tiles),
    whenSlot, flowSlot,
    d.signals?.length ? h("p", { class: "hz-p" }, "🚦 지금 사는 부담: ", sigCount(d.signals)) : null,
    commentaryBox(h, d), more);
}

const FLOW = () => [{ k: "nz", t: T("전국", "New Zealand") }, { k: "rg:auckland", t: T("오클랜드", "Auckland") }];

/** 뉴질랜드 탭 '부동산' 칩 전체 화면 */
export function housingView(h: H, d: Housing): HTMLElement {
  const root = h("div", { class: "hz" });
  const qv = d.nz?.qv, akl = qv?.auckland, nzI = d.nz?.index, auI = d.au?.index;
  const rentA = d.rent?.regions.find((r) => r.name === "Auckland Region");
  const ocr = d.rates?.nz, rba = d.rates?.au;

  // ① 시장 온도
  const tiles = [
    qv?.avg != null ? tile(h, `뉴질랜드 평균 집값 (QV ${qv.month ?? ""})`, money(qv.avg), ["3개월 ", chg(h, qv.chg3m)],
      nzI ? [`지수 고점(${qLabel(nzI.peak_quarter)})보다 `, chg(h, nzI.from_peak), ", 물가 반영 ", chg(h, nzI.real_from_peak)] : undefined) : null,
    akl?.avg != null ? tile(h, "오클랜드 평균 집값 (QV)", money(akl.avg), ["최근 3개월 ", chg(h, akl.chg_q), akl.ytd != null ? " · 올해 " : null, akl.ytd != null ? chg(h, akl.ytd) : null],
      akl.from_peak != null ? `2021년 고점보다 약 ${Math.abs(akl.from_peak)}% 낮음 (QV 감정평가사)` : undefined) : null,
    rentA ? tile(h, `오클랜드 주간 렌트 (${+rentA.month.slice(5)}월 신규 계약)`, `$${rentA.median}`, ["1년 전보다 ", chg(h, rentA.yoy)],
      rentA.lodged_yoy != null ? ["새 임대차 건수 ", chg(h, rentA.lodged_yoy), " (최근 3개월, 1년 전 대비)"] : undefined) : null,
    ocr ? tile(h, "기준금리 OCR", `${ocr.value.toFixed(2)}%`, ocr.previous != null && ocr.changed ? `${ocr.changed_on ? `${+ocr.changed_on.slice(5, 7)}월 ${+ocr.changed_on.slice(8)}일` : `${+ocr.changed.slice(5)}월`} ${ocr.value > ocr.previous ? "인상" : "인하"} · 이전 ${ocr.previous.toFixed(2)}%` : "",
      rba ? `호주 ${rba.value.toFixed(2)}% · 차이 ${(rba.value - ocr.value).toFixed(2)}%p` : undefined) : null,
  ].filter(Boolean) as HTMLElement[];
  const flowSlot = h("div", {}), tempSlot = h("div", {});
  root.append(h("section", { class: "costs" },
    h("div", { class: "board-head" }, h("h2", {}, "📊 지금 시장 한눈에"), h("span", { class: "board-meta" }, `${d.updated.slice(0, 10)} 갱신`)),
    commentaryBox(h, d),
    h("div", { class: "hz-tiles hz-4" }, ...tiles), tempSlot, flowSlot,
    qv?.summary ? h("p", { class: "board-note" }, "QV 요약(원문): ", qv.summary, " ", qv.report_url ? ext(h, qv.report_url, "월간 보고서 ↗") : null) : null));
  // ①-2 집값 지도 (정부 지수, 시·군과 오클랜드 구역) — 다른 파일이라 받는 대로 끼워 넣음
  const mapSlot = h("div", {}), sigSlot = h("div", {});
  root.append(mapSlot, sigSlot);
  void Promise.all([loadNzPrices(), loadNzShapes(), loadBuyers(), loadLending()])
    .then(([p, s, b, l]) => { if (p) mapSlot.replaceWith(nzPriceView(h, p, s, b && h("div", { class: "hp" }, pirCard(h, b, "nz"), nzBuyers(h, b, l, p.areas, s, d.mortgage?.median?.y1 ?? null)))); });
  // ①-3 집값 흐름 신호 (hsignal.ts)
  void Promise.all([loadSignal(), loadNzPrices(), loadNzShapes()]).then(([g, p, s]) => {
    const list = (xs?: { k: string; ko: string; en: string }[]) => [...(xs ?? [])].sort(byPop).map((a) => ({ k: a.k, t: T(a.ko, a.en) }));
    let picked = "nz", check: ReturnType<typeof checkCard> | null = null;
    const card = g && p && signalCard(h, g, { c: "nz", pick: "nz", onPick: (k) => { picked = k; check?.set(k); }, first: p.first, ix: (k) => p.areas[k]?.ix, from: p.sources.map((x) => ({ url: x.url, label: T("MCERT(옛 HUD) 주택가격지수·매매 통계", "MCERT (formerly HUD) house price index and sales") })),
      groups: [["", [{ k: "nz", t: T("뉴질랜드 전국", "All of New Zealand") }, { k: "rg:auckland", t: T("오클랜드 전체", "All of Auckland") }]], [T("오클랜드 구역", "Auckland local boards"), list(s?.lb.areas)], [T("시·군", "Councils"), list(s?.ta.areas)]] });
    if (!card) return;
    sigSlot.replaceWith(card);
    const names = new Map<string, string>([["nz", T("뉴질랜드 전국", "All of New Zealand")], ["rg:auckland", T("오클랜드 전체", "All of Auckland")], ...[...list(s?.lb.areas), ...list(s?.ta.areas)].map((x) => [x.k, x.t] as [string, string])]);
    void loadCheck().then((c) => { if (!c) return; check = checkCard(h, c, (k) => names.get(k) ?? k, d.mortgage?.median?.y1 ?? null, picked, d.rates?.nz ?? null); card.after(check.el);
      const box = check.el, to = h("button", { type: "button", class: "hg-go" }, T("자세히 ↓", "Details ↓")), line = tempLine(h, c, to);
      to.addEventListener("click", () => box.scrollIntoView({ behavior: "smooth", block: "start" }));
      if (line) tempSlot.replaceWith(line);
    });
    const go = h("button", { type: "button", class: "hg-go" }, T("자세히 ↓", "Details ↓"));
    go.addEventListener("click", () => card.scrollIntoView({ behavior: "smooth", block: "start" }));
    const l = signalLine(h, g, "nz", FLOW(), go);
    if (l) flowSlot.replaceWith(l);
  });
  for (const sec of [signalsSection(h, d), outlookSection(h, d), calcSection(h, d)]) if (sec) root.append(sec);

  // ② 호주와의 동조
  const s = d.sync;
  if (s.series?.length) {
    const box = h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "🇦🇺 호주와 얼마나 같이 움직이나"), h("span", { class: "board-meta" }, s.basis)));
    const stats = h("div", { class: "hz-tiles hz-4" },
      tile(h, "최근 5년 동조", s.corr_5y != null ? s.corr_5y.toFixed(2) : "–", s.label, "1 = 완전히 같이, 0 = 무관, −1 = 반대"),
      tile(h, "최근 10년 동조", s.corr_10y != null ? s.corr_10y.toFixed(2) : "–", s.corr_10y_real != null ? `물가 반영 기준 ${s.corr_10y_real.toFixed(2)}` : ""),
      tile(h, "앞뒤 관계 (10년)", s.lag_q === 0 ? "동시" : s.lag_q > 0 ? `호주 ${s.lag_q}분기 앞` : `뉴질랜드 ${-s.lag_q}분기 앞`, lagText(s)),
      s.latest ? tile(h, `지금 (${qLabel(s.latest.q)})`, `${s.latest.gap > 0 ? "+" : s.latest.gap < 0 ? "−" : ""}${Math.abs(s.latest.gap).toFixed(1)}%p`, ["뉴질랜드 ", chg(h, s.latest.nz), " vs 호주 ", chg(h, s.latest.au)],
        Math.abs(s.latest.gap) >= 5 ? "평소보다 크게 벌어짐" : "비슷한 흐름") : tile(h, "지금", "–", ""));
    const ab3 = d.au?.abs;
    const newer = s.latest && ab3?.quarter && ab3.mean_change_pct != null && ab3.quarter > s.latest.q
      ? h("p", { class: "hz-p" }, `더 최근 자료: ${qLabel(ab3.quarter)} 호주 평균 집값 직전 분기보다 `, chg(h, ab3.mean_change_pct), " (ABS)") : null;
    let mode: "yoy" | "idx" = "yoy";
    const slot = h("div", {});
    const seg = h("div", { class: "chips", role: "group", "aria-label": "그래프 종류" });
    const draw = () => {
      if (mode === "yoy") {
        slot.replaceChildren(lineChart(h, s.series.map((p) => p.q), [
          { key: "nz", name: "뉴질랜드", cls: "s-nz", pts: s.series.map((p) => p.nz) },
          { key: "au", name: "호주", cls: "s-au", pts: s.series.map((p) => p.au) }],
        { label: "뉴질랜드와 호주 집값 1년 변화율", unit: "%", ref: 0, fmt: (v) => sign(v), bands: true }));
      } else if (nzI && auI) {
        const au = new Map(auI.hist);
        const qs = nzI.hist.map(([q]) => q);
        slot.replaceChildren(lineChart(h, qs, [
          { key: "nz", name: "뉴질랜드", cls: "s-nz", pts: nzI.hist.map(([, v]) => v) },
          { key: "au", name: "호주", cls: "s-au", pts: qs.map((q) => au.get(q) ?? null) }],
        { label: "뉴질랜드와 호주 명목 집값 지수 (2010=100)", unit: "", ref: 100, refLabel: "2010=100", fmt: (v) => v.toFixed(0) }));
      }
      for (const b of seg.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.k === mode));
    };
    for (const [k, label] of [["yoy", "1년 변화율"], ["idx", "지수 (2010=100)"]] as const) {
      const b = h("button", { type: "button", class: "chip", "data-k": k }, label);
      b.addEventListener("click", () => { mode = k; draw(); });
      seg.append(b);
    }
    draw();
    box.append(stats, newer ?? "", seg, slot);
    if (s.rolling_5y?.length) {
      box.append(h("h3", { class: "hz-h3" }, "동조가 시기마다 어떻게 변했나 (5년씩 끊어 본 상관)"),
        lineChart(h, s.rolling_5y.map((p) => p.q), [{ key: "c", name: "상관", cls: "s-nz", pts: s.rolling_5y.map((p) => p.c) }],
          { label: "5년 이동 상관계수", unit: "", ref: 0, fmt: (v) => v.toFixed(2), minY: -1, maxY: 1 }));
    }
    box.append(h("p", { class: "board-note" },
      "왜 같이 움직이나: 두 나라 4대 은행이 같은 호주계 은행이라 대출 조건이 비슷하고, 금리 흐름·이민(특히 뉴질랜드→호주 이주)·원자재 경기를 공유해요. ",
      "상관은 함께 움직였다는 뜻일 뿐 원인은 아니에요."));
    root.append(box);
  }

  // ③ 금리
  if (d.rates?.series?.length) {
    const r = d.rates.series;
    root.append(h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "🏦 기준금리: 뉴질랜드 OCR vs 호주"), h("span", { class: "board-meta" }, d.rates.nz?.as_of ? `${d.rates.nz.as_of} 기준, BIS` : `${r[r.length - 1].m} 월말, BIS`)),
      lineChart(h, r.map((p) => p.m), [
        { key: "nz", name: "뉴질랜드", cls: "s-nz", pts: r.map((p) => p.nz) },
        { key: "au", name: "호주", cls: "s-au", pts: r.map((p) => p.au) }], { label: "기준금리 추이", unit: "%", fmt: (v) => `${v.toFixed(2)}%` }),
      h("p", { class: "board-note" }, "모기지 고정금리는 기준금리 예상에 따라 먼저 움직여요. 금리가 오르는 구간에는 보통 집값이 약해져요."),
      d.mortgage ? mortgageBlock(h, d.mortgage, d.rates) : null));
  }

  // ④ 지역 렌트: 지도 (새 자료) → 없으면 표
  const rmap = d.rent ? nzRentMap(h, d.rent, d.updated) : null;
  if (rmap) root.append(rmap);
  else if (d.rent?.regions?.length) {
    const rows = d.rent.regions.map((r) => h("tr", {},
      h("th", { scope: "row" }, r.ko),
      h("td", { class: "num" }, `$${r.median}`),
      h("td", { class: "num" }, chg(h, r.yoy)),
      h("td", { class: "num hz-hide-s" }, chg(h, r.lodged_yoy, 0)),
      h("td", { class: "hz-spark" }, sparkline(r.hist, { w: 96, h: 26, label: `${r.ko} 최근 2년 렌트` }) as unknown as Node)));
    root.append(h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "🏘 지역별 주간 렌트"), h("span", { class: "board-meta" }, `${d.rent.month} 신규 계약, Tenancy Services`)),
      h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "지역"), h("th", { scope: "col", class: "num" }, "중간값/주"), h("th", { scope: "col", class: "num" }, "1년 변화"),
          h("th", { scope: "col", class: "num hz-hide-s" }, "새 계약 수"), h("th", { scope: "col" }, "최근 2년"))),
        h("tbody", {}, ...rows))),
      h("p", { class: "board-note" }, "새 계약 수가 줄면 이사가 줄거나 임대 매물이 늘어난 신호일 수 있어요. ", ext(h, d.rent.url, "원자료 ↗"))));
  }

  // ⑤ 가치 평가
  const nv = d.nz?.valuation, av = d.au?.valuation;
  if (nv || av) {
    root.append(h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "⚖️ 비싼 편인가 (OECD, 장기 평균 = 100)"), h("span", { class: "board-meta" }, nv?.income ? qLabel(nv.income.q) : "")),
      h("div", { class: "hz-tiles hz-4" },
        tile(h, "뉴질랜드 소득 대비 집값", nv?.income ? nv.income.v.toFixed(0) : "–", valText(nv?.income)),
        tile(h, "뉴질랜드 렌트 대비 집값", nv?.rent ? nv.rent.v.toFixed(0) : "–", valText(nv?.rent)),
        tile(h, "호주 소득 대비 집값", av?.income ? av.income.v.toFixed(0) : "–", valText(av?.income)),
        tile(h, "호주 렌트 대비 집값", av?.rent ? av.rent.v.toFixed(0) : "–", valText(av?.rent))),
      h("p", { class: "board-note" }, "렌트 대비 집값이 높을수록 사는 것보다 빌리는 쪽이 상대적으로 싸다는 뜻이에요. 나라 사이 수준 비교보다 각 나라의 과거 대비로 보세요.")));
  }

  // ⑥ 주요 도시 집값: 뉴질랜드(QV 월간) · 호주(ABS 분기)
  const ab = d.au?.abs;
  const nzRows: { ko: string; avg: number; c3: number | null; y: number | null; all?: boolean }[] = [];
  if (qv?.avg != null) nzRows.push({ ko: "뉴질랜드 전체", avg: qv.avg, c3: qv.chg3m ?? null, y: null, all: true });
  if (akl?.avg != null) nzRows.push({ ko: "오클랜드", avg: akl.avg, c3: akl.chg_q ?? null, y: akl.y12 ?? null });
  for (const c of qv?.cities ?? []) nzRows.push({ ko: c.ko, avg: c.avg, c3: c.chg3m, y: c.yoy });
  const bar = (v: number, max: number, cls: string) => ({ class: `num hz-pbar ${cls}`, style: `--w:${Math.round((v / max) * 100)}%` });
  if (nzRows.length || ab?.cities?.length) {
    const sec = h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "🏙 주요 도시 집값 — 뉴질랜드 · 호주"), h("span", { class: "board-meta" }, [qv?.month ? `QV ${qv.month}` : "", ab?.quarter ? `ABS ${qLabel(ab.quarter)}` : ""].filter(Boolean).join(" · "))));
    if (nzRows.length) {
      const maxN = Math.max(...nzRows.map((r) => r.avg)), showY = nzRows.filter((r) => r.y != null).length >= 3;
      sec.append(h("h3", { class: "hz-h3" }, "🇳🇿 뉴질랜드 (QV 평균 가치, NZ$)"),
        h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "도시"), h("th", { scope: "col", class: "num" }, "평균 집값"), h("th", { scope: "col", class: "num" }, "3개월"),
            showY ? h("th", { scope: "col", class: "num" }, "1년") : null)),
          h("tbody", {}, ...nzRows.map((r) => h("tr", { class: r.all ? "hz-med" : "" }, h("th", { scope: "row" }, r.ko), h("td", bar(r.avg, maxN, "nz"), money(r.avg)),
            h("td", { class: "num" }, chg(h, r.c3)), showY ? h("td", { class: "num" }, chg(h, r.y)) : null))))),
        !qv?.cities?.length ? h("p", { class: "board-note" }, qv?.stale
          ? "이번 갱신에서 QV 사이트 접속이 막혀 지난 값을 보여 드려요. 다른 도시 숫자는 QV 접속이 되는 다음 갱신(매달 6·20일) 때 들어와요."
          : "다른 도시 숫자는 다음 QV 갱신 때 함께 들어와요.") : "");
    }
    if (ab?.cities?.length) {
      const maxA = Math.max(...ab.cities.map((c) => c.house));
      sec.append(h("h3", { class: "hz-h3" }, "🇦🇺 호주 (ABS 거래 중간값, A$)"),
        ab.mean_price ? h("p", { class: "hz-p" }, `호주 전체 주택 평균 ${money(ab.mean_price)} (직전 분기보다 `,
          h("span", { class: `hz-chg ${dirCls(ab.mean_change)}` }, `${arrow(ab.mean_change)}${ab.mean_change! > 0 ? "+" : "−"}$${Math.abs(Math.round(ab.mean_change! / 1000))}k`), ")") : "",
        h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "도시"), h("th", { scope: "col", class: "num" }, "단독주택 중간값"), h("th", { scope: "col", class: "num" }, "분기"),
            h("th", { scope: "col", class: "num" }, "1년"), h("th", { scope: "col", class: "num hz-hide-s" }, "아파트 등 1년"))),
          h("tbody", {}, ...ab.cities.map((c) => h("tr", {}, h("th", { scope: "row" }, c.ko), h("td", bar(c.house, maxA, "au"), money(c.house)),
            h("td", { class: "num" }, chg(h, c.house_qoq)), h("td", { class: "num" }, chg(h, c.house_yoy)), h("td", { class: "num hz-hide-s" }, chg(h, c.unit_yoy))))))));
    }
    sec.append(h("p", { class: "board-note" },
      "뉴질랜드는 모든 집의 감정 평균 가치(QV, 매월), 호주는 그 분기에 팔린 단독주택 중간값(ABS)이라 재는 방식과 통화(NZ$·A$)가 달라요. 나라 사이 금액 비교보다 각 도시의 변화 방향을 보세요. 호주 숫자는 분기마다 어떤 집이 팔렸는지에 따라 흔들리니 1년 변화로 보세요. 막대는 같은 나라 안에서 가장 비싼 도시 대비 길이예요. ",
      qv?.url ? ext(h, qv.url, "QV ↗") : null, ab?.url ? " · " : "", ab?.url ? ext(h, ab.url, "ABS ↗") : null));
    root.append(sec);
  }
  root.append(h("section", { class: "costs" },
    h("h2", { class: "hz-h3" }, "읽는 법과 출처"),
    h("ul", { class: "hz-notes" }, ...d.notes.map((n) => h("li", {}, n))),
    h("p", { class: "board-note" }, ...d.sources.flatMap((x, i) => [i ? " · " : "", ext(h, x.url, x.label)])),
    d.warnings.length ? h("p", { class: "board-note" }, `이번 갱신에서 빠진 자료: ${d.warnings.join(", ")}`) : null));
  return root;
}

// ── 3단계: 해설·신호등·전망·모기지 금리·렌트 vs 매수 ─────────────

/** 지금 시장 해설: AI(숫자 검증 통과)가 있으면 그것, 없으면 규칙 문장. 영어 화면은 영어 문장 그대로. */
function commentaryBox(h: H, d: Housing): HTMLElement | null {
  const c = d.commentary;
  if (!c) return null;
  const en = isEN(), ai = c.ai;
  const lines = ai ? (en ? ai.en : ai.ko) : (en ? c.rule.en : c.rule.ko);
  if (!lines?.length) return null;
  const label = ai ? "🤖 AI 해설 (쓴 숫자를 원자료와 대조해 통과한 것만)" : "📝 자동 요약 (숫자 규칙)";
  return h("div", { class: "hz-say" }, h("span", { class: "hz-say-l" }, label),
    h("ul", en ? { "data-noi18n": "" } : {}, ...lines.map((l) => h("li", {}, l))));
}

const ST: Record<Signal["state"], [string, string]> = { good: ["🟢", "부담 덜함"], mid: ["🟡", "보통"], bad: ["🔴", "부담 큼"] };
function sigVal(x: Signal): string {
  if (x.key === "ocr") return `${x.value.toFixed(2)}%`;
  if (x.key === "value") return x.value.toFixed(0);
  if (x.key === "rent_vs_buy") return `${x.value > 0 ? "+" : ""}${x.value.toFixed(2)}%p`;
  return sign(x.value);
}
function sigCount(sg: Signal[]): string {
  const n = (k: Signal["state"]) => sg.filter((x) => x.state === k).length;
  return `덜함 ${n("good")} · 보통 ${n("mid")} · 큼 ${n("bad")}`;
}

function signalsSection(h: H, d: Housing): HTMLElement | null {
  const sg = d.signals;
  if (!sg?.length) return null;
  return h("section", { class: "costs" },
    h("div", { class: "board-head" }, h("h2", {}, "🚦 지금 사는 부담"), h("span", { class: "board-meta" }, sigCount(sg))),
    h("p", { class: "hz-p" }, "지금 집을 사는 사람에게 돈 부담이 덜한지 큰지만 봐요. 앞으로 오를지 내릴지는 위의 ‘집값 흐름 신호’에서 보세요. 렌트 줄만 세입자 기준이에요."),
    h("ul", { class: "hz-sig" }, ...sg.map((x) => h("li", { class: `hz-sig-row st-${x.state}` },
      h("span", { class: "hz-st" }, `${ST[x.state][0]} `, ST[x.state][1]),
      h("span", { class: "hz-sig-m" }, h("b", {}, x.label), h("span", {}, x.text), h("small", {}, x.rule)),
      h("span", { class: "hz-sig-v" }, sigVal(x))))),
    h("p", { class: "board-note" }, "숫자 기준으로만 정한 참고 표시예요. 🟢가 많다고 살 때라는 뜻이 아니고, 투자 조언이 아니에요."));
}

function mortgageTable(h: H, m: Mortgage): HTMLElement {
  const cols: [string, string][] = [["fl", "변동"], ["y1", "1년"], ["y2", "2년"], ["y3", "3년"], ["y5", "5년"]];
  const rows = m.banks.map((b) => {
    const v = (k: string) => b.special?.[k] ?? b.standard?.[k];
    return h("tr", {}, h("th", { scope: "row" }, b.bank, b.special ? h("small", { class: "hz-tag" }, "특별") : null),
      ...cols.map(([k]) => h("td", { class: `num${k === "y3" || k === "y5" ? " hz-hide-s" : ""}` }, pct(v(k), 2))));
  });
  rows.push(h("tr", { class: "hz-med" }, h("th", { scope: "row" }, "중간값"), ...cols.map(([k]) => h("td", { class: `num${k === "y3" || k === "y5" ? " hz-hide-s" : ""}` }, pct(m.median[k], 2)))));
  return h("div", {},
    h("h3", { class: "hz-h3" }, "큰 5개 은행 모기지 금리"),
    h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "은행"), ...cols.map(([k, l]) => h("th", { scope: "col", class: `num${k === "y3" || k === "y5" ? " hz-hide-s" : ""}` }, l)))),
      h("tbody", {}, ...rows))),
    h("p", { class: "board-note" }, "'특별'은 계약금 20% 이상(LVR 80% 이하) 특별금리, 없으면 기본 금리예요. 변동은 기본 금리. ", ext(h, m.url, "interest.co.nz ↗")));
}

/** 모기지 표 위에: 기간별 금리 곡선 + 1년 고정 vs OCR 추이 (기록이 두 번 이상일 때) */
function mortgageBlock(h: H, m: Mortgage, rates?: Housing["rates"]): HTMLElement {
  const box = mortgageTable(h, m);
  const extra = [
    m.stale ? h("p", { class: "board-note" }, T("⚠️ 이번에는 금리표를 받지 못해 지난 값을 보여 줘요.", "⚠️ Could not fetch the rate table this time; showing the last values.")) : null,
    termCurve(h, m), mortTrend(h, m, rates)].filter((x): x is HTMLElement => !!x);
  box.firstElementChild?.after(...extra);
  return box;
}

const TERMS: [string, string, string][] = [["m6", "6개월", "6 mo"], ["y1", "1년", "1 yr"], ["y2", "2년", "2 yr"], ["y3", "3년", "3 yr"], ["y4", "4년", "4 yr"], ["y5", "5년", "5 yr"]];
interface TermPt { l: string; med: number; lo: number; hi: number; loBanks: string[]; hiBanks: string[] }
/** 기간별(6개월~5년) 고정금리: 중간값 선 + 은행 간 범위 띠 + 변동금리 기준선 */
function termCurve(h: H, m: Mortgage): HTMLElement | null {
  const pts: TermPt[] = [];
  for (const [k, ko, en] of TERMS) {
    const bs = m.banks.map((b) => ({ bank: b.bank, v: b.special?.[k] ?? b.standard?.[k] })).filter((x): x is { bank: string; v: number } => typeof x.v === "number");
    const med = m.median[k];
    if (!bs.length || typeof med !== "number") continue;
    const lo = Math.min(...bs.map((x) => x.v)), hi = Math.max(...bs.map((x) => x.v));
    pts.push({ l: T(ko, en), med, lo, hi, loBanks: bs.filter((x) => x.v === lo).map((x) => x.bank), hiBanks: bs.filter((x) => x.v === hi).map((x) => x.bank) });
  }
  if (pts.length < 3) return null;
  const W = Math.round(Math.min(640, Math.max(300, (document.querySelector("main")?.clientWidth ?? innerWidth) - 40)));
  const Hh = W < 480 ? 196 : 214, L = 36, R = 14, T0 = 22, B = 26;
  const fl = typeof m.median.fl === "number" ? m.median.fl : null;
  const vals = pts.flatMap((p) => [p.lo, p.hi]).concat(fl != null ? [fl] : []);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.12 || 0.3; lo -= pad; hi += pad;
  const X = (i: number) => L + ((i + 0.5) / pts.length) * (W - L - R);
  const Y = (v: number) => T0 + (1 - (v - lo) / (hi - lo)) * (Hh - T0 - B);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "hz-chart", role: "img",
    "aria-label": `${T("기간별 고정금리 중간값", "Median fixed rate by term")}: ${pts.map((p) => `${p.l} ${p.med.toFixed(2)}%`).join(", ")}` });
  const step = niceStep((hi - lo) / 4);
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "hz-grid" }));
    const t = svgEl("text", { x: L - 6, y: Y(v) + 4, class: "hz-tick", "text-anchor": "end" }); t.textContent = `${+v.toFixed(2)}`; svg.append(t);
  }
  if (fl != null) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(fl), y2: Y(fl), class: "hz-ref" }));
    const t = svgEl("text", { x: W - R - 2, y: Y(fl) - 5, class: "hz-tick", "text-anchor": "end" }); t.textContent = `${T("변동금리", "Floating")} ${fl.toFixed(2)}%`; svg.append(t);
  }
  const band = pts.map((p, i) => `${X(i).toFixed(1)},${Y(p.hi).toFixed(1)}`).concat(pts.map((p, i) => `${X(i).toFixed(1)},${Y(p.lo).toFixed(1)}`).reverse()).join(" ");
  svg.append(svgEl("polygon", { points: band, class: "hz-mband" }),
    svgEl("polyline", { points: pts.map((p, i) => `${X(i).toFixed(1)},${Y(p.med).toFixed(1)}`).join(" "), class: "hz-line s-nz" }));
  const best = pts.reduce((a, p) => (p.med < a.med ? p : a));
  pts.forEach((p, i) => {
    const b = p === best;
    svg.append(svgEl("circle", { cx: X(i), cy: Y(p.med), r: b ? 5.5 : 4, class: "hz-dot s-nz" }));
    const v = svgEl("text", { x: X(i), y: Y(p.med) - 9, class: `hz-mv${b ? " best" : ""}`, "text-anchor": "middle" }); v.textContent = p.med.toFixed(2); svg.append(v);
    const xl = svgEl("text", { x: X(i), y: Hh - 7, class: "hz-tick", "text-anchor": "middle" }); xl.textContent = p.l; svg.append(xl);
  });
  const tip = h("div", { class: "hz-tip", hidden: "" });
  const cross = svgEl("line", { y1: T0, y2: Hh - B, class: "hz-cross", visibility: "hidden" });
  const hit = svgEl("rect", { x: L, y: T0, width: W - L - R, height: Hh - T0 - B, fill: "transparent" });
  svg.append(cross, hit);
  const show = (ev: PointerEvent) => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(pts.length - 1, Math.floor(((px - L) / (W - L - R)) * pts.length)));
    const p = pts[i];
    cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(h("b", {}, T(`${p.l} 고정`, `${p.l} fixed`)), h("span", {}, `${T("중간값", "Median")} ${p.med.toFixed(2)}%`),
      h("span", {}, `${T("가장 낮음", "Lowest")} ${p.lo.toFixed(2)}% · `, h("span", { "data-noi18n": "" }, p.loBanks.join(", "))),
      h("span", {}, `${T("가장 높음", "Highest")} ${p.hi.toFixed(2)}% · `, h("span", { "data-noi18n": "" }, p.hiBanks.join(", "))));
    tip.hidden = false;
    tip.style.left = `${Math.min(Math.max((X(i) / W) * r.width + 10, 0), Math.max(0, r.width - 180))}px`;
  };
  hit.addEventListener("pointermove", show as EventListener);
  hit.addEventListener("pointerdown", show as EventListener);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  const a = pts[0], z = pts[pts.length - 1], d = z.med - a.med;
  const span = `${a.l} ${a.med.toFixed(2)}% → ${z.l} ${z.med.toFixed(2)}%`;
  const shape = d > 0.1 ? T(`길게 묶을수록 비싼 모양(${span})`, `longer terms cost more (${span})`)
    : d < -0.1 ? T(`길게 묶을수록 싼 모양(${span})`, `longer terms cost less (${span})`) : T("기간과 상관없이 거의 같은 모양", "roughly flat across terms");
  return h("figure", { class: "hz-fig" },
    h("h4", { class: "hz-h4" }, T("기간별 고정금리 — 어느 기간이 싼가", "Fixed rates by term — which term is cheapest")),
    h("div", { class: "hz-legend" }, h("span", {}, h("i", { class: "hz-key s-nz" }), T("중간값", "Median")),
      h("span", {}, h("i", { class: "hz-key hz-mband-k" }), T("은행 간 범위 (가장 낮음~높음)", "Range across banks (low–high)"))),
    h("div", { class: "hz-wrap" }, svg as unknown as Node, tip),
    h("figcaption", { class: "board-note" }, T(`가장 낮은 기간은 ${best.l} 고정(중간값 ${best.med.toFixed(2)}%)이고, ${shape}이에요. 점을 누르면 은행별 최저·최고가 보여요.`,
      `Cheapest term: ${best.l} fixed (median ${best.med.toFixed(2)}%); ${shape}. Tap a point for the lowest and highest bank.`)));
}

/** 1년 고정 중간값 vs 기준금리 OCR — 수집할 때마다(한 달 두 번) 쌓은 기록 */
function mortTrend(h: H, m: Mortgage, rates?: Housing["rates"]): HTMLElement | null {
  const hs = (m.hist ?? []).filter((r) => typeof r[0] === "string" && typeof r[3] === "number");
  if (!hs.length) return null;
  const since = String(hs[0][0]).replace(/-/g, ".");
  const x = hs.map((r) => String(r[0]));
  const ser = rates?.series ?? [], lastM = ser[ser.length - 1]?.m ?? "";
  const ocrAt = (d: string): number | null => {
    const s = ser.find((p) => p.m === d.slice(0, 7)), c = rates?.nz?.changed_on;
    if (c && c.slice(0, 7) === d.slice(0, 7) && d < c && rates?.nz?.previous != null) return rates.nz.previous;   // 그 달 안에서 바뀌기 전 날짜
    return s ? s.nz : rates?.nz && d.slice(0, 7) > lastM ? rates.nz.value : null;
  };
  const months = new Set(x.map((q) => q.slice(0, 7))).size;
  const y1 = hs[hs.length - 1][3] as number, lastO = ocrAt(x[x.length - 1]), gap = lastO != null ? y1 - lastO : null;
  const gapKo = gap == null ? "" : ` 지금 1년 고정(${y1.toFixed(2)}%)이 기준금리(${lastO!.toFixed(2)}%)보다 ${Math.abs(gap).toFixed(2)}%p ${gap >= 0 ? "높아요" : "낮아요"}.`;
  const gapEn = gap == null ? "" : ` The 1-year fixed rate (${y1.toFixed(2)}%) is ${Math.abs(gap).toFixed(2)} pts ${gap >= 0 ? "above" : "below"} the OCR (${lastO!.toFixed(2)}%) now.`;
  // 한 달 안의 기록만으로는 평평한 선뿐이라, 두 달 이상 쌓일 때까지 그래프 대신 안내
  if (months < 2) return h("p", { class: "board-note" }, T(`1년 고정 금리·기준금리 추이는 ${since}부터 한 달에 두 번 기록 중이에요(${hs.length}번). 두 달 이상 쌓이면 그래프가 생겨요.${gapKo}`,
    `The 1-year fixed rate and OCR are logged twice a month from ${since} (${hs.length} entries); a chart appears once two months are covered.${gapEn}`));
  const fig = lineChart(h, x, [
    { key: "y1", name: T("1년 고정 (중간값)", "1-yr fixed (median)"), cls: "s-m1", pts: hs.map((r) => r[3] as number) },
    { key: "ocr", name: T("기준금리 OCR", "OCR"), cls: "s-ocr", pts: x.map(ocrAt) }],
  { label: T("모기지 1년 고정 금리와 기준금리 추이", "1-year fixed mortgage rate vs OCR"), unit: "%", fmt: (v) => `${v.toFixed(2)}%`,
    xTick: (q, i) => {
      if (i > 0 && q.slice(0, 7) === x[i - 1].slice(0, 7)) return null;
      const mo = +q.slice(5, 7);
      if (!(i === 0 || months <= 8 || mo % 3 === 1)) return null;
      return i === 0 || mo === 1 ? `${q.slice(2, 4)}.${mo}` : T(`${mo}월`, MON_EN[mo - 1]);
    },
    xLabel: (q) => q.replace(/-/g, ".") });
  return h("div", {}, h("h4", { class: "hz-h4" }, T("1년 고정 금리 vs 기준금리", "1-year fixed vs OCR")), fig,
    h("p", { class: "board-note" }, T(`${since}부터 한 달에 두 번 기록 (${hs.length}번). OCR은 달마다 마지막 값, 이번 달은 가장 최근 값이에요.${gapKo}`,
      `Logged twice a month from ${since} (${hs.length} entries). OCR is the last value of each month; this month shows the latest.${gapEn}`)));
}

const DIR: Record<string, [string, string]> = { up: ["▲", "오름"], down: ["▼", "내림"], mixed: ["◇", "엇갈림"], flat: ["–", "보합"] };
function fcList(h: H, title: string, items: Fc[] | undefined): HTMLElement | null {
  if (!items?.length) return null;
  const en = isEN();
  return h("div", { class: "hz-fc" }, h("h4", {}, title),
    h("ul", {}, ...items.map((x) => {
      const dir = x.dir ? DIR[x.dir] : null;
      return h("li", {},
        h("span", { class: `hz-dir hzd-${x.dir ?? "none"}` }, dir ? `${dir[0]} ${dir[1]}` : "–"),
        h("span", { class: "hz-fc-m" },
          !en && x.ko ? h("span", {}, x.ko) : null,
          h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer", class: x.ko && !en ? "hz-fc-orig" : "", "data-noi18n": "" }, x.title, " ↗"),
          h("small", {}, `${x.date} · `, h("span", { "data-noi18n": "" }, x.outlet))));
    })));
}

function outlookSection(h: H, d: Housing): HTMLElement | null {
  const o = d.outlook;
  if (!o || (!o.official && !o.nz?.length && !o.au?.length)) return null;
  const box = h("section", { class: "costs" },
    h("div", { class: "board-head" }, h("h2", {}, "🔭 전망"), h("span", { class: "board-meta" }, o.official?.name_ko ?? "")));
  const f = o.official;
  if (f?.house?.length) {
    const kindLabel: Record<string, string> = { actual: "실적", past: "지난 전망", forecast: "전망" };
    const rows: [string, Nums | undefined, (v: number) => string | Node][] = [
      ["집값 1년 변화", f.house, (v) => chg(h, v)], ["90일 은행 금리", f.bill90, (v) => pct(v)], ["실업률", f.unemp, (v) => pct(v)], ["물가 상승률", f.cpi, (v) => pct(v)]];
    box.append(h("h3", { class: "hz-h3" }, "재무부 공식 전망 (6월 말까지 1년)"),
      h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table hz-fct" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, ""), ...f.years.map((y, i) => h("th", { scope: "col", class: `num k-${f.kinds[i]}` }, `${y}`, h("small", {}, kindLabel[f.kinds[i]] ?? ""))))),
        h("tbody", {}, ...rows.filter(([, v]) => v?.length).map(([l, v, fm]) => h("tr", {}, h("th", { scope: "row" }, l),
          ...v!.map((x, i) => h("td", { class: `num k-${f.kinds[i]}` }, x == null ? "–" : fm(x)))))))),
      h("p", { class: "board-note" }, "연도는 그해 6월 말까지 1년이에요. '지난 전망'은 발표 때는 전망이었지만 기간이 이미 지난 해예요. 재무부 전망은 1년에 두세 번만 바뀌어요. ",
        f.url ? ext(h, f.url, "재무부 원문 ↗") : null));
  }
  const nz = fcList(h, "🇳🇿 뉴질랜드", o.nz), au = fcList(h, "🇦🇺 호주", o.au);
  if (nz || au) {
    box.append(h("h3", { class: "hz-h3" }, "은행·기관 전망 (최근 60일 뉴스 제목)"), h("div", { class: "hz-fcs" }, nz, au),
      h("p", { class: "board-note" }, "기관 이름과 전망 표현이 함께 있는 뉴스 제목만 모았어요(기관마다 가장 최근 1건). 한국어 한 줄은 AI 가 제목만 보고 쓴 것이라, 숫자·조건은 원문에서 확인하세요. 전망은 발표 때의 가정에 따라 자주 바뀌어요."));
  }
  return box;
}

// 렌트 vs 매수 계산기 ────────────────────────────────

interface CalcIn { price: number; rent: number; dep: number; rate: number; term: number; years: number; g: number; rg: number; ret: number; hold: number; sell: number; buyCost: number }
/** 달마다 계산. 사는 쪽: 팔면 남는 돈(집값−매도비용−남은 대출) + 렌트보다 덜 낸 만큼 투자한 돈. 빌리는 쪽: 계약금·매수비용 + 매달 덜 낸 만큼 투자한 돈. */
export function simulate(c: CalcIn): { buy: number[]; rent: number[]; pay: number } {
  const L = c.price * (1 - c.dep / 100), r = c.rate / 100 / 12, n = Math.max(1, c.term * 12);
  const pay = r > 0 ? (L * r) / (1 - Math.pow(1 + r, -n)) : L / n;
  const gm = Math.pow(1 + c.g / 100, 1 / 12), rm = Math.pow(1 + c.ret / 100, 1 / 12);
  let bal = L, P = c.price, rentW = c.rent, rp = c.price * c.dep / 100 + c.buyCost, bp = 0;
  const buy = [P * (1 - c.sell / 100) - bal], rent = [rp];
  for (let m = 1; m <= c.years * 12; m++) {
    let p = 0;
    if (bal > 0) { const it = bal * r; p = Math.min(pay, bal + it); bal = Math.max(0, bal + it - p); }
    const diff = p + (P * c.hold) / 100 / 12 - (rentW * 52) / 12;
    rp = rp * rm + Math.max(diff, 0);
    bp = bp * rm + Math.max(-diff, 0);
    P *= gm;
    if (m % 12 === 0) {
      rentW *= 1 + c.rg / 100;
      buy.push(P * (1 - c.sell / 100) - bal + bp);
      rent.push(rp);
    }
  }
  return { buy, rent, pay };
}
/** 사는 쪽과 빌리는 쪽이 같아지는 연 집값 상승률 (−10~20% 밖이면 null). */
export function breakEven(c: CalcIn): number | null {
  const f = (g: number) => { const s = simulate({ ...c, g }); return s.buy[s.buy.length - 1] - s.rent[s.rent.length - 1]; };
  let lo = -10, hi = 20;
  if (f(lo) > 0 || f(hi) < 0) return null;
  for (let i = 0; i < 40; i++) { const mid = (lo + hi) / 2; if (f(mid) > 0) hi = mid; else lo = mid; }
  return Math.round(((lo + hi) / 2) * 10) / 10;
}

const CALC_KEY = "hz-calc-v1";
function calcSection(h: H, d: Housing): HTMLElement | null {
  const regions = d.rent?.regions ?? [];
  const akl = d.nz?.qv?.auckland, nzAvg = d.nz?.qv?.avg;
  if (!regions.length || !(akl?.avg || nzAvg)) return null;
  const off = d.outlook?.official;
  const avg = (xs?: Nums, kinds?: string[]) => {
    const v = (xs ?? []).filter((x, i): x is number => x != null && kinds?.[i] === "forecast");
    return v.length ? Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 10) / 10 : null;
  };
  const gDef = avg(off?.house, off?.kinds), retDef = avg(off?.bond10, off?.kinds);
  const h60 = regions.find((r) => r.name === "Auckland Region")?.hist60 ?? [];
  let rgDef: number | null = null;
  if (h60.length >= 36) {
    const a = h60.slice(0, 3).reduce((s, x) => s + x[1], 0) / 3, b = h60.slice(-3).reduce((s, x) => s + x[1], 0) / 3;
    rgDef = Math.round((Math.pow(b / a, 12 / (h60.length - 3)) - 1) * 1000) / 10;
  }
  const rate = d.mortgage?.median?.y1 ?? null;
  const base = (reg: string) => {
    const r = regions.find((x) => x.name === reg) ?? regions[0];
    return { price: Math.round((reg === "Auckland Region" && akl?.avg ? akl.avg : nzAvg ?? akl!.avg!) / 1000) * 1000, rent: r.median };
  };
  type K = keyof CalcIn;
  const defs: CalcIn = { ...base("Auckland Region"), dep: 20, rate: rate ?? 5, term: 30, years: 7, g: gDef ?? 3, rg: rgDef ?? 3, ret: retDef ?? 4, hold: 1.5, sell: 3, buyCost: 3000 };
  let saved: Partial<CalcIn> & { region?: string } = {};
  try { saved = JSON.parse(localStorage.getItem(CALC_KEY) || "{}"); } catch { /* 저장소 없음 */ }
  let region = saved.region && regions.some((r) => r.name === saved.region) ? saved.region : "Auckland Region";
  const cur: CalcIn = { ...defs, ...base(region), ...Object.fromEntries(Object.entries(saved).filter(([k, v]) => k !== "region" && typeof v === "number")) };
  const edited = new Set(Object.keys(saved).filter((k) => k !== "region"));
  const save = () => {
    try { localStorage.setItem(CALC_KEY, JSON.stringify({ region, ...Object.fromEntries([...edited].map((k) => [k, cur[k as K]])) })); } catch { /* 무시 */ }
  };

  const fields: [K, string, string, string][] = [
    ["price", "집값 ($)", "1000", ""], ["rent", "주간 렌트 ($)", "10", ""], ["dep", "계약금 (%)", "1", ""],
    ["rate", "모기지 금리 (%/년)", "0.01", rate != null ? "지금 큰 은행 1년 특별금리 중간값" : "가정"],
    ["term", "대출 기간 (년)", "1", ""], ["years", "비교 기간 (년)", "1", ""],
    ["g", "집값 상승률 (%/년)", "0.1", gDef != null ? "재무부 전망 평균" : "가정"],
    ["rg", "렌트 상승률 (%/년)", "0.1", rgDef != null ? "오클랜드 최근 5년 연평균" : "가정"],
    ["ret", "남는 돈 투자 수익률 (%/년)", "0.1", retDef != null ? "재무부 10년 국채 전망 평균 (세전)" : "가정"],
    ["hold", "보유 비용 (집값의 %/년)", "0.1", "레이트·보험·수리 (가정)"], ["sell", "팔 때 비용 (%)", "0.1", "중개 수수료 등 (가정)"],
    ["buyCost", "살 때 비용 ($)", "500", "변호사·점검 (가정)"]];
  const inputs = new Map<K, HTMLInputElement>();
  const sel = h("select", { "aria-label": "지역" }, ...[...regions].sort((a, b) => regionPop(b.name) - regionPop(a.name)).map((r) => h("option", { value: r.name }, r.ko)));
  sel.value = region;
  const priceHint = h("small", {}, "");
  const out = h("div", {});
  const grid = h("div", { class: "hz-calc" },
    h("label", { class: "hz-in" }, h("span", {}, "지역"), sel, priceHint),
    ...fields.map(([k, label, step, hint]) => {
      const inp = h("input", { type: "number", step, min: k === "g" || k === "rg" || k === "ret" ? "-20" : "0", inputmode: "decimal", value: String(cur[k]) });
      inputs.set(k, inp);
      inp.addEventListener("input", () => { const v = parseFloat(inp.value); if (Number.isFinite(v)) { cur[k] = v; edited.add(k); save(); render(); } });
      return h("label", { class: "hz-in" }, h("span", {}, label), inp, hint ? h("small", {}, hint) : null);
    }));
  sel.addEventListener("change", () => {
    region = sel.value;
    const b = base(region);
    for (const k of ["price", "rent"] as const) { cur[k] = b[k]; edited.delete(k); inputs.get(k)!.value = String(b[k]); }
    save(); render();
  });
  const reset = h("button", { type: "button", class: "chip" }, "기본값으로");
  reset.addEventListener("click", () => {
    edited.clear(); region = "Auckland Region"; sel.value = region;
    Object.assign(cur, defs);
    for (const [k, inp] of inputs) inp.value = String(cur[k]);
    try { localStorage.removeItem(CALC_KEY); } catch { /* 무시 */ }
    render();
  });

  function render() {
    priceHint.textContent = region === "Auckland Region" && akl?.avg ? "집값 기본값: 오클랜드 평균 (QV)" : "집값 기본값: 전국 평균 (QV) — 그 지역 시세로 바꾸세요";
    const c = { ...cur, years: Math.max(1, Math.min(30, Math.round(cur.years))) };
    const s = simulate(c), N = c.years, bN = s.buy[N], rN = s.rent[N], gap = bN - rN;
    const be = breakEven(c);
    out.replaceChildren(
      h("div", { class: "hz-tiles hz-4" },
        tile(h, `${N}년 뒤 사기`, moneyS(bN), "집 팔고 대출 갚은 뒤 + 아낀 돈 투자"),
        tile(h, `${N}년 뒤 빌리기`, moneyS(rN), "계약금·매수 비용과 아낀 돈 투자"),
        tile(h, "차이", moneyS(Math.abs(gap)), gap >= 0 ? "사는 쪽이 유리" : "빌리는 쪽이 유리"),
        tile(h, "월 상환액", `$${Math.round(s.pay).toLocaleString("en-NZ")}`, `첫 달 렌트 $${Math.round((c.rent * 52) / 12).toLocaleString("en-NZ")}`,
          be != null ? `손익분기 집값 상승률 연 ${be.toFixed(1)}%` : undefined)),
      lineChart(h, s.buy.map((_, i) => String(i)), [
        { key: "buy", name: "사기", cls: "s-nz", pts: s.buy },
        { key: "rent", name: "빌리기", cls: "s-au", pts: s.rent }],
      { label: "사기와 빌리기의 순자산 비교", unit: "", fmt: moneyS, xTick: (_x, i) => (N <= 10 || i % 5 === 0 || i === N ? String(i) : null), xLabel: (x) => `${x}년 뒤` }));
  }
  render();
  return h("section", { class: "costs" },
    h("div", { class: "board-head" }, h("h2", {}, "🧮 렌트 vs 매수 계산기"), reset),
    h("p", { class: "hz-p" }, "같은 돈을 쓴다고 보고, 덜 내는 쪽이 아낀 돈을 투자한다고 계산해요. 가로축은 지금부터 지난 햇수예요."),
    grid, out,
    h("p", { class: "board-note" }, "단순화한 계산이에요: 금리는 기간 내내 같고, 세금(투자 수익 세금 등)·큰 수리비·이사 비용은 넣지 않았어요. 기본값 중 '가정'은 바꿔 보세요. 입력값은 이 기기에만 저장돼요. 투자 조언이 아니에요."));
}

// ── 뉴질랜드 16개 지역 렌트 지도 (Tenancy Services 신규 계약, 화면은 regionmap.ts) ─────────────
// 지도 모양 타일 [열, 행] — 북섬 0~4행, 쿡 해협 아래 남섬 5~7행. 키는 scripts/housing.py REGION_CODE 와 같음
const NZ_POS: Record<string, [number, number]> = {
  NTL: [2, 0], AKL: [2, 1], WKO: [2, 2], BOP: [3, 2], GIS: [4, 2], TKI: [1, 3], MWT: [2, 3], HKB: [3, 3], WGN: [2, 4],
  TAS: [0, 5], NSN: [1, 5], MBH: [2, 5], WTC: [0, 6], CAN: [1, 6], STL: [0, 7], OTA: [1, 7],
};
const NZ_SHORT: Record<string, string> = { BOP: "베이오브\n플렌티", MWT: "마나와투", WTC: "웨스트\n코스트" };
const NZ_CITY: Record<string, string> = {
  NTL: "왕가레이", WKO: "해밀턴·타우포", BOP: "타우랑가·로토루아", TKI: "뉴플리머스", MWT: "파머스턴노스·왕가누이", HKB: "네이피어·헤이스팅스",
  WGN: "웰링턴·로어헛", TAS: "리치먼드·모투에카", MBH: "블레넘", WTC: "그레이마우스·호키티카", CAN: "크라이스트처치·티마루", OTA: "더니든·퀸스타운", STL: "인버카길",
};
const NZ_KINDS: KindCfg[] = [
  { key: "rent", label: "렌트", chip: "💵 주간 렌트", unit: "주간 렌트 중간값", tileUnit: "주간 중간값", fmt: (v) => (v == null ? "–" : `$${Math.round(v)}`),
    band: 1, steps: [3, 6], nText: (n) => `최근 3개월 신규 계약 ${n.toLocaleString("en-NZ")}건` },
  { key: "lodged", label: "신규 계약", chip: "📝 신규 계약 수", unit: "한 달 신규 계약", tileUnit: "한 달",
    fmt: (v) => (v == null ? "–" : `${Math.round(v).toLocaleString("en-NZ")}건`), band: 3, steps: [10, 20] },
];

function nzRentMap(h: H, r: NonNullable<Housing["rent"]>, updated?: string): HTMLElement | null {
  const areas = r.regions.filter((x) => x.code && x.trend && NZ_POS[x.code]).map((x) => ({ code: x.code!, ko: x.ko, t: x.trend! }));
  if (!r.recent || !r.prev || areas.length < 10) return null;
  return regionMap(h, {
    title: "🗺 뉴질랜드 16개 지역 렌트 — 오르나 내리나", meta: `신규 계약 ${ymFull(r.recent[0])}~${ymFull(r.recent[2])} · Tenancy Services`,
    place: "뉴질랜드", noun: "지역", deal: "신규 계약", cmp: "yoy", kinds: NZ_KINDS, areas,
    pos: NZ_POS, cols: 5, side: true, nameW: "6.6em", divider: { row: 5, cls: "strait" },
    short: (a) => NZ_SHORT[a.code] ?? a.ko, sub: (a) => NZ_CITY[a.code] ?? "",
    recent: r.recent, prev: r.prev, span: "2년",
    hint: "👆 지역을 누르면 렌트·신규 계약 2년 흐름이 나와요.",
    na: ["자료 부족", "자료 부족"],
    notes: [
      "렌트는 그 달 새로 맡겨진 렌트 보증금(신규 임대 계약)의 주간 렌트 중간값이에요. 이미 살고 있는 세입자의 렌트는 들어 있지 않아요.",
      "렌트와 계약 수는 계절을 타서(연초 이사철 등) 직전 3개월 비교에는 계절 영향이 섞여요. 그래서 기본은 1년 전 같은 3개월과 비교해요.",
      `렌트는 ±1%, 신규 계약 수는 ±3% 안을 보합으로 봐요. 3개월 신규 계약이 ${r.min_n ?? 30}건 미만이면 판정하지 않아요.`,
      "새 계약 수가 줄면 이사가 줄거나 임대 매물이 늘어난 신호일 수 있어요."],
    updated: updated?.slice(0, 10), sources: [{ label: "Tenancy Services 렌트 보증금", url: r.url }],
  });
}
