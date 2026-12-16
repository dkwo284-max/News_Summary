// 이민 탭 '이민자·유학생 추이': 연도별 비교 + 매달 최근 12개월 누적(실시간 추세) (자료: migration.json, scripts/migration.py — AI 없음)
import { lineChart } from "./housing";

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

type Visa = Partial<Record<"work" | "student" | "residence" | "visitor" | "citizen" | "other", number>>;
interface Agg { arr?: number; dep?: number; net?: number; nz_net?: number; oth_net?: number; kr_arr?: number; kr_net?: number; visa?: Visa; kr_visa?: Visa }
interface Annual extends Agg { y: number; months: number; prev_same?: Agg }
interface Roll extends Agg { m: string }
interface Trend { now: number; prev3: number | null; prev12: number | null; chg3: number | null; yoy: number | null; yoy_pct: number | null; state: "up" | "down" | "flat" }
interface Enrol { y: number; n: number | null; src: string; url: string }
export interface MigData {
  updated: string; latest: string; latest_label: string; provisional_from: string | null;
  release: { month: string; url: string; title: string };
  annual: Annual[]; roll: Roll[]; trend: Record<string, Trend>; peak_net: { m: string; net: number } | null;
  students: { enrol: Enrol[]; ytd: { y: number; label: string; label_en: string; n: number; yoy: number; src: string; url: string } };
  wealth?: Wealth;
  sources: { label: string; url: string }[];
}
interface Wealth {
  net: { y: number; n: number | null; kind: string; kind_en: string; src: string; url: string }[];
  score: { y: number; rank: number; score: number; first: string; first_en: string; src: string; url: string };
  aip: { since: string; asof: string; apps: number; people: number; src: string; url: string; invest_bn: number; invest_asof: string; invest_src: string; invest_url: string };
  caveat_url: string;
}

const EN = (): boolean => !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;
const T = (ko: string, en: string) => (EN() ? en : ko);
const num = (v: number | null | undefined) => (v == null ? "–" : Math.round(v).toLocaleString(EN() ? "en-NZ" : "ko-KR"));
const sgn = (v: number | null | undefined) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${num(Math.abs(v))}`);
const pct = (v: number | null | undefined) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`);
const MON_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const mLabel = (m: string) => (EN() ? `${MON_EN[+m.slice(5) - 1]} ${m.slice(0, 4)}` : `${m.slice(0, 4)}년 ${+m.slice(5)}월`);
const kShort = (v: number) => { const a = Math.abs(v); return a >= 1e4 ? `${Math.round(v / 1000)}k` : a >= 1000 ? `${+(v / 1000).toFixed(1)}k` : `${v}`; };
const ext = { target: "_blank", rel: "noopener noreferrer" };
const safe = (u: string) => (/^https:\/\//.test(u) ? u : "#");
const STATE: Record<Trend["state"], [string, string, string]> = { up: ["▲", "증가 중", "Rising"], down: ["▼", "감소 중", "Falling"], flat: ["■", "보합", "Flat"] };
const VISA: { k: keyof Visa | "etc"; ko: string; en: string }[] = [
  { k: "work", ko: "취업", en: "Work" }, { k: "student", ko: "유학", en: "Student" }, { k: "residence", ko: "영주(거주)", en: "Residence" },
  { k: "citizen", ko: "NZ·호주 시민", en: "NZ & Aus citizens" }, { k: "etc", ko: "방문·기타", en: "Visitor & other" },
];
const visaVal = (v: Visa | undefined, k: keyof Visa | "etc") => (v ? (k === "etc" ? (v.visitor ?? 0) + (v.other ?? 0) : v[k] ?? null) : null);

const NS = "http://www.w3.org/2000/svg";
const svgEl = (tag: string, attrs: Record<string, string | number>) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  return e;
};
function niceStep(raw: number): number {
  const p = 10 ** Math.floor(Math.log10(raw || 1));
  const m = raw / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
}
/** 위(또는 아래) 끝만 둥근 막대 */
function barPath(x: number, y0: number, y1: number, w: number, roundEnd: boolean): string {
  const up = y1 < y0, h = Math.abs(y1 - y0), r = roundEnd ? Math.min(4, w / 2, h) : 0;
  if (up) return `M${x},${y0}V${y1 + r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 + r}V${y0}Z`;
  return `M${x},${y0}V${y1 - r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 - r}V${y0}Z`;
}

