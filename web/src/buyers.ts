// 집값 지도 바로 아래 '사는 사람들' 카드: 무슨 돈으로 · 살 여력 · 심리 (한국 seoul.ts, 뉴질랜드 nzprice.ts 가 부름)
// 자동: 최근 91일 거래의 금액 분포·거래로 본 심리 = seoul-housing.json 의 buyers (scripts/kr_buyers.py, 매일),
//       뉴질랜드 중간 매매가 = nz-prices.json, 새 모기지 통계 = nz-lending.json (scripts/nz_lending.py, 매주 확인)
// 발표 숫자: buyers.json (손으로 고침. until 날짜가 지나면 '지난 자료'로 흐려짐)
// 내 돈·소득은 이 기기(localStorage)에만 저장하고 어디로도 보내지 않음
import { svgEl, type H } from "./regionmap";
import { chipRow, fold, isEN, mFull, mOnly, mShort, shapeMap, src, store, T, type Paint, type Shape } from "./pricemap";

interface Say { ko: string; en: string }
type Pt = [string, number];
/** 발표 숫자 한 덩이: 출처와, 이 날이 지나면 '지난 자료'로 보는 날짜 */
interface Pub { until: string; src: { t: string; en: string; u: string }[] }
export interface KrRules { when: Say; rate: number; rateWhen: Say; stress: number; dsr: number; years: number; /** 생애 첫 집, 그 밖의 무주택 (%) */ ltv: [number, number]; /** [집값(억) 이하, 대출 한도(억)] */ caps: [number | null, number][] }
export interface NzRules { dep: number; dti: number; years: number }
/** 새 모기지: total 백만 달러, high = 첫 집 대출 가운데 자기 돈 20% 미만 % */
export interface NzLend { m: string; total: number; totalYoy: number; invYoy: number; high: number }
export interface Buyers {
  kr: {
    pir: Pub & { year: [string, string]; rows: [string, string, number, number][]; seoul: Pt[] };
    funds: Pub & { when: Say; total: Say; rows: Pt[] }; loan: Pub & { a: Say; b: Say; rows: [string, number, number][]; say: Say };
    rules: Pub & KrRules; load: Pub & { pts: Pt[]; say: Say }; mood: (Pub & { k: string; name: Say; note: Say; ref: number; pts: Pt[] })[];
  };
  nz: {
    first: Pub & { pts: Pt[]; record: boolean }; lend: Pub & NzLend; rules: Pub & NzRules;
    ratio: Pub & { rows: [string, string, number, number][]; peak: Pt }; mood: Pub & { pts: Pt[]; buy: Pt[]; akl: number };
  };
}
/** 싼 순서로 0%, 2.5%, … 100% 자리의 금액 41개 (만원) */
interface Cuts { n: number; q: number[] }
export interface KrDeals {
  from: string; to: string; family: number; price: { all: Record<string, Cuts>; fam: Record<string, Cuts> };
  mood: { months: string[]; gap: number; band: number; areas: Record<string, { n: number; up: number; dn: number; v: (number | null)[] }> };
}

const get = <X>(p: string) => fetch(p, { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<X>) : null)).catch(() => null);
let cache: Promise<Buyers | null> | null = null, lend: Promise<(Pub & NzLend) | null> | null = null;
export const loadBuyers = () => (cache ??= get<Buyers>("./data/buyers.json"));
export const loadLending = () => (lend ??= get<Pub & NzLend>("./data/nz-lending.json"));

// ── 계산 ──
const borrow = (pay: number, rate: number, years: number) => { const r = rate / 1200, n = years * 12; return (pay * (1 - (1 + r) ** -n)) / r; };
const repay = (loan: number, rate: number, years: number) => { const r = rate / 1200, n = years * 12; return (loan * r) / (1 - (1 + r) ** -n); };
export type Bound = "ltv" | "cap" | "dsr";
/** 집값 p(만원)에 나오는 대출(만원)과 먼저 막는 기준: 집값의 비율 · 규정 한도 · 갚을 능력(소득) */
export function krLoan(p: number, inc: number, first: boolean, R: KrRules): [number, Bound] {
  const cap = R.caps.find(([t]) => t == null || p <= t * 1e4)?.[1] ?? 0;
  const xs: [number, Bound][] = [[(p * R.ltv[first ? 0 : 1]) / 100, "ltv"], [cap * 1e4, "cap"], [borrow((inc * R.dsr) / 1200, R.rate + R.stress, R.years), "dsr"]];
  return xs.reduce((a, b) => (b[0] < a[0] ? b : a));
}
/** 1주택 취득세(지방교육세 포함) + 중개보수 상한, 만원 */
export function krCost(p: number): number {
  const e = p / 1e4, tax = e <= 6 ? 1.1 : e <= 9 ? ((e * 2) / 3 - 3) * 1.1 : 3.3, fee = e < 9 ? 0.4 : e < 12 ? 0.5 : e < 15 ? 0.6 : 0.7;
  return (p * (tax + fee)) / 100;
}
const KR_MAX = 2e6;   // 200억까지만 찾음
/** 내 돈 + 대출로 세금·중개비까지 낼 수 있는 가장 비싼 집값(만원, 100만 원 단위) */
export function krTop(cash: number, inc: number, first: boolean, R: KrRules): number {
  let lo = 0, hi = KR_MAX;
  if (KR_MAX - krLoan(KR_MAX, inc, first, R)[0] + krCost(KR_MAX) <= cash) return KR_MAX;
  while (hi - lo > 5) { const m = (lo + hi) / 2; if (m - krLoan(m, inc, first, R)[0] + krCost(m) <= cash) lo = m; else hi = m; }
  return Math.floor(lo / 100) * 100;
}
/** 금액 분포에서 t 이하인 거래의 비율(%) — 칸 사이는 똑바로 이어서 */
export function below(q: number[], t: number): number {
  const n = q.length - 1;
  if (t < q[0]) return 0;
  if (t >= q[n]) return 100;
  let i = 0;
  while (q[i + 1] <= t) i++;
  return ((i + (t - q[i]) / (q[i + 1] - q[i])) * 100) / n;
}
/** 뉴질랜드 예산: 자기 돈이 집값의 dep% 가 되는 값과 '내 돈 + 소득의 dti 배' 가운데 작은 쪽 */
export function nzBudget(cash: number, inc: number, R: NzRules): [number, "dep" | "dti"] {
  const a = (cash * 100) / R.dep, b = cash + R.dti * inc;
  return a <= b ? [a, "dep"] : [b, "dti"];
}
/** 고점·바닥에서 5% 넘게 움직였으면 그 방향과 꺾인 달 */
function turn(p: Pt[]): { d: -1 | 0 | 1; m: string } {
  const last = p[p.length - 1], hi = p.reduce((a, b) => (b[1] >= a[1] ? b : a)), lo = p.reduce((a, b) => (b[1] <= a[1] ? b : a));
  const dn = (hi[1] - last[1]) / hi[1] >= 0.05, up = (last[1] - lo[1]) / lo[1] >= 0.05;
  return dn && (!up || hi[0] > lo[0]) ? { d: -1, m: hi[0] } : up ? { d: 1, m: lo[0] } : { d: 0, m: last[0] };
}