interface BarSeries { name: string; cls: string; vals: (number | null)[] }
/** 연도별 막대: 쌓기(양수) 또는 위아래로 갈라 쌓기(음수는 아래로) + 합계 점. 축 하나, 마우스·터치로 그 해 값. */
function barChart(h: H, cats: string[], series: BarSeries[], o: { label: string; total?: (number | null)[]; totalName?: string; partial?: number; ref?: { v: number; label: string }; dots?: boolean;
  catText?: (i: number) => string; tipExtra?: (i: number) => (string | null)[]; labelLast?: boolean }): HTMLElement {
  const W = Math.round(Math.min(640, Math.max(300, (document.querySelector("main")?.clientWidth ?? innerWidth) - 40)));
  const Hh = W < 480 ? 210 : 230, L = 40, R = 10, T0 = 18, B = 26;
  let hi = 0, lo = 0;
  cats.forEach((_, i) => {
    let p = 0, n = 0;
    for (const s of series) { const v = s.vals[i]; if (v == null) continue; if (v >= 0) p += v; else n += v; }
    hi = Math.max(hi, p, o.total?.[i] ?? 0, o.ref?.v ?? 0); lo = Math.min(lo, n, o.total?.[i] ?? 0);
  });
  const step = niceStep((hi - lo) / 4 || 1);
  hi = Math.ceil(hi / step) * step; lo = Math.floor(lo / step) * step;
  const band = (W - L - R) / cats.length, bw = Math.max(6, Math.min(34, band * 0.64));
  const X = (i: number) => L + band * i + (band - bw) / 2;
  const Y = (v: number) => T0 + (1 - (v - lo) / (hi - lo || 1)) * (Hh - T0 - B);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "hz-chart", role: "img", "aria-label": o.label });
  for (let v = lo; v <= hi + 1e-9; v += step) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: v === 0 ? "mg-zero" : "hz-grid" }));
    const t = svgEl("text", { x: L - 6, y: Y(v) + 4, class: "hz-tick", "text-anchor": "end" }); t.textContent = kShort(v); svg.append(t);
  }
  if (o.ref) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(o.ref.v), y2: Y(o.ref.v), class: "hz-ref" }));
    const t = svgEl("text", { x: W - R, y: Y(o.ref.v) - 5, class: "hz-tick", "text-anchor": "end" }); t.textContent = o.ref.label; svg.append(t);
  }
  const every = Math.ceil(cats.length / Math.floor((W - L - R) / 34));
  cats.forEach((c, i) => {
    const part = i === o.partial;
    let up = 0, dn = 0;
    const segs = series.map((s) => ({ s, v: s.vals[i] })).filter((x) => x.v != null && x.v !== 0);
    const lastUp = segs.filter((x) => x.v! > 0).pop(), lastDn = segs.filter((x) => x.v! < 0).pop();
    for (const { s, v } of segs) {
      const a = v! > 0 ? up : dn, b = a + v!;
      svg.append(svgEl("path", { d: barPath(X(i), Y(a), Y(b), bw, (v! > 0 ? lastUp : lastDn)?.s === s), class: `mg-bar ${s.cls}${part ? " part" : ""}` }));
      if (v! > 0) up = b; else dn = b;
    }
    if (!segs.length) { const t = svgEl("text", { x: X(i) + bw / 2, y: Y(0) - 6, class: "hz-tick", "text-anchor": "middle" }); t.textContent = "?"; svg.append(t); }
    const tv = o.total?.[i];
    if (tv != null && series.length > 1 && o.dots !== false) svg.append(svgEl("circle", { cx: X(i) + bw / 2, cy: Y(tv), r: Math.min(4.5, bw / 2.4), class: "mg-dot" }));
    if (o.labelLast && i === cats.length - 1) {
      const v = tv ?? up;
      const t = svgEl("text", { x: X(i) + bw / 2, y: Math.max(11, Y(Math.max(v, up)) - 6), class: "hz-end", "text-anchor": "middle" }); t.textContent = kShort(Math.round(v)); svg.append(t);
    }
    if (i % every === (cats.length - 1) % every || part) {
      const t = svgEl("text", { x: X(i) + bw / 2, y: Hh - 8, class: "hz-tick", "text-anchor": "middle" });
      t.textContent = part ? `${c.slice(2)}*` : cats.length > 8 ? `'${c.slice(2)}` : c; svg.append(t);
    }
  });
  const tip = h("div", { class: "hz-tip", hidden: "" });
  const hit = svgEl("rect", { x: L, y: T0, width: W - L - R, height: Hh - T0 - B, fill: "transparent" });
  const hl = svgEl("rect", { y: T0, height: Hh - T0 - B, width: band, class: "mg-hl", visibility: "hidden" });
  svg.insertBefore(hl, svg.firstChild);
  svg.append(hit);
  const wrap = h("div", { class: "hz-wrap" }, svg as unknown as Node, tip);
  const show = (ev: PointerEvent) => {
    const r = svg.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(cats.length - 1, Math.floor((px - L) / band)));
    hl.setAttribute("x", String(L + band * i)); hl.setAttribute("visibility", "visible");
    tip.replaceChildren(h("b", {}, o.catText ? o.catText(i) : cats[i]),
      ...series.map((s) => h("span", {}, h("i", { class: `mg-key ${s.cls}` }), `${s.name} ${s.vals[i] == null ? T("자료 없음", "no data") : (series.length > 1 && s.vals.some((x) => (x ?? 0) < 0) ? sgn(s.vals[i]) : num(s.vals[i]))}`)),
      o.total && series.length > 1 ? h("span", { class: "mg-tip-total" }, `${o.totalName ?? T("합계", "Total")} ${s0(o.total[i])}`) : "",
      ...(o.tipExtra?.(i) ?? []).filter(Boolean).map((x) => h("span", { class: "mg-tip-note" }, x!)));
    tip.hidden = false;
    const left = ((L + band * (i + 1)) / W) * r.width;
    tip.style.left = `${Math.min(Math.max(left + 6, 0), r.width - 170)}px`;
  };
  const s0 = (v: number | null | undefined) => (series.some((s) => s.vals.some((x) => (x ?? 0) < 0)) ? sgn(v) : num(v));
  hit.addEventListener("pointermove", show as EventListener);
  hit.addEventListener("pointerdown", show as EventListener);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; hl.setAttribute("visibility", "hidden"); });
  const legend = series.length > 1 ? h("div", { class: "hz-legend mg-legend" },
    ...series.map((s) => h("span", {}, h("i", { class: `mg-key ${s.cls}` }), s.name)),
    o.total && o.dots !== false ? h("span", {}, h("i", { class: "mg-key dot" }), o.totalName ?? T("합계", "Total")) : null) : null;
  return h("figure", { class: "hz-fig" }, legend, wrap);
}

function tile(h: H, label: string, value: string, sub: string | Node, cls = ""): HTMLElement {
  return h("div", { class: `hz-tile ${cls}` }, h("span", { class: "hz-tl" }, label), h("b", { class: "hz-tv" }, value), h("span", { class: "hz-ts" }, sub));
}
function pill(h: H, t: Trend | undefined): HTMLElement | null {
  if (!t) return null;
  const [ic, ko, en] = STATE[t.state];
  return h("span", { class: `mg-pill ${t.state}` }, `${ic} ${T(ko, en)}`);
}
function table(h: H, head: string[], rows: (string | number)[][]): HTMLElement {
  return h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
    h("thead", {}, h("tr", {}, ...head.map((x, i) => h("th", { class: i ? "num" : "" }, x)))),
    h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((x, i) => h(i ? "td" : "th", { class: i ? "num" : "" }, String(x))))))));
}

// ── 이민자 ───────────────────────────────────────────────────
/** 정당 이민 정책 타임라인(policy.json) 중 정부의 발표·시행만 — 공약은 빼고 차트에 세로 표시 */
export interface PolicyEvent { date: string; party: string; dir: string; title: string }
const DIR_ICON: Record<string, [string, string, string]> = { loosen: ["↗", "완화", "eased"], tighten: ["↘", "강화", "tightened"], keep: ["＝", "정리·유지", "kept"], mixed: ["±", "혼합", "mixed"], review: ["?", "검토", "review"] };
function policyMarks(events: PolicyEvent[] | undefined, from: string, to: string) {
  return (events ?? []).filter((e) => (e.party === "gov" || /정부/.test(e.title)) && e.date.slice(0, 7) >= from && e.date.slice(0, 7) <= to)
    .sort((a, b) => a.date.localeCompare(b.date))
    .map((e, i) => ({ n: i + 1, m: e.date.slice(0, 7), dir: DIR_ICON[e.dir] ?? ["", "", ""], title: e.title }));
}
const RKEY = "mg-roll";