// ── 조각 ──
const say = (x: Say) => T(x.ko, x.en);
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const stale = (p: Pub) => today() > p.until;
const old = (h: H, p: Pub) => (stale(p) ? h("span", { class: "by-tag late" }, T("지난 자료", "Older figures")) : null);
const pubBox = (h: H, p: Pub, ...c: (Node | string | null)[]) => h("div", stale(p) ? { class: "by-old" } : {}, old(h, p), ...c);
const from = (h: H, ps: Pub[], more = "") => h("p", { class: "hp-meta by-src" }, T("자료: ", "Sources: "), ...src(h, ps.flatMap((p) => p.src).map((s) => ({ label: T(s.t, s.en), url: s.u }))), more);
const tag = (h: H, t: string) => h("span", { class: "by-tag" }, t);
const h3 = (h: H, t: string, ...c: (Node | string | null)[]) => h("h3", { class: "by-h" }, t, ...c);
const two = (h: H, a: (Node | string | null)[], b: (Node | string | null)[]) => h("div", { class: "hp-mw" }, h("div", {}, ...a), h("div", {}, ...b));
const pm = (v: number) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v);
const day = (iso: string) => T(`${+iso.slice(5, 7)}월 ${+iso.slice(8)}일`, `${mOnly(iso.replace(/-/g, ""))} ${+iso.slice(8)}`);
/** 만원 → '10.1억' · '8,500만 원' */
const krw = (v: number) => (v >= 1e4 ? T(`${+(v / 1e4).toFixed(v >= 1e5 ? 1 : 2)}억`, v >= 1e5 ? `₩${(v / 1e5).toFixed(2)}b` : `₩${Math.round(v / 100)}m`) : T(`${Math.round(v).toLocaleString()}만 원`, `₩${+(v / 100).toFixed(1)}m`));
/** 달러 → '$115만' / '$1.15m' */
const nzk = (v: number) => T(`$${Math.round(v / 1e4).toLocaleString()}만`, v >= 1e6 ? `$${(v / 1e6).toFixed(2)}m` : `$${Math.round(v / 1e3)}k`);
const nzd = (v: number) => `$${Math.round(v).toLocaleString("en-NZ")}`;

const STEPS = [9, 26, 48, 74, 100];
/** 여력 색: 한 가지 청록을 다섯 단계로 */
const teal = (l: number): Paint => ({ fill: `color-mix(in srgb, var(--by-own) ${STEPS[l]}%, var(--surface))`, ink: l < 3 ? "var(--text)" : l === 3 ? "#0b1120" : "var(--sh-on)" });
const stepOf = (v: number, st: number[]) => st.filter((x) => v >= x).length;
const tealBar = (h: H, labs: string[], note: string) => h("div", { class: "hp-sw" }, h("div", { class: "hp-sc", style: "--n:5", "aria-hidden": "true" }, ...STEPS.map((_, l) => h("i", { style: `background:${teal(l).fill}` }))),
  h("div", { class: "hp-sl" }, ...labs.map((t, i) => h("span", { style: `left:${(i + 1) * 20}%` }, t))), h("p", { class: "hp-meta" }, note));

/** 숫자 입력 칸. 값은 저장 단위로 주고받고, 화면 단위와의 배수는 k */
function numIn(h: H, label: string, unit: string, v: number, k: number, step: string, on: (v: number) => void): { el: HTMLElement; set: (v: number) => void } {
  const i = h("input", { type: "number", inputmode: "decimal", min: "0", step, value: String(+(v / k).toFixed(2)) });
  i.addEventListener("input", () => { const x = parseFloat(i.value); if (Number.isFinite(x) && x >= 0) on(Math.min(x * k, 1e9)); });
  return { el: h("label", {}, h("span", {}, label), h("span", { class: "by-u" }, i, h("small", {}, unit))), set: (x) => { i.value = String(+(x / k).toFixed(2)); } };
}
function pickIn(h: H, label: string, opts: [string, string][], cur: string, on: (k: string) => void): { el: HTMLElement; set: (k: string) => void } {
  const s = h("select", {}, ...opts.map(([k, t]) => h("option", { value: k, ...(k === cur ? { selected: "" } : {}) }, t)));
  s.addEventListener("change", () => on(s.value));
  return { el: h("label", {}, h("span", {}, label), s), set: (k) => { s.value = k; } };
}
/** 이 기기에 저장한 내 조건 (고친 적이 없으면 예시 조건) */
function mine<X extends Record<string, number | boolean>>(key: string, def: X): { v: X; own: () => boolean; save: () => void; reset: () => void } {
  const v = { ...def };
  let own = false;
  try {
    const s = JSON.parse(store.get(key) ?? "null") as Partial<X> | null;
    if (s) for (const k of Object.keys(def) as (keyof X)[]) if (typeof s[k] === typeof def[k] && (typeof s[k] !== "number" || (Number.isFinite(s[k]) && (s[k] as number) >= 0))) { v[k] = s[k] as X[keyof X]; own = true; }
  } catch { /* 저장된 값이 깨졌으면 예시 조건 */ }
  return { v, own: () => own, save: () => { own = true; store.set(key, JSON.stringify(v)); }, reset: () => { Object.assign(v, def); own = false; try { localStorage.removeItem(key); } catch { /* 저장소 못 씀 */ } } };
}
/** 입력 칸 아래 한 줄: 예시 조건인지 내 조건인지. 높이가 늘 같아서 고칠 때 화면이 밀리지 않음 */
const ownLine = (h: H, own: boolean, reset: () => void) => {
  const p = h("p", { class: "hp-meta by-mine" }, own ? T("내 조건 · 이 기기에만 저장돼요", "Your numbers · on this device only") : T("예시 조건 · 바꾸면 이 기기에만 저장돼요", "Example · your changes stay on this device"));
  if (own) { const b = h("button", { type: "button", class: "by-reset" }, T("되돌리기", "Reset")); b.addEventListener("click", reset); p.append(" ", b); }
  return p;
};