function migrantsView(h: H, d: MigData, events?: PolicyEvent[]): HTMLElement {
  const tr = d.trend, net = tr.net, last = d.roll[d.roll.length - 1], yearAgo = d.roll[d.roll.length - 13];
  const box = h("div", { class: "mg-view" });

  // 한 줄 판정 (숫자는 모두 자료에서 계산)
  const s: (Node | string)[] = [];
  if (net) {
    s.push(T(`최근 12개월(~${mLabel(d.latest)}) 순유입은 `, `Net migration over the last 12 months (to ${mLabel(d.latest)}) was `),
      h("b", {}, `${sgn(net.now)}${T("명", "")}`),
      T(`으로 1년 전(${sgn(net.prev12)}명)보다 ${net.yoy! >= 0 ? "많고" : "적고"}, 3개월 전보다 ${sgn(net.chg3)}명이라 `, `, ${net.yoy! >= 0 ? "up" : "down"} from ${sgn(net.prev12)} a year earlier and ${sgn(net.chg3)} vs three months ago — `),
      h("b", {}, T(STATE[net.state][1] + "이에요", STATE[net.state][2].toLowerCase())), ". ");
  }
  if (tr.arr && tr.dep) s.push(T(`들어온 사람 ${num(tr.arr.now)}명(${pct(tr.arr.yoy_pct)}), 떠난 사람 ${num(tr.dep.now)}명(${pct(tr.dep.yoy_pct)}).`,
    `${num(tr.arr.now)} arrived (${pct(tr.arr.yoy_pct)}) and ${num(tr.dep.now)} left (${pct(tr.dep.yoy_pct)}).`));
  // 도착 변화를 가장 크게 이끈 비자
  if (last?.visa && yearAgo?.visa) {
    const ch = VISA.map((v) => ({ v, d: (visaVal(last.visa, v.k) ?? 0) - (visaVal(yearAgo.visa, v.k) ?? 0), b: visaVal(yearAgo.visa, v.k) ?? 0 }))
      .sort((a, b) => Math.abs(b.d) - Math.abs(a.d))[0];
    if (ch && ch.d) s.push(" ", T(`1년 새 가장 크게 변한 건 ${ch.v.ko} 비자 도착(${sgn(ch.d)}명, ${pct(ch.b ? (ch.d / ch.b) * 100 : null)})이에요.`,
      `The biggest change was ${ch.v.en.toLowerCase()} visa arrivals (${sgn(ch.d)}, ${pct(ch.b ? (ch.d / ch.b) * 100 : null)}).`));
  }
  if (last?.nz_net != null && last.oth_net != null) s.push(" ", T(`뉴질랜드 시민은 ${sgn(last.nz_net)}명, 그 밖의 국적은 ${sgn(last.oth_net)}명 순이동.`,
    `NZ citizens: ${sgn(last.nz_net)}; non-NZ citizens: ${sgn(last.oth_net)}.`));
  if (tr.kr_arr) s.push(" ", T(`한국에서 온 장기 이주자는 ${num(tr.kr_arr.now)}명(${pct(tr.kr_arr.yoy_pct)})`, `Long-term arrivals from Korea: ${num(tr.kr_arr.now)} (${pct(tr.kr_arr.yoy_pct)})`),
    last?.kr_visa?.student ? T(`, 그중 유학 비자 ${num(last.kr_visa.student)}명.`, `, incl. ${num(last.kr_visa.student)} on student visas.`) : ".");
  if (d.peak_net && net) s.push(" ", T(`정점(${mLabel(d.peak_net.m)}, ${sgn(d.peak_net.net)}명)의 ${Math.round((net.now / d.peak_net.net) * 100)}% 수준.`,
    `That is ${Math.round((net.now / d.peak_net.net) * 100)}% of the peak (${mLabel(d.peak_net.m)}, ${sgn(d.peak_net.net)}).`));
  box.append(h("p", { class: "mg-verdict" }, ...s));

  const tiles = h("div", { class: "hz-tiles hz-4" },
    tile(h, T("순유입 · 최근 12개월", "Net · last 12 months"), sgn(net?.now), h("span", {}, pill(h, net), " ", T(`1년 전 ${sgn(net?.prev12)}`, `year ago ${sgn(net?.prev12)}`))),
    tile(h, T("들어온 사람", "Arrivals"), num(tr.arr?.now), h("span", {}, pill(h, tr.arr), " ", T(`전년 대비 ${pct(tr.arr?.yoy_pct)}`, `${pct(tr.arr?.yoy_pct)} y/y`))),
    tile(h, T("떠난 사람", "Departures"), num(tr.dep?.now), h("span", {}, pill(h, tr.dep), " ", T(`전년 대비 ${pct(tr.dep?.yoy_pct)}`, `${pct(tr.dep?.yoy_pct)} y/y`))),
    tr.kr_arr
      ? tile(h, T("🇰🇷 한국에서 온 이주자", "🇰🇷 Arrivals from Korea"), num(tr.kr_arr.now), h("span", {}, pill(h, tr.kr_arr), " ", T(`전년 대비 ${pct(tr.kr_arr.yoy_pct)}`, `${pct(tr.kr_arr.yoy_pct)} y/y`)))
      : tile(h, T("유학 비자 도착", "Student visa arrivals"), num(tr.student?.now), h("span", {}, pill(h, tr.student), " ", T(`전년 대비 ${pct(tr.student?.yoy_pct)}`, `${pct(tr.student?.yoy_pct)} y/y`))));
  box.append(tiles);

  // ① 실시간 추세: 매달 최근 12개월 합계 (+ 정부 정책 발표·시행 번호 표시, 10년 ↔ 최근 2년)
  const ev = policyMarks(events, d.roll[0]?.m ?? "", d.latest);
  let range = "all";
  try { range = sessionStorage.getItem(RKEY) === "2y" ? "2y" : "all"; } catch { /* 무시 */ }
  const slot = h("div", {});
  const rangeBox = h("div", { class: "mg-range", role: "group", "aria-label": T("기간", "Range") });
  const btns = ([["all", T("10년", "10 years")], ["2y", T("최근 2년", "Last 2 years")]] as const).map(([r, l]) => {
    const b = h("button", { type: "button", class: "chip", "data-r": r, "aria-pressed": "false" }, l);
    b.onclick = () => { range = r; try { sessionStorage.setItem(RKEY, r); } catch { /* 무시 */ } drawRoll(); };
    rangeBox.append(b);
    return b;
  });
  const drawRoll = () => {
    const roll = range === "2y" ? d.roll.slice(-25) : d.roll;
    slot.replaceChildren(lineChart(h, roll.map((r) => r.m), [
      { key: "arr", name: T("들어온 사람", "Arrivals"), cls: "s-nz", pts: roll.map((r) => r.arr ?? null) },
      { key: "dep", name: T("떠난 사람", "Departures"), cls: "s-au", pts: roll.map((r) => r.dep ?? null) },
      { key: "net", name: T("순유입", "Net"), cls: "s-net", pts: roll.map((r) => r.net ?? null) },
    ], { label: T("최근 12개월 이민자 도착·출국·순유입 추이", "Rolling 12-month migrant arrivals, departures and net"), unit: "", ref: 0,
      fmt: (v) => num(v), xLabel: (m) => T(`~${mLabel(m)} 12개월`, `12 months to ${mLabel(m)}`),
      xTick: range === "2y" ? (m) => (m.endsWith("-01") ? m.slice(0, 4) : m.endsWith("-07") ? T("7월", "Jul") : null) : undefined,
      marks: ev.map((e) => ({ x: e.m, n: e.n, title: `${e.dir[0]} ${e.title}` })) }));
    btns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.r === range)));
  };
  box.append(h("h3", { class: "hz-h3" }, T("📡 실시간 추세 — 매달 '최근 12개월 합계'", "📡 Live trend — rolling 12-month totals")),
    h("p", { class: "mg-sub" }, T("매달 발표 때마다 한 점씩 늘어요. 선이 올라가면 늘고 있다는 뜻이에요. 그래프를 누르면 그 달 값.", "One new point each monthly release. Rising line = growing. Tap the chart for values.")),
    rangeBox, slot);
  drawRoll();
  if (ev.length) box.append(h("ol", { class: "mg-marks", "aria-label": T("그래프 번호: 정부 이민 정책 발표·시행", "Chart markers: government immigration policy") },
    ...ev.map((e) => h("li", {}, h("span", { class: "mg-mn", "aria-hidden": "true" }, String(e.n)),
      h("span", {}, `${mLabel(e.m)} · ${e.dir[0]} ${T(e.dir[1], e.dir[2])} · `, e.title)))),
  h("p", { class: "mg-note" }, T("번호는 정부의 이민 정책 발표·시행이에요(정당 공약은 뺌). 정책은 보통 몇 달~1년 뒤에야 숫자에 나타나요. 자세한 내용은 아래 '정당 이민 정책'.",
    "Numbers mark government immigration announcements or changes (party pledges excluded). Effects usually show up months later. Details in the party policy tracker below.")));
  if (d.provisional_from) box.append(h("p", { class: "mg-note" }, T(`${mLabel(d.provisional_from)} 이후 값은 잠정치라 다음 발표에서 조금씩 고쳐져요.`, `Values from ${mLabel(d.provisional_from)} are provisional and get revised.`)));

  // ② 연도별 순유입: 외국인(위) vs 뉴질랜드 시민(아래)
  const yrs = d.annual.map((a) => String(a.y));
  const pi = d.annual.findIndex((a) => a.months < 12);
  const partTxt = (i: number) => (d.annual[i].months < 12 ? T(`${d.annual[i].y}년 (1~${d.annual[i].months}월)`, `${d.annual[i].y} (Jan–${MON_EN[d.annual[i].months - 1]})`) : T(`${d.annual[i].y}년`, String(d.annual[i].y)));
  const hasNz = d.annual.some((a) => a.nz_net != null);
  box.append(h("h3", { class: "hz-h3" }, T("📅 연도별 순유입", "📅 Net migration by year")),
    hasNz ? h("p", { class: "mg-sub" }, T("위로 쌓인 건 외국 국적의 순유입, 아래는 뉴질랜드 시민의 순유출(호주 등으로). 점이 둘을 합친 순유입이에요.", "Above zero: net gain of non-NZ citizens. Below: net loss of NZ citizens. The dot is total net.")) : "",
    barChart(h, yrs, hasNz ? [
      { name: T("외국 국적", "Non-NZ citizens"), cls: "c1", vals: d.annual.map((a) => a.oth_net ?? null) },
      { name: T("뉴질랜드 시민", "NZ citizens"), cls: "c2", vals: d.annual.map((a) => a.nz_net ?? null) },
    ] : [{ name: T("순유입", "Net"), cls: "c1", vals: d.annual.map((a) => a.net ?? null) }],
    { label: T("연도별 순유입", "Net migration by year"), total: d.annual.map((a) => a.net ?? null), totalName: T("순유입", "Net"), partial: pi >= 0 ? pi : undefined,
      catText: partTxt, labelLast: false,
      tipExtra: (i) => [T(`들어옴 ${num(d.annual[i].arr)} · 떠남 ${num(d.annual[i].dep)}`, `In ${num(d.annual[i].arr)} · out ${num(d.annual[i].dep)}`)] }));

  // ③ 연도별 도착: 비자 종류
  box.append(h("h3", { class: "hz-h3" }, T("🛂 연도별 도착 — 어떤 비자로 왔나", "🛂 Arrivals by year — by visa")),
    barChart(h, yrs, VISA.map((v, k) => ({ name: T(v.ko, v.en), cls: `c${k + 1}`, vals: d.annual.map((a) => visaVal(a.visa, v.k)) })),
      { label: T("연도별 비자 종류별 도착", "Arrivals by visa type and year"), total: d.annual.map((a) => a.arr ?? null), totalName: T("전체 도착", "All arrivals"), dots: false,
        partial: pi >= 0 ? pi : undefined, catText: partTxt, labelLast: true }));
  const cur = pi >= 0 ? d.annual[pi] : null;
  if (cur?.prev_same) {
    const p = cur.prev_same, stu = visaVal(cur.visa, "student"), pstu = visaVal(p.visa, "student");
    box.append(h("p", { class: "mg-note" }, T(`* ${cur.y}년은 1~${cur.months}월 합계. 작년 같은 기간과 비교하면 도착 ${pct(((cur.arr! - p.arr!) / p.arr!) * 100)}, 순유입 ${sgn(cur.net)} (작년 ${sgn(p.net)}), 유학 비자 도착 ${pct(stu && pstu ? ((stu - pstu) / pstu) * 100 : null)}.`,
      `* ${cur.y} covers Jan–${MON_EN[cur.months - 1]}. Versus the same months last year: arrivals ${pct(((cur.arr! - p.arr!) / p.arr!) * 100)}, net ${sgn(cur.net)} (vs ${sgn(p.net)}), student arrivals ${pct(stu && pstu ? ((stu - pstu) / pstu) * 100 : null)}.`)));
  }

  // ④ 한국에서 온 이주자: 연도별·비자별
  if (d.annual.some((a) => a.kr_visa && Object.keys(a.kr_visa).length)) {
    box.append(h("h3", { class: "hz-h3" }, T("🇰🇷 한국에서 온 이주자 — 어떤 비자로 왔나", "🇰🇷 Arrivals from Korea — by visa")),
      h("p", { class: "mg-sub" }, T("마지막 거주국이 한국인 장기 도착자(국적 무관). 나라별 자료는 도착만 있어요.", "Long-term arrivals whose last country of residence was Korea (any citizenship). Arrivals only.")),
      barChart(h, yrs, VISA.map((v, k) => ({ name: T(v.ko, v.en), cls: `c${k + 1}`, vals: d.annual.map((a) => visaVal(a.kr_visa, v.k)) })),
        { label: T("한국에서 온 이주자 연도별 비자 종류", "Arrivals from Korea by visa and year"), total: d.annual.map((a) => a.kr_arr ?? null), totalName: T("한국에서 온 이주자", "From Korea"),
          dots: false, partial: pi >= 0 ? pi : undefined, catText: partTxt, labelLast: true }));
  }
  const head = [T("연도", "Year"), T("도착", "In"), T("출국", "Out"), T("순유입", "Net"), T("유학 비자", "Student"), ...(hasNz ? [T("NZ 시민", "NZ citizens")] : []), ...(d.annual.some((a) => a.kr_arr != null) ? [T("한국에서 옴", "From Korea")] : [])];
  const rows = [...d.annual].reverse().map((a) => [a.months < 12 ? `${a.y}*` : String(a.y), num(a.arr), num(a.dep), sgn(a.net), num(visaVal(a.visa, "student")),
    ...(hasNz ? [sgn(a.nz_net)] : []), ...(d.annual.some((x) => x.kr_arr != null) ? [num(a.kr_arr)] : [])]);
  box.append(h("details", { class: "mg-more" }, h("summary", {}, T("표로 보기", "View as table")), table(h, head, rows)));
  return box;
}

// ── 유학생 ───────────────────────────────────────────────────
function studentsView(h: H, d: MigData): HTMLElement {
  const box = h("div", { class: "mg-view" });
  const e = d.students.enrol, ytd = d.students.ytd, st = d.trend.student;
  const known = e.filter((x) => x.n != null);
  const lastE = known[known.length - 1], prevE = known[known.length - 2];
  const pre = e.find((x) => x.y === 2019)?.n ?? null;
  const yoyE = lastE && prevE && prevE.y === lastE.y - 1 ? ((lastE.n! - prevE.n!) / prevE.n!) * 100 : null;
  box.append(h("p", { class: "mg-verdict" },
    T(`${lastE.y}년 교육기관에 등록한 유학생은 `, `International student enrolments in ${lastE.y}: `), h("b", {}, `${num(lastE.n)}${T("명", "")}`),
    T(` (전년 대비 ${pct(yoyE)})으로, 코로나 전 2019년(${num(pre)}명)의 ${pre ? Math.round((lastE.n! / pre) * 100) : "–"}%까지 회복했어요. `,
      ` (${pct(yoyE)} y/y), back to ${pre ? Math.round((lastE.n! / pre) * 100) : "–"}% of pre-COVID 2019 (${num(pre)}). `),
    T(`${ytd.label}은 ${num(ytd.n)}명으로 작년 같은 기간보다 ${pct(ytd.yoy)}. `, `${ytd.label_en}: ${num(ytd.n)}, ${pct(ytd.yoy)} on the same period last year. `),
    st ? T(`매달 나오는 유학 비자 장기 입국(최근 12개월)은 ${num(st.now)}명, 1년 전보다 ${pct(st.yoy_pct)} — `, `Monthly data: long-term student-visa arrivals over 12 months ${num(st.now)}, ${pct(st.yoy_pct)} y/y — `) : "",
    st ? h("b", {}, T(STATE[st.state][1] + "이에요.", STATE[st.state][2].toLowerCase() + ".")) : ""));
  box.append(h("div", { class: "hz-tiles hz-4" },
    tile(h, T(`등록 유학생 · ${lastE.y}`, `Enrolled · ${lastE.y}`), num(lastE.n), T(`전년 대비 ${pct(yoyE)}`, `${pct(yoyE)} y/y`)),
    tile(h, T("코로나 전(2019) 대비", "vs pre-COVID (2019)"), pre ? `${Math.round((lastE.n! / pre) * 100)}%` : "–", T(`2019년 ${num(pre)}명`, `2019: ${num(pre)}`)),
    tile(h, T(ytd.label, ytd.label_en), num(ytd.n), T(`작년 같은 기간 대비 ${pct(ytd.yoy)}`, `${pct(ytd.yoy)} vs same period`)),
    tile(h, T("유학 비자 입국 · 최근 12개월", "Student visa arrivals · 12 mo"), num(st?.now), h("span", {}, pill(h, st), " ", T(`전년 대비 ${pct(st?.yoy_pct)}`, `${pct(st?.yoy_pct)} y/y`)))));

  box.append(h("h3", { class: "hz-h3" }, T("🎓 연도별 등록 유학생 (학교·대학·폴리텍·사립·어학원 합계)", "🎓 Enrolled international students by year (all sectors)")),
    barChart(h, e.map((x) => String(x.y)), [{ name: T("등록 유학생", "Enrolled"), cls: "c1", vals: e.map((x) => x.n) }],
      { label: T("연도별 등록 유학생 수", "International student enrolments by year"), ref: pre ? { v: pre, label: T("코로나 전 2019", "Pre-COVID 2019") } : undefined, labelLast: true,
        catText: (i) => T(`${e[i].y}년`, String(e[i].y)), tipExtra: (i) => [e[i].src] }),
    h("p", { class: "mg-note" }, T("? = 국경 봉쇄기(2020·2021)는 같은 기준의 연간 숫자를 확인하지 못해 비워 뒀어요.", "? = 2020–21 (border closure): no annual figure on the same basis, left blank.")));

  if (st) {
    box.append(h("h3", { class: "hz-h3" }, T("📡 실시간 추세 — 유학 비자 장기 입국 (최근 12개월 합계)", "📡 Live trend — long-term student visa arrivals (rolling 12 months)")),
      lineChart(h, d.roll.map((r) => r.m), [{ key: "stu", name: T("유학 비자 입국", "Student arrivals"), cls: "s-nz", pts: d.roll.map((r) => r.visa?.student ?? null) }],
        { label: T("유학 비자 장기 입국 추이", "Student visa arrivals trend"), unit: "", minY: 0, fmt: (v) => num(v), xLabel: (m) => T(`~${mLabel(m)} 12개월`, `12 months to ${mLabel(m)}`) }),
      h("p", { class: "mg-note" }, T("Stats NZ 매달 발표 · 12개월 이상 머무는 유학생만 세서 등록 유학생 수보다 작아요(단기 어학연수 제외).", "Stats NZ monthly · counts only students staying 12+ months, so it is smaller than enrolments.")));
  }
  const srcs = [...new Map(known.map((x) => [x.url, x.src])).entries()];
  box.append(h("details", { class: "mg-more" }, h("summary", {}, T("표·출처 보기", "Table & sources")),
    table(h, [T("연도", "Year"), T("등록 유학생", "Enrolled"), T("전년 대비", "y/y")], [...e].reverse().map((x) => {
      const p = e.find((z) => z.y === x.y - 1);
      return [String(x.y), x.n == null ? T("미확인", "n/a") : num(x.n), x.n != null && p?.n ? pct(((x.n - p.n) / p.n) * 100) : "–"];
    })),
    h("ul", { class: "hz-notes" }, ...srcs.map(([u, s]) => h("li", {}, h("a", { href: safe(u), ...ext }, `${s} ↗`))))));
  return box;
}