/** 두 시점을 잇는 점 그래프. mark = 앞 값을 세로 금으로(오랜 평균), 아니면 빈 동그라미 */
function dumbbell(rows: { n: string; a: number; b: number; txt: string; tip: string; more?: [number, string] }[], o: { lo: number; hi: number; ticks: number[]; unit: string; left: number; c: "own" | "debt"; mark?: boolean; label: string }): SVGElement {
  const W = 344, RH = 25, Hh = rows.length * RH + 22, R = 26, X = (v: number) => o.left + ((v - o.lo) * (W - o.left - R)) / (o.hi - o.lo), col = `var(--by-${o.c})`;
  const s = svgEl("svg", { class: "by-svg", viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": `${o.label}: ${rows.map((r) => r.tip).join(", ")}` });
  for (const t of o.ticks) s.append(svgEl("line", { x1: X(t), x2: X(t), y1: 2, y2: rows.length * RH + 4, class: "by-g" }), svgEl("text", { x: X(t), y: Hh - 5, class: "by-x", "text-anchor": "middle" }, `${t}${o.unit}`));
  rows.forEach((r, i) => {
    const y = i * RH + 14, g = svgEl("g", {}), right = o.mark || r.b >= r.a;
    g.append(svgEl("title", {}, r.tip), svgEl("rect", { x: 0, y: y - RH / 2, width: W, height: RH, fill: "transparent" }), svgEl("text", { x: 0, y: y + 4, class: "by-n" }, r.n),
      svgEl("line", { x1: X(r.a), x2: X(r.b), y1: y, y2: y, style: `stroke:color-mix(in srgb, ${col} 45%, var(--surface))`, "stroke-width": 3 }),
      o.mark ? svgEl("line", { x1: X(r.a), x2: X(r.a), y1: y - 8, y2: y + 8, class: "by-avg" }) : svgEl("circle", { cx: X(r.a), cy: y, r: 4, style: `fill:var(--surface);stroke:${col}`, "stroke-width": 1.6 }),
      svgEl("circle", { cx: X(r.b), cy: y, r: 5.2, style: `fill:${col}` }), svgEl("text", { x: right ? X(o.mark ? Math.max(r.a, r.b) : r.b) + 10 : X(r.b) - 9, y: y + 4, class: "by-n", "text-anchor": right ? "start" : "end" }, r.txt));
    if (r.more) g.append(svgEl("circle", { cx: X(r.more[0]), cy: y, r: 4, style: `fill:var(--surface);stroke:${col}`, "stroke-width": 1.6 }), svgEl("text", { x: X(r.more[0]) - 8, y: y + 4, class: "by-x", "text-anchor": "end" }, r.more[1]));
    s.append(g);
  });
  return s;
}
/** 작은 흐름 선 + 기준선(점선) */
function spark(p: Pt[], ref: number): Node | string {
  if (p.length < 4) return "";
  const W = 96, Hh = 34, v = p.map((x) => x[1]), lo = Math.min(...v, ref), hi = Math.max(...v, ref), X = (i: number) => 3 + (i * (W - 8)) / (v.length - 1), Y = (x: number) => 4 + ((hi - x) * (Hh - 8)) / (hi - lo || 1);
  const s = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "by-spark", "aria-hidden": "true" });
  s.append(svgEl("line", { x1: 0, x2: W, y1: Y(ref), y2: Y(ref), class: "by-ref" }), svgEl("path", { d: "M" + v.map((x, i) => `${X(i).toFixed(1)},${Y(x).toFixed(1)}`).join("L"), class: "by-l c1" }), svgEl("circle", { cx: X(v.length - 1), cy: Y(v[v.length - 1]), r: 3, class: "by-d c1" }));
  return s as unknown as Node;
}
interface Line { n: string; v: (number | null)[]; c: 1 | 2 | 3 }
/** 여러 줄 흐름 선. 이름은 줄 끝에 직접 적고, 손가락·마우스가 닿은 달의 값을 보여 줌 */
function lines(h: H, xs: string[], ser: Line[], o: { ticks: number[]; fmt: (v: number) => string; xl: (m: string, i: number) => string; label: string; hh?: number }): HTMLElement {
  const W = 344, Hh = o.hh ?? 150, L = 30, R = isEN() ? 66 : 44, all = [...ser.flatMap((s) => s.v), ...o.ticks].filter((x): x is number => x != null), lo = Math.min(...all), hi = Math.max(...all);
  const X = (i: number) => L + (i * (W - L - R)) / (xs.length - 1), Y = (v: number) => 10 + ((hi - v) * (Hh - 34)) / (hi - lo || 1);
  const s = svgEl("svg", { class: "by-svg", viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": `${o.label}: ${ser.map((q) => `${q.n} ${q.v.filter((x) => x != null).map((x) => o.fmt(x!)).join(" → ")}`).join(" / ")}` });
  for (const t of o.ticks) s.append(svgEl("line", { x1: L, x2: W - R, y1: Y(t), y2: Y(t), class: t === 0 ? "by-g zero" : "by-g" }), svgEl("text", { x: L - 5, y: Y(t) + 3.5, class: "by-x", "text-anchor": "end" }, o.fmt(t)));
  xs.forEach((m, i) => { const t = o.xl(m, i); if (t) s.append(svgEl("text", { x: X(i), y: Hh - 6, class: "by-x", "text-anchor": "middle" }, t)); });
  const ends: { y: number; n: string }[] = [];
  for (const q of ser) {
    const p = q.v.map((v, i) => [i, v] as const).filter((x): x is readonly [number, number] => x[1] != null);
    if (!p.length) continue;
    const [li, lv] = p[p.length - 1];
    s.append(svgEl("path", { d: "M" + p.map(([i, v]) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("L"), class: `by-l c${q.c}` }), svgEl("circle", { cx: X(li), cy: Y(lv), r: 3.6, class: `by-d c${q.c}` }));
    ends.push({ y: Y(lv) + 4, n: q.n });
  }
  ends.sort((a, b) => a.y - b.y).forEach((e, i) => { if (i) e.y = Math.max(e.y, ends[i - 1].y + 13); s.append(svgEl("text", { x: W - R + 8, y: e.y, class: "by-n" }, e.n)); });
  const cross = svgEl("line", { y1: 8, y2: Hh - 20, class: "hz-cross", visibility: "hidden" }), hit = svgEl("rect", { x: 0, y: 0, width: W, height: Hh, fill: "transparent" }), tip = h("div", { class: "hz-tip hp-tip", hidden: "" });
  s.append(cross, hit);
  const show = (ev: Event) => {
    const r = s.getBoundingClientRect(), i = Math.max(0, Math.min(xs.length - 1, Math.round(((((ev as PointerEvent).clientX - r.left) / r.width) * W - L) / ((W - L - R) / (xs.length - 1)))));
    cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(h("b", {}, mFull(xs[i])), ...ser.map((q) => h("span", {}, h("i", { class: `by-k c${q.c}` }), `${q.n} ${q.v[i] == null ? "–" : o.fmt(q.v[i]!)}`)));
    tip.hidden = false;
    tip.style.left = `${Math.min(Math.max((X(i) / W) * r.width + 10, 0), Math.max(0, r.width - tip.offsetWidth))}px`;
  };
  hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  return h("div", { class: "hz-wrap by-w" }, s as unknown as Node, tip);
}
/** '2026Q1' → '26년 1분기' (앞 칸과 해가 같으면 '1분기'만) */
const qTxt = (q: string, prev?: string) => { const y = prev?.slice(0, 4) === q.slice(0, 4); return T(`${y ? "" : `${q.slice(2, 4)}년 `}${q.slice(5)}분기`, `Q${q.slice(5)}${y ? "" : ` ’${q.slice(2, 4)}`}`); };
/** 세로 막대: 마지막 칸만 진하게 */
function columns(p: Pt[], label: string): SVGElement {
  const W = 344, Hh = 104, n = p.length, bw = 62, gap = (W - n * bw) / n, top = Math.max(...p.map((x) => x[1])), s = svgEl("svg", { class: "by-svg", viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": `${label}: ${p.map(([q, v], i) => `${qTxt(q, p[i - 1]?.[0])} ${v}`).join(", ")}` });
  p.forEach(([q, v], i) => {
    const x = gap / 2 + i * (bw + gap), hh = (v / top) * 66;
    s.append(svgEl("rect", { x, y: 84 - hh, width: bw, height: hh, rx: 4, style: `fill:${i === n - 1 ? "var(--by-debt)" : "color-mix(in srgb, var(--by-debt) 42%, var(--surface))"}` }),
      svgEl("text", { x: x + bw / 2, y: 78 - hh, class: "by-n", "text-anchor": "middle" }, v.toFixed(0)), svgEl("text", { x: x + bw / 2, y: 99, class: "by-x", "text-anchor": "middle" }, qTxt(q, p[i - 1]?.[0])));
  });
  return s;
}

/** 카드 틀: 제목 + 세 칸 + 고른 칸 */
function card(h: H, key: string, meta: string, views: { k: string; t: string; body: () => Node }[]): HTMLElement {
  let cur = (views.find((v) => v.k === store.get(key)) ?? views[0]).k;
  const chips = h("div", {}), body = h("div", {}), id = key.replace(":", "-");
  const draw = () => {
    chips.replaceChildren(chipRow(h, T("보고 싶은 것", "What to see"), views, cur, (k) => { cur = k; store.set(key, k); draw(); }));
    body.replaceChildren(views.find((v) => v.k === cur)!.body());
  };
  draw();
  return h("section", { class: "costs hp-card by", "aria-labelledby": id }, h("div", { class: "board-head" }, h("h2", { id }, T("👥 사는 사람들", "👥 Who’s buying")), h("span", { class: "board-meta" }, meta)), chips, body);
}
const VIEWS = (): [string, string, string] => [T("💰 무슨 돈으로", "💰 Whose money"), T("🧮 살 여력", "🧮 Can I buy"), T("🌡️ 심리", "🌡️ Mood")];

/** PIR(소득 대비 집값) 카드. 한국은 조사 두 해, 뉴질랜드는 오랜 평균과 지금 (buyers.json) */
export function pirCard(h: H, b: Buyers, c: "kr" | "nz"): HTMLElement {
  const id = `pir-${c}`, kr = c === "kr", P: Pub = kr ? b.kr.pir : b.nz.ratio;
  const rows = kr
    ? b.kr.pir.rows.map(([k, e, a, v]) => ({ n: T(k, e), a, b: v, txt: v.toFixed(1), tip: T(`${k} ${a}배 → ${v}배`, `${e} ${a}× → ${v}×`) }))
    : b.nz.ratio.rows.map(([k, e, v, avg], i) => ({ n: T(k, e), a: avg, b: v, txt: v.toFixed(1), tip: T(`${k} ${v}배, 오랜 평균 ${avg}배`, `${e} ${v}×, long-run average ${avg}×`),
      more: i ? undefined : [b.nz.ratio.peak[1], T(`${b.nz.ratio.peak[0]}년 ${b.nz.ratio.peak[1]}`, `${b.nz.ratio.peak[0]}: ${b.nz.ratio.peak[1]}`)] as [number, string] }));
  const top = kr ? rows[0] : rows[1], Y = b.kr.pir.year;
  const notes = kr
    ? [T(`서울 5년: ${b.kr.pir.seoul.map(([, v]) => v.toFixed(1)).join(" → ")}배 (${b.kr.pir.seoul[0][0]}~${Y[1]}년)`, `Seoul over five years: ${b.kr.pir.seoul.map(([, v]) => v.toFixed(1)).join(" → ")}× (${b.kr.pir.seoul[0][0]}–${Y[1]})`),
      T("국토교통부 주거실태조사의 자기 집에 사는 가구 중간값이에요. 2025년 서울이 내려간 것은 조사 시점(6월) 뒤의 상승이 빠지고 값싼 집 응답이 늘어난 영향이 있어, 집값이 내렸다는 뜻은 아니에요.", "Median for owner households in the government Housing Survey. Seoul’s 2025 fall partly reflects the June survey date and more cheaper homes in the sample; it does not mean prices fell."),
      T("기사에서 옮긴 숫자이고 원문 통계표는 열어 보지 않았어요.", "Taken from news reports; the original tables were not opened.")]
    : [T("Cotality가 낸 중간 집값 ÷ 중간 가구 연소득이에요. 기사에서 옮긴 숫자예요.", "Cotality’s median house price ÷ median household income, taken from a news report.")];
  return h("section", { class: "costs hp-card by", "aria-labelledby": id },
    h("div", { class: "board-head" }, h("h2", { id }, T("📏 PIR · 소득 대비 집값", "📏 PIR · price to income")), h("span", { class: "board-meta" }, kr ? T(`${Y[1]}년 조사`, `${Y[1]} survey`) : T("오클랜드·전국", "Auckland and New Zealand"))),
    pubBox(h, P,
      h("div", { class: "hp-big" }, h("span", {}, kr ? T("서울", "Seoul") : T("오클랜드", "Auckland")), h("b", { class: "by-own" }, T(`${top.b.toFixed(1)}배`, `${top.b.toFixed(1)}×`)), h("span", {}, T(`소득을 모두 모아도 ${top.b.toFixed(1)}년`, `${top.b.toFixed(1)} years of all income`))),
      two(h, [h3(h, kr ? T(`지역별 · ○ ${Y[0]}년 → ● ${Y[1]}년`, `By region · ○ ${Y[0]} → ● ${Y[1]}`) : T("지역별 · ● 지금  ┃ 오랜 평균", "By region · ● now  ┃ long-run average")),
          dumbbell(rows, kr ? { lo: 2, hi: 16, ticks: [4, 8, 12, 16], unit: T("배", "×"), left: isEN() ? 92 : 62, c: "own", label: T("지역별 PIR", "PIR by region") }
            : { lo: 4, hi: 10, ticks: [4, 6, 8, 10], unit: T("배", "×"), left: 92, c: "own", mark: true, label: T("지역별 PIR", "PIR by region") })],
        [...notes.map((x) => h("p", { class: "hp-meta" }, x)), h("p", { class: "hp-meta" }, T("한국과 뉴질랜드는 계산 방식이 달라 숫자를 바로 비교하면 안 돼요.", "Korea and New Zealand are measured differently, so do not compare the two directly."))])),
    from(h, [P]));
}

// ── 한국 ──
export function krBuyers(h: H, b: Buyers, d: KrDeals | undefined, shp: { w: number; h: number; areas: Shape[] } | null, look: { name: (a: Shape) => string | null; size: (a: Shape) => number }): HTMLElement {
  const B = b.kr, S = new Map((shp?.areas ?? []).map((a) => [a.k, a])), nm = (c: string) => { const a = S.get(c); return a ? T(a.ko, a.en) : c; }, sh = (c: string) => { const a = S.get(c); return a ? T(a.s ?? a.ko, a.es) : c; };
  const [v1, v2, v3] = VIEWS(), wait = () => h("p", { class: "hp-p" }, T("거래로 계산하는 부분은 다음 아침 갱신부터 나와요.", "The deal-based part appears after the next morning update."));

  const money = (): Node => {
    const F = B.funds, L = B.loan, v = (k: string) => F.rows.find((r) => r[0] === k)?.[1] ?? 0;
    const own: [string, string, string][] = [["sale", "o1", T("집 판 돈", "Sale of a home")], ["deposit", "o2", T("예금", "Savings")], ["stock", "o3", T("주식·채권 판 돈", "Shares, bonds sold")], ["gift", "o4", T("증여·상속", "Gift, inheritance")]];
    const debt: [string, string, string][] = [["loan", "d1", T("은행 대출", "Bank loan")], ["tenant", "d2", T("세입자 보증금", "Tenant’s deposit")]], etc: [string, string, string] = ["other", "e", T("그 밖(현금, 가족에게 빌린 돈)", "Other (cash, family loans)")];
    const sum = (xs: [string, string, string][]) => xs.reduce((s, x) => s + v(x[0]), 0), all = [...own, ...debt, etc], so = sum(own), sd = sum(debt);
    const lo = L.rows.reduce((a, r) => (r[2] < a[2] ? r : a)), hi = L.rows.reduce((a, r) => (r[2] > a[2] ? r : a));
    return h("div", {}, h("div", { class: stale(L) ? "hp-big by-old" : "hp-big" }, h("span", {}, T("은행 대출 몫", "Bank loan share")), h("b", { class: "by-debt" }, `${sh(lo[0])} ${Math.round(lo[2])}%`), h("b", { class: "by-debt" }, `${sh(hi[0])} ${Math.round(hi[2])}%`)),
      two(h, [pubBox(h, F, h3(h, T(`서울 전체 (${say(F.when)}, ${say(F.total)})`, `All of Seoul (${say(F.when)}, ${say(F.total)})`)),
        h("div", { class: "by-grp" }, h("span", { style: `flex:${so} 0 0` }, T(`자기 돈 ${Math.round(so)}%`, `Own money ${Math.round(so)}%`)), h("span", { style: `flex:${100 - so} 0 0` }, T(`빌린 돈 ${Math.round(sd)}%`, `Borrowed ${Math.round(sd)}%`))),
        h("div", { class: "by-bar", role: "img", "aria-label": all.map(([k, , t]) => `${t} ${v(k)}%`).join(", ") }, ...all.map(([k, c, t]) => h("i", { class: `by-c ${c}`, style: `flex:${v(k)} 0 0`, title: `${t} ${v(k)}%` }, String(Math.round(v(k)))))),
        h("div", { class: "by-key" }, ...all.map(([k, c, t]) => h("span", {}, h("i", { class: `by-c ${c}` }), t, h("b", {}, `${v(k).toFixed(1)}%`)))))],
      [pubBox(h, L, h3(h, T(`구별 은행 대출 비중 · ○ ${say(L.a)} → ● ${say(L.b)}`, `Bank loan share by district · ○ ${say(L.a)} → ● ${say(L.b)}`)),
        dumbbell(L.rows.map(([c, a, x]) => ({ n: sh(c), a, b: x, txt: `${Math.round(x)}%`, tip: `${nm(c)} ${a}% → ${x}%` })), { lo: 0, hi: 40, ticks: [0, 10, 20, 30, 40], unit: "%", left: isEN() ? 74 : 58, c: "debt", label: T("구별 은행 대출 비중", "Bank loan share by district") }) as unknown as Node,
        h("p", { class: "by-say" }, say(L.say)))]),
      h("p", { class: "hp-meta" }, T("집을 살 때 내는 자금조달계획서(국토교통부)를 정리한 기사에서 옮긴 숫자예요. 구별 값은 발표된 7곳만 있고, 원문 통계표는 열어 보지 않았어요.", "From news reports on the funding plans buyers must file (MOLIT). District figures exist for these 7 only; the original tables were not opened.")), from(h, [F, L]));
  };

  const me = mine<{ cash: number; inc: number; first: boolean; fam: boolean }>("buyers:kr", { cash: 50000, inc: 10000, first: true, fam: false });
  let area = S.has(store.get("kr-price:area") ?? "") ? store.get("kr-price:area")! : "11680";
  const open = new Set<string>();
  const room = (): Node => {
    if (!d || !shp) return wait();
    const R = B.rules, ko = !isEN(), out = h("div", {}), mapBox = h("div", {}), pickLine = h("p", { class: "by-pick" }), own = h("div", {});
    let top = 0, map: ReturnType<typeof shapeMap> | null = null;
    const Q = () => d.price[me.v.fam ? "fam" : "all"], pct = (c: string) => { const q = Q()[c]; return q ? Math.round(below(q.q, top)) : null; };
    const line = () => {
      const q = Q()[area], p = pct(area);
      pickLine.replaceChildren(h("b", {}, nm(area)), " ", !q ? T("최근 거래가 적어 셀 수 없어요", "too few recent deals to count") : T(`살 수 있던 집 ${p}% · 최근 3개월 ${q.n.toLocaleString()}건 · 가운데 값 ${krw(q.q[20])}`, `${p}% within reach · ${q.n.toLocaleString()} deals in 3 months · middle ${krw(q.q[20])}`));
    };
    const update = () => {
      top = krTop(me.v.cash, me.v.inc, me.v.first, R);
      const [loan, by] = krLoan(top, me.v.inc, me.v.first, R), cost = krCost(top), se = pct("seoul"), gg = pct("gg"), max = top >= KR_MAX;
      const why = { ltv: T(`대출은 집값의 ${R.ltv[me.v.first ? 0 : 1]}%까지만 나와서 거기서 막혀요`, `the loan is capped at ${R.ltv[me.v.first ? 0 : 1]}% of the price`), cap: T(`대출이 규정 한도 ${krw(loan)}에 닿았어요`, `the loan hits the ${krw(loan)} cap`), dsr: T("대출은 소득(갚을 능력) 기준에서 막혀요", "the loan is limited by income") }[by];
      own.replaceChildren(ownLine(h, me.own(), () => { me.reset(); cash.set(me.v.cash); inc.set(me.v.inc); first.set("1"); size.set("0"); update(); }));
      out.replaceChildren(h("div", { class: "hp-big" }, h("span", {}, T("살 수 있던 집", "In reach")), h("b", { class: "by-own" }, T(`서울 ${se ?? "–"}%`, `Seoul ${se ?? "–"}%`)), h("span", {}, T(`경기 12곳 ${gg ?? "–"}%`, `Gyeonggi ${gg ?? "–"}%`))),
        h("p", { class: "by-sum" }, top < 100 ? T("이 조건으로는 살 수 있는 집이 거의 없어요.", "Almost nothing is within reach with these numbers.") : max ? T("200억이 넘는 집까지 살 수 있는 조건이에요.", "These numbers reach homes above ₩20b.")
          : T(`가장 비싸게는 약 ${krw(top)} = 내 돈 ${krw(me.v.cash)} + 대출 ${krw(loan)} − 세금·중개비 ${krw(cost)}`, `At most about ${krw(top)} = my ${krw(me.v.cash)} + loan ${krw(loan)} − tax and fees ${krw(cost)}`)),
        h("p", { class: "hp-meta" }, top < 100 || max || loan < 1 ? " " : T(`${why} · 매달 약 ${Math.round(repay(loan, R.rate, R.years)).toLocaleString()}만 원씩 ${R.years}년`, `${why[0].toUpperCase()}${why.slice(1)} · about ${krw(repay(loan, R.rate, R.years))} a month for ${R.years} years`)));
      map = shapeMap({ w: shp.w, h: shp.h, areas: shp.areas, label: T("내 조건으로 살 수 있던 집의 비율 지도", "Map of the share of homes within reach"), pick: area, on: (k) => { area = k; line(); }, name: look.name, size: look.size,
        cell: (a) => { const p = pct(a.k); return p == null ? { p: null, txt: "–", tip: `${nm(a.k)} · ${T("거래 적음", "few deals")}` } : { p: teal(stepOf(p, [10, 30, 50, 75])), txt: `${p}%`, tip: `${nm(a.k)} ${p}%` }; } });
      mapBox.replaceChildren(map.el as unknown as Node);
      line();
    };
    const set = <K extends keyof typeof me.v>(k: K) => (x: (typeof me.v)[K]) => { me.v[k] = x; me.save(); update(); };
    const cash = numIn(h, T("내 돈", "My money"), T("억 원", "₩m"), me.v.cash, ko ? 1e4 : 100, ko ? "0.5" : "50", set("cash")), inc = numIn(h, T("가구 연소득 (세전)", "Household income"), T("만 원", "₩m a year"), me.v.inc, ko ? 1 : 100, ko ? "500" : "5", set("inc"));
    const first = pickIn(h, T("생애 첫 집", "First home ever"), [["1", T("예", "Yes")], ["0", T("아니오, 무주택", "No, own none")]], me.v.first ? "1" : "0", (k) => set("first")(k === "1"));
    const size = pickIn(h, T("집 크기", "Size"), [["0", T("전체", "All")], ["1", T(`전용 ${d.family}㎡ 이상`, `${d.family}㎡ and up`)]], me.v.fam ? "1" : "0", (k) => set("fam")(k === "1"));
    update();
    return h("div", {}, h("p", { class: "hp-meta" }, tag(h, T("매일 자동", "Updated daily")), " ", T(`최근 3개월 실거래 ${(d.price.all.seoul.n + d.price.all.gg.n).toLocaleString()}건 · 대출 규정 ${say(R.when)} · 주담대 ${R.rate}%`, `${(d.price.all.seoul.n + d.price.all.gg.n).toLocaleString()} deals in 3 months · lending rules ${say(R.when)} · home loan ${R.rate}%`), old(h, R)),
      h("div", { class: "by-in" }, cash.el, inc.el, first.el, size.el), own,
      two(h, [out, mapBox, tealBar(h, ["10%", "30%", "50%", "75%"], T("색이 강할수록 내 조건으로 살 수 있던 거래가 많은 곳", "Stronger colour = more of the recent deals were within reach")), pickLine],
        [pubBox(h, B.load, h3(h, T("보통 가구에게는 얼마나 무겁나 (서울)", "How heavy for a typical household (Seoul)")), columns(B.load.pts, T("주택구입부담지수", "K-HAI")) as unknown as Node, h("p", { class: "hp-meta" }, say(B.load.say)))]),
      fold(h, open, "how", T("ⓘ 계산 방법과 자료", "ⓘ Method and sources"), () => [h("ul", { class: "hz-notes" }, ...[
        T(`${day(d.from)}~${day(d.to)}에 계약된 아파트 매매를 싼 순서로 세우고, 내 조건으로 살 수 있는 가장 비싼 값보다 싼 거래의 비율을 세요.`, `Apartment deals signed ${day(d.from)}–${day(d.to)} are lined up by price; the share below the most you could pay is shown.`),
        T(`대출은 셋 가운데 가장 작은 값이에요. ① 집값의 ${R.ltv[0]}%(생애 첫 집) 또는 ${R.ltv[1]}%(그 밖의 무주택) ② 집값 15억 이하 6억, 25억 이하 4억, 그 위 2억 ③ 한 해 갚는 돈이 소득의 ${R.dsr}%인 금액.`,
          `The loan is the smallest of: ① ${R.ltv[0]}% of the price (first home ever) or ${R.ltv[1]}% (others who own none) ② ₩600m up to a ₩1.5b home, ₩400m up to ₩2.5b, ₩200m above ③ the amount whose yearly repayments are ${R.dsr}% of income.`),
        T(`③은 ${say(R.rateWhen)} 금리 ${R.rate}%에 규정상 더하는 ${R.stress}%p(5년마다 금리가 바뀌는 상품 기준)를 얹어 ${R.years}년으로 계산해요. 매달 갚는 돈은 ${R.rate}%로 냈어요.`,
          `③ uses ${R.rate}% (${say(R.rateWhen)}) plus the ${R.stress} point buffer the rules add (for loans re-priced every 5 years) over ${R.years} years. Monthly repayments use ${R.rate}%.`),
        T("1주택 취득세와 중개보수 상한을 더했고, 생애 첫 집 세금 감면은 넣지 않았어요. 이미 집이 있으면 규정이 달라요.", "Adds acquisition tax for a first property and the maximum agent fee; first-buyer tax relief is left out. Different rules apply if you already own a home."),
        T("다른 빚이 있으면 대출이 줄어요. 은행 심사 결과가 아니고 투자 조언도 아니에요.", "Other debts reduce the loan. This is not a bank decision or investment advice."),
      ].map((x) => h("li", {}, x))), from(h, [R, B.load])]));
  };

  const mood = (): Node => {
    const live = B.mood.filter((x) => !stale(x)), ts = live.filter((x) => x.pts.length > 3).map((x) => turn(x.pts)), M = d?.mood, A = M?.areas ?? {}, now = (c: string) => { const v = A[c]?.v; return v ? v[v.length - 1] : null; };
    const areas = Object.keys(A).filter((c) => S.has(c) && now(c) != null), down = areas.filter((c) => now(c)! <= -5).sort((x, y) => now(x)! - now(y)!), up = areas.filter((c) => now(c)! >= 5).sort((x, y) => now(y)! - now(x)!), s = A.seoul?.v ?? [];
    const m = ts.map((t) => t.m).sort().pop() ?? "", deal = s.length > 3 && s[s.length - 1] != null && s[s.length - 4] != null ? s[s.length - 1]! - s[s.length - 4]! : null;
    const head = ts.length && ts.every((t) => t.d < 0) ? T(`${mOnly(m)}부터 식는 중`, `Cooling since ${mOnly(m)}`) : ts.length && ts.every((t) => t.d > 0) ? T(`${mOnly(m)}부터 살아나는 중`, `Warming since ${mOnly(m)}`) : ts.length ? T("설문끼리 엇갈려요", "Surveys disagree")
      : deal == null ? T("새 설문을 기다리는 중", "Waiting for new surveys") : deal <= -4 ? T("거래로는 식는 중", "Cooling, by deals") : deal >= 4 ? T("거래로는 살아나는 중", "Warming, by deals") : T("거래로는 석 달 전과 비슷", "Little change, by deals");
    return h("div", {}, h("div", { class: "hp-big" }, h("b", {}, head), down.length ? h("span", {}, T(`싸게 팔린 집이 더 많은 곳 ${down.length}곳`, `${down.length} areas with more cheaper resales`)) : null),
      two(h, [h("div", { class: "by-rows" }, ...B.mood.map((x) => {
        const last = x.pts[x.pts.length - 1], hi = x.pts.reduce((a, q) => (q[1] >= a[1] ? q : a)), ref = hi === last ? x.pts.reduce((a, q) => (q[1] <= a[1] ? q : a)) : hi;
        return h("div", { class: stale(x) ? "by-old" : "" }, h("p", {}, say(x.name), h("small", {}, say(x.note)), old(h, x)), h("span", {}, spark(x.pts, x.ref)),
          h("b", {}, x.k === "bok" ? String(last[1]) : last[1].toFixed(1), h("small", {}, `${mOnly(ref[0])} ${x.k === "bok" ? ref[1] : ref[1].toFixed(1)}`)));
      }))],
      [!M ? wait() : h("div", {}, h3(h, T("거래로 본 심리", "Mood seen in deals"), " ", tag(h, T("매일 자동", "Updated daily"))), h("p", { class: "hp-meta" }, T(`같은 집의 앞 거래보다 비싸게 팔린 비율 − 싸게 팔린 비율 (석 달 묶음, ${mOnly(M.months[M.months.length - 1])}은 진행 중)`, `Share resold for more − share resold for less (3-month windows; ${mOnly(M.months[M.months.length - 1])} in progress)`)),
        lines(h, M.months, [{ n: T("서울", "Seoul"), v: s, c: 1 }, { n: sh("11680"), v: A["11680"]?.v ?? [], c: 2 }, { n: sh("11350"), v: A["11350"]?.v ?? [], c: 3 }],
          { ticks: [-20, 0, 20], fmt: pm, xl: (q, i) => (i % 3 ? "" : mOnly(q)), label: T("비싸게 팔린 비율에서 싸게 팔린 비율을 뺀 값", "Share resold for more minus share resold for less") }),
        h("p", { class: "by-say" }, down.length ? T(`최근 석 달 싸게 팔린 집이 더 많은 곳: ${down.slice(0, 6).map(nm).join(" · ")}. `, `More cheaper resales in the last 3 months: ${down.slice(0, 6).map(nm).join(", ")}. `) : T("최근 석 달 싸게 팔린 집이 뚜렷이 더 많은 곳은 없어요. ", "No area clearly had more cheaper resales in the last 3 months. "),
          up.length ? T(`비싸게 팔린 집이 가장 두드러진 곳: ${up.slice(0, 3).map(nm).join(" · ")}.`, `Dearer resales stand out most in ${up.slice(0, 3).map(nm).join(", ")}.`) : ""))]),
      fold(h, open, "mood", T("ⓘ 계산 방법과 자료", "ⓘ Method and sources"), () => [h("ul", { class: "hz-notes" }, ...[
        M ? T(`거래로 본 심리는 같은 집(단지와 면적이 같은 집)이 ${M.gap}일 안에 다시 팔린 경우만 세요. 값이 ${M.band}% 안이면 '비슷'으로 두고, 비교할 쌍이 30개보다 적은 곳은 비워요.`, `Mood in deals counts only homes of the same complex and size resold within ${M.gap} days. Within ${M.band}% counts as the same, and areas with fewer than 30 pairs are left blank.`) : "",
        T("석 달을 묶어서 한 달쯤 늦게 움직여요. 한 달씩 보면 설문과 어느 정도 같이 움직이지만(상관 약 0.5) 앞날을 먼저 알려 주지는 않았어요.", "Three-month windows move about a month late. Month by month it moves partly with the surveys (correlation about 0.5) but it did not lead them."),
        T("설문 숫자는 기사·발표 요약에서 옮긴 거예요. 새 발표가 나오면 손으로 고치고, 오래되면 '지난 자료'로 흐려져요.", "Survey figures come from news reports and summaries. They are updated by hand and fade to ‘Older figures’ when out of date."),
        T("참고용 통계예요. 집을 사고파는 결정에 대한 조언이 아니에요.", "For reference only. Not advice on buying or selling a home."),
      ].filter(Boolean).map((x) => h("li", {}, x))), from(h, B.mood)]));
  };
  return card(h, "buyers:kr-view", T("서울·경기", "Seoul and Gyeonggi"), [{ k: "money", t: v1, body: money }, { k: "room", t: v2, body: room }, { k: "mood", t: v3, body: mood }]);
}

// ── 뉴질랜드 ──
export function nzBuyers(h: H, b: Buyers, auto: (Pub & NzLend) | null, areas: Record<string, { n: number | null; med: number | null } | null>, shp: { w: number; lb: { h: number; areas: Shape[] } } | null, rate: number | null): HTMLElement {
  const B = b.nz, [, v2, v3] = VIEWS(), open = new Set<string>(), v1 = T("💰 누가 사나", "💰 Who buys");

  const money = (): Node => {
    const F = B.first, last = F.pts[F.pts.length - 1], top = Math.max(...F.pts.map((p) => p[1])) * 1.08, use = auto && auto.m >= B.lend.m ? auto : B.lend, rise = F.pts.length > 2 && !stale(F) && F.pts.every((p, i) => !i || p[1] > F.pts[i - 1][1]);
    const chg = (v: number) => T(`${Math.abs(v)}% ${v < 0 ? "줄었" : "늘었"}`, `${v < 0 ? "down" : "up"} ${Math.abs(v)}%`), total = T(`${Math.round(use.total / 100)}억 달러`, `$${(use.total / 1000).toFixed(1)} billion`), lo = T("자기 돈 20% 미만", "Under 20% deposit"), hi = T("20% 이상", "20% or more");
    const low = pubBox(h, use, h3(h, T(`첫 집 대출의 자기 돈 비율 (${mOnly(use.m)})`, `First-home loans by deposit (${mOnly(use.m)})`), " ", use === B.lend ? null : tag(h, T("매달 자동", "Updated monthly"))),
      h("div", { class: "by-bar", role: "img", "aria-label": `${lo} ${use.high}%, ${hi} ${100 - use.high}%` }, h("i", { class: "by-c d1", style: `flex:${use.high} 0 0` }, `${lo} ${use.high}%`), h("i", { class: "by-c o1", style: `flex:${100 - use.high} 0 0` }, `${hi} ${100 - use.high}%`)),
      h("p", { class: "by-say" }, T(`새 모기지는 ${total}로 1년 전보다 ${chg(use.totalYoy)}고, 그 가운데 투자자 대출은 ${chg(use.invYoy)}어요.`, `New mortgages were ${total}, ${chg(use.totalYoy)} on a year ago; the part lent to investors was ${chg(use.invYoy)}.`),
        rise ? T(` 첫 집을 사는 사람의 몫은 ${F.pts.length}분기 이어서 커졌어요.`, ` First-home buyers’ share has grown for ${F.pts.length} quarters in a row.`) : ""));
    return h("div", {}, h("div", { class: stale(F) ? "hp-big by-old" : "hp-big" }, h("span", {}, T("첫 집 사는 사람", "First-home buyers")), h("b", { class: "by-own" }, `${last[1]}%`), h("span", {}, F.record && !stale(F) ? T("역대 최고", "a record") : "")),
      two(h, [pubBox(h, F, h3(h, T("팔린 집 가운데 첫 집을 산 사람의 몫", "First-home buyers’ share of purchases")), h("div", { class: "by-hb", role: "list" }, ...F.pts.map(([q, v], i) => h("div", { role: "listitem" }, h("span", {}, qTxt(q, F.pts[i - 1]?.[0])), h("i", {}, h("i", { class: i === F.pts.length - 1 ? "on" : "", style: `width:${((v / top) * 100).toFixed(1)}%` })), h("b", {}, `${v}%`)))))],
        [low]),
      h("p", { class: "hp-meta" }, T("현금으로만 산 사람의 비율은 공개 자료를 찾지 못해 넣지 않았어요.", "No public figure was found for all-cash buyers, so it is left out.")),
      from(h, [F, use]));
  };

  const me = mine<{ cash: number; inc: number }>("buyers:nz", { cash: 200000, inc: 160000 }), L = (shp?.lb.areas ?? []).filter((a) => areas[a.k]?.med != null);
  let pick = L.some((a) => a.k === store.get("nz-price:lb")) ? store.get("nz-price:lb")! : "lb:waitemata";
  const room = (): Node => {
    if (!shp || !L.length) return h("p", { class: "hp-p" }, T("동네별 매매가 자료를 기다리는 중이에요.", "Waiting for suburb prices."));
    const R = B.rules, out = h("div", {}), mapBox = h("div", {}), pickLine = h("p", { class: "by-pick" }), own = h("div", {}), nm = (a: Shape) => T(a.ko, a.en), med = (a: Shape) => areas[a.k]?.med ?? null;
    let bud = 0;
    const line = () => {
      const a = shp.lb.areas.find((x) => x.k === pick), m = a && med(a);
      if (!a) return;
      pickLine.replaceChildren(h("b", {}, nm(a)), " ", m == null ? T("최근 매매가 적어 중간 값이 없어요", "too few sales for a median") : T(`중간 매매가 ${nzd(m)} · 예산보다 ${m > bud ? `${nzd(m - bud)} 비쌈` : `${nzd(bud - m)} 여유`}`, `median ${nzd(m)} · ${m > bud ? `${nzd(m - bud)} over budget` : `${nzd(bud - m)} to spare`}`) + ((areas[a.k]?.n ?? 0) < 100 ? T(" · 최근 1년 매매가 적음", " · few sales last year") : ""));
    };
    const update = () => {
      const [x, by] = nzBudget(me.v.cash, me.v.inc, R), loan = Math.max(0, x - me.v.cash), ok = L.filter((a) => med(a)! <= x).length;
      bud = x;
      own.replaceChildren(ownLine(h, me.own(), () => { me.reset(); cash.set(me.v.cash); inc.set(me.v.inc); update(); }));
      out.replaceChildren(h("div", { class: "hp-big" }, h("span", {}, T("중간 집값이 예산 안인 곳", "Median price within budget")), h("b", { class: "by-own" }, T(`오클랜드 ${L.length}곳 중 ${ok}곳`, `${ok} of ${L.length} Auckland areas`))),
        h("p", { class: "by-sum one" }, T(`계산된 예산 ${nzk(x)} = 내 돈 ${nzk(me.v.cash)} + 대출 ${nzk(loan)}`, `Budget ${nzk(x)} = my ${nzk(me.v.cash)} + loan ${nzk(loan)}`)),
        h("p", { class: "hp-meta" }, by === "dep" ? T(`자기 돈이 집값의 ${R.dep}%가 되는 데서 막혀요`, `Limited by the ${R.dep}% deposit`) : T(`대출이 소득의 ${R.dti}배에 닿아서 막혀요`, `Limited by debt of ${R.dti} times income`), rate && loan ? T(` · 매주 약 ${nzd((repay(loan, rate, R.years) * 12) / 52)} (1년 고정 ${rate.toFixed(2)}%, ${R.years}년)`, ` · about ${nzd((repay(loan, rate, R.years) * 12) / 52)} a week (1-year fixed ${rate.toFixed(2)}%, ${R.years} years)`) : ""));
      const m = shapeMap({ w: shp.w, h: shp.lb.h, areas: shp.lb.areas, label: T("오클랜드 구역별 중간 매매가와 예산 지도", "Map of Auckland median prices against budget"), pick, on: (k) => { pick = k; line(); }, name: (a) => T(a.s ?? a.ko, a.es), size: (a) => (a.r > 20 ? 10 : a.r > 13 ? 8.8 : 7.4) * (isEN() ? 0.9 : 1),
        cell: (a) => { const v = med(a); return v == null ? { p: null, txt: "–", tip: `${nm(a)} · ${T("거래 적음", "few sales")}` } : { p: v > x ? { fill: "color-mix(in srgb, var(--muted) 14%, var(--surface))", ink: "var(--text)" } : teal(stepOf(x / v - 1, [0.05, 0.12, 0.2, 0.3])), txt: `$${(v / 1e6).toFixed(2)}m`, tip: `${nm(a)} ${nzd(v)}` }; } });
      mapBox.replaceChildren(m.el as unknown as Node);
      line();
    };
    const ko = !isEN(), set = (k: "cash" | "inc") => (v: number) => { me.v[k] = v; me.save(); update(); };
    const cash = numIn(h, T("내 돈", "My money"), T("만 달러", "NZ$ 000"), me.v.cash, ko ? 1e4 : 1e3, ko ? "1" : "10", set("cash")), inc = numIn(h, T("가구 연소득 (세전)", "Household income"), T("만 달러", "NZ$ 000 a year"), me.v.inc, ko ? 1e4 : 1e3, ko ? "1" : "5", set("inc"));
    update();
    return h("div", {}, h("p", { class: "hp-meta" }, tag(h, T("자동", "Automatic")), " ", T("동네 중간 매매가(정부 자료, 매달) · 은행 금리(매일) · 대출 규정", "Median prices (government, monthly) · bank rates (daily) · lending rules"), old(h, R)),
      h("div", { class: "by-in" }, cash.el, inc.el), own,
      two(h, [out], [mapBox, tealBar(h, ["5%", "12%", "20%", "30%"], T("색이 강할수록 예산에 여유가 큰 곳 · 회색은 중간 집값이 예산보다 비싼 곳", "Stronger colour = more room in the budget · grey = median price above budget")), pickLine]),
      fold(h, open, "how", T("ⓘ 계산 방법과 자료", "ⓘ Method and sources"), () => [h("ul", { class: "hz-notes" }, ...[
        T(`예산은 '자기 돈이 집값의 ${R.dep}%가 되는 값'과 '내 돈 + 소득의 ${R.dti}배' 가운데 작은 쪽이에요. 은행은 이보다 높은 비율로 빌려줄 수 있는 몫이 정해져 있어 예외도 있어요.`, `The budget is the smaller of ‘the price your money covers ${R.dep}% of’ and ‘your money + ${R.dti} times income’. Banks may lend beyond this within a set quota, so there are exceptions.`),
        T("실제 대출은 생활비, 다른 빚, 은행이 시험하는 더 높은 금리 때문에 이보다 적을 수 있어요. 변호사·점검 비용은 넣지 않았어요.", "Actual loans can be smaller because of living costs, other debts and the higher test rate banks use. Legal and inspection costs are not included."),
        T("중간 매매가는 최근 1년에 팔린 집의 가운데 값이라, 아파트가 많은 시티는 낮게, 큰 집이 많은 곳은 높게 나와요.", "The median is the middle sale price over the last year, so the apartment-heavy city centre looks low and areas with large houses look high."),
        T("비자에 따라 집을 살 수 없거나 허가가 필요할 수 있어요. 은행 심사 결과나 투자 조언이 아니에요.", "Depending on your visa you may not be able to buy, or may need consent. This is not a bank decision or investment advice."),
      ].map((x) => h("li", {}, x))), from(h, [R])]));
  };

  const mood = (): Node => {
    const M = B.mood, p = M.pts, last = p[p.length - 1], f = (v: number) => `${pm(v)}%`.replace("+", ""), b0 = M.buy[M.buy.length - 2], b1 = M.buy[M.buy.length - 1];
    let k = 0;
    while (k < p.length - 1 && p[p.length - 1 - k][1] < p[p.length - 2 - k][1]) k++;
    const mv = (d: number) => T(d > 0 ? "늘고" : d < 0 ? "줄고" : "그대로고", d > 0 ? "up" : d < 0 ? "down" : "flat");
    return pubBox(h, M, h("div", { class: "hp-big" }, h("b", {}, T(`'살 때'는 ${mv(b1[1] - b0[1])}, '오른다'는 ${mv(last[1] - p[p.length - 2][1])}`, `‘Good time to buy’ ${mv(b1[1] - b0[1])}, ‘prices will rise’ ${mv(last[1] - p[p.length - 2][1])}`))),
      h("p", { class: "hp-meta" }, T(`1년 뒤 집값이 '오른다' − '내린다' 응답, ASB 분기 조사 (오클랜드는 ${M.akl}%)`, `Net share expecting higher prices in a year, ASB quarterly survey (Auckland: ${M.akl}%)`)),
      lines(h, p.map((x) => x[0]), [{ n: f(last[1]), v: p.map((x) => x[1]), c: 2 }], { ticks: [0, 10, 20, 30], fmt: f, xl: (m) => mOnly(m), label: T("집값이 오른다는 응답에서 내린다는 응답을 뺀 값", "Net share expecting higher house prices"), hh: 140 }),
      h("p", { class: "by-say" }, T(`'지금이 살 때'라는 응답은 ${mOnly(b0[0])} ${b0[1]}% → ${mOnly(b1[0])} ${b1[1]}%${b1[1] > b0[1] ? "로 늘었어요" : b1[1] < b0[1] ? "로 줄었어요" : "로 같아요"}(살 때 − 아닐 때).`, `‘Good time to buy’ went from ${b0[1]}% (${mOnly(b0[0])}) to ${b1[1]}% (${mOnly(b1[0])}), net of ‘bad time’.`), k > 1 ? T(` 값이 오를 거라는 기대는 ${k}번 이어서 줄었어요.`, ` Expectations of higher prices fell ${k} surveys in a row.`) : ""),
      from(h, [M], ` · ${T("달은 발표된 달", "months are release months")} (${mShort(p[0][0])}~${mShort(last[0])})`));
  };
  return card(h, "buyers:nz-view", T("오클랜드·전국", "Auckland and New Zealand"), [{ k: "money", t: v1, body: money }, { k: "room", t: v2, body: room }, { k: "mood", t: v3, body: mood }]);
}