// ── 부자(백만장자) 이동 ──────────────────────────────────────
const ymd = (s: string) => (EN() ? s : s.replace(/^(\d{4})-(\d{2})(?:-(\d{2}))?$/, (_, y, m, d) => `${y}.${+m}${d ? `.${+d}` : ""}`));
function wealthView(h: H, w: Wealth): HTMLElement {
  const box = h("div", { class: "mg-view" });
  const known = w.net.filter((x) => x.n != null);
  const first = known[0], last = known[known.length - 1];
  const a = w.aip, sc = w.score;
  const kindOf = (x: Wealth["net"][number]) => T(x.kind, x.kind_en);
  box.append(h("p", { class: "mg-verdict" },
    T("결론: 아직 ", "Bottom line: still "), h("b", {}, T("들어오는 부자가 나가는 부자보다 많아요", "more millionaires arrive than leave")),
    T(`. 하지만 순유입 폭은 ${first.y}년 ${sgn(first.n)}명 → ${last.y}년 ${sgn(last.n)}명(${kindOf(last)})으로 크게 줄어 민간 추정 기준 기록상 최저예요. `,
      `, but the net gain fell from ${sgn(first.n)} (${first.y}) to ${sgn(last.n)} (${last.y}, ${kindOf(last)}) — the lowest on record by private estimates. `),
    T(`반대로 공식 투자이민(Active Investor Plus) 신청은 ${ymd(a.since)} 규정 완화 뒤 ${ymd(a.asof)}까지 `, `Meanwhile official investor-visa (Active Investor Plus) applications since the ${ymd(a.since)} reset reached `),
    h("b", {}, T(`${num(a.apps)}건·${num(a.people)}명`, `${num(a.apps)} (${num(a.people)} people)`)),
    T(`으로 늘었고, 투자 약속액은 약 NZ$${a.invest_bn}bn(${ymd(a.invest_asof)})이에요. `, ` by ${ymd(a.asof)}, with about NZ$${a.invest_bn}bn committed (${ymd(a.invest_asof)}). `),
    T(`${sc.y}년 보고서는 숫자 전망 대신 부자 유치 경쟁력 점수에서 뉴질랜드를 ${sc.rank}위(${sc.score}점)로 꼽았어요.`,
      `The ${sc.y} report dropped number forecasts and ranked NZ #${sc.rank} (${sc.score}) for wealth-mobility competitiveness.`)));
  box.append(h("div", { class: "hz-tiles hz-4" },
    tile(h, T(`부자 순유입 · ${last.y}`, `Net millionaires · ${last.y}`), sgn(last.n), T(`${kindOf(last)} · ${first.y}년 ${sgn(first.n)}`, `${kindOf(last)} · ${first.y}: ${sgn(first.n)}`)),
    tile(h, T("투자이민 신청", "Investor visa applications"), num(a.apps), T(`${num(a.people)}명 · ${ymd(a.since)}~${ymd(a.asof)}`, `${num(a.people)} people · ${ymd(a.since)}–${ymd(a.asof)}`)),
    tile(h, T("투자 약속액", "Investment committed"), `NZ$${a.invest_bn}bn`, T(`${ymd(a.invest_asof)} 장관 발표`, `Minister, ${ymd(a.invest_asof)}`)),
    tile(h, T(`부자 유치 경쟁력 · ${sc.y}`, `Wealth competitiveness · ${sc.y}`), T(`${sc.rank}위`, `#${sc.rank}`), T(`${sc.score}점 · 1위 ${sc.first}`, `${sc.score} · #1 ${sc.first_en}`))));
  box.append(h("h3", { class: "hz-h3" }, T("💰 연도별 백만장자 순유입 (들어온 수 − 나간 수)", "💰 Net millionaire migration by year (in − out)")),
    h("p", { class: "mg-sub" }, T("0보다 위면 들어온 부자가 더 많다는 뜻이에요. 유동 투자자산 100만 달러(USD) 이상, 1년에 6개월 이상 머문 사람 기준.", "Above zero = more arrive than leave. USD 1m+ liquid investable wealth, staying 6+ months a year.")),
    barChart(h, w.net.map((x) => String(x.y)), [{ name: T("순유입", "Net"), cls: "c1", vals: w.net.map((x) => x.n) }],
      { label: T("연도별 백만장자 순유입", "Net millionaire migration by year"), labelLast: true, catText: (i) => `${w.net[i].y}${w.net[i].kind ? ` (${kindOf(w.net[i])})` : ""}`,
        tipExtra: (i) => [w.net[i].src] }),
    h("p", { class: "mg-note" }, T("? = 뉴질랜드 수치를 확인하지 못한 해. 2026년 보고서는 나라별 숫자 전망을 내지 않았어요.", "? = no NZ figure found. The 2026 report published no country forecasts.")));
  box.append(h("div", { class: "mg-caveat" }, h("b", {}, T("⚠️ 읽을 때 주의", "⚠️ Read with care")),
    h("ul", {},
      h("li", {}, T("백만장자 숫자는 공식 통계가 아니라 민간 업체(New World Wealth, Henley & Partners의 협력사)의 추정·전망치예요. 방법론에 대한 비판도 있어요. ", "Millionaire figures are private estimates/forecasts (New World Wealth for Henley & Partners), not official statistics, and the method is disputed. "),
        h("a", { href: safe(w.caveat_url), ...ext }, T("비판 보고서 ↗", "Critique ↗"))),
      h("li", {}, T("순유입만 공개돼서 '나간 부자 수'를 따로 볼 수는 없어요.", "Only net figures are published, so departures can't be shown separately.")),
      h("li", {}, T("투자이민 숫자는 INZ 공식 수치지만, 승인 수가 아니라 신청 수예요.", "Investor-visa numbers are official INZ figures, but they are applications, not approvals.")))));
  const srcs: [string, string][] = [...known.map((x) => [x.url, `${x.y} · ${x.src}`] as [string, string]), [sc.url, sc.src], [a.url, a.src], [a.invest_url, a.invest_src]];
  box.append(h("details", { class: "mg-more" }, h("summary", {}, T("출처 보기", "Sources")),
    h("ul", { class: "hz-notes" }, ...srcs.map(([u, t]) => h("li", {}, h("a", { href: safe(u), ...ext }, `${t} ↗`))))));
  return box;
}

const KEY = "mg-view";
export function migrationCard(h: H, d: MigData, events?: PolicyEvent[]): HTMLElement {
  let view = "mig";
  try { const v = sessionStorage.getItem(KEY); view = v === "stu" || (v === "rich" && d.wealth) ? v : "mig"; } catch { /* 무시 */ }
  const body = h("div", {});
  const tabs = h("div", { class: "mg-tabs", role: "group", "aria-label": T("보기 선택", "View") });
  const draw = () => {
    body.replaceChildren(view === "stu" ? studentsView(h, d) : view === "rich" && d.wealth ? wealthView(h, d.wealth) : migrantsView(h, d, events));
    tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === view)));
  };
  for (const [v, ko, en] of [["mig", "🧳 이민자", "🧳 Migrants"], ["stu", "🎓 유학생", "🎓 Students"], ...(d.wealth ? [["rich", "💰 부자 이동", "💰 Millionaires"]] : [])]) {
    const b = h("button", { type: "button", class: "chip", "data-v": v, "aria-pressed": "false" }, T(ko, en));
    b.onclick = () => { view = v; try { sessionStorage.setItem(KEY, v); } catch { /* 무시 */ } draw(); };
    tabs.append(b);
  }
  draw();
  const net = d.trend.net;
  return h("section", { class: "pw mg", id: "migration", "aria-labelledby": "mg-title" },
    h("div", { class: "pw-head" }, h("h2", { id: "mg-title" }, T("📈 이민자·유학생·부자 이동", "📈 Migrants, students & millionaires")),
      net ? h("span", { class: `mg-pill ${net.state}` }, `${STATE[net.state][0]} ${T("순유입 " + STATE[net.state][1], "Net " + STATE[net.state][2].toLowerCase())}`) : null,
      h("span", { class: "pw-meta" }, T(`Stats NZ ${mLabel(d.latest)}까지 · 매달 갱신`, `Stats NZ to ${mLabel(d.latest)} · monthly`))),
    tabs, body,
    h("p", { class: "pw-note" }, T("이민자는 12/16 규칙(16개월 중 12개월 이상 머묾)의 장기 이주자예요. '한국에서 온 이주자'는 국적이 아니라 마지막 거주국 기준. ", "Migrants = long-term (12/16 rule). 'From Korea' is by last country of residence, not citizenship. "),
      ...d.sources.flatMap((s, i) => [i ? " · " : "", h("a", { href: safe(s.url), ...ext }, `${s.label} ↗`)])));
}
