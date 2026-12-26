// 집값 지도 조각들: 실제 지도 모양 색칠 · 색 띠 · 흐름 선 · 금액대 표 · 순위 · '언제 가격'
// 한국(seoul.ts)과 뉴질랜드(nzprice.ts)가 같이 씀. 상승 빨강 / 하락 파랑 (한국 시세표 관례)
import { sign, svgEl, type H } from "./regionmap";

export const isEN = (): boolean => !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;
export const T = (ko: string, en: string) => (isEN() ? en : ko);
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** '202108' → '2021년 8월' */
export const mFull = (m: string) => T(`${m.slice(0, 4)}년 ${+m.slice(4, 6)}월`, `${MON[+m.slice(4, 6) - 1]} ${m.slice(0, 4)}`);
/** '202108' → '’21.8' */
export const mShort = (m: string) => `’${m.slice(2, 4)}.${+m.slice(4, 6)}`;
/** '202612' → '12월' */
export const mOnly = (m: string) => T(`${+m.slice(4, 6)}월`, MON[+m.slice(4, 6) - 1]);
/** 첫 달에서 i 달 뒤 */
export function mAdd(first: string, i: number): string {
  const n = +first.slice(0, 4) * 12 + (+first.slice(4, 6) - 1) + i;
  return `${Math.floor(n / 12)}${String((n % 12) + 1).padStart(2, "0")}`;
}
export const mDiff = (a: string, b: string) => (+a.slice(0, 4) - +b.slice(0, 4)) * 12 + (+a.slice(4, 6) - +b.slice(4, 6));
/** 지도·표 칸에 쓰는 짧은 값: +1.2 / −0.3 / 0.0 */
export const f1 = (v: number) => { const x = Math.abs(v).toFixed(1); return (x === "0.0" ? "" : v > 0 ? "+" : "−") + x; };
export const store = {
  get(k: string): string | null { try { return localStorage.getItem(k); } catch { return null; } },
  set(k: string, v: string): void { try { localStorage.setItem(k, v); } catch { /* 저장소 못 씀 */ } },
};

// ── 색 ──
export interface Paint { fill: string; ink: string }
const PCT = [10, 26, 46, 84, 100];
const mix = (c: string, p: number) => `color-mix(in srgb, var(--${c}) ${p}%, var(--surface))`;
/** 방향이 뚜렷하지 않은 곳 */
export const GREY: Paint = { fill: mix("muted", 14), ink: "var(--text)" };
export const paint = (dir: number, l: number): Paint => ({ fill: mix(dir > 0 ? "hz-up" : "hz-dn", PCT[l]), ink: l >= 3 ? "var(--sh-on)" : "var(--text)" });
/** 화면에 찍히는 소수 한 자리로 단계를 정해, 같은 숫자는 같은 색이 되게 */
export const level = (v: number, st: number[]) => st.filter((x) => Math.round(Math.abs(v) * 10) / 10 >= x).length;

// ── 고르는 버튼 줄 ──
export function chipRow(h: H, label: string, items: { k: string; t: string; off?: string }[], cur: string, on: (k: string) => void): HTMLElement {
  return h("div", { class: "chips hp-chips", role: "group", "aria-label": label }, ...items.map(({ k, t, off }) => {
    const b = h("button", { type: "button", class: "chip", "aria-pressed": String(k === cur), ...(off ? { disabled: "", title: off } : {}) }, t);
    b.addEventListener("click", () => on(k));
    return b;
  }));
}

// ── 지도 ──
export interface Shape { k: string; ko: string; en: string; s?: string; es: string; sub?: string; sube?: string; d: string; x: number; y: number; r: number; big?: [number, number] }
export interface Cell { p: Paint | null; txt: string; tip: string }
export interface MapOpt { w: number; h: number; areas: Shape[]; label: string; pick: string; cell: (a: Shape) => Cell; /** null = 글씨 없음, 빈 글자 = 숫자만 */ name: (a: Shape) => string | null; size: (a: Shape) => number; halo?: boolean; on: (k: string) => void }
/** 지도 하나. 고른 곳의 굵은 테두리는 맨 위에 따로 그려, 고를 때 지도를 다시 그리지 않음 */
export function shapeMap(o: MapOpt): { el: SVGElement; pick: (k: string) => void } {
  const g = svgEl("svg", { class: "hp-map", viewBox: `0 0 ${o.w} ${o.h}`, role: "group", "aria-label": o.label });
  const ol = svgEl("path", { class: "hp-ol", "fill-rule": "evenodd", "aria-hidden": "true" }), txt: SVGElement[] = [], el = new Map<string, SVGElement>();
  const pick = (k: string) => {
    const a = o.areas.find((x) => x.k === k);
    ol.setAttribute("d", a?.d ?? "");
    el.forEach((e, c) => e.setAttribute("aria-pressed", String(c === k)));
  };
  for (const a of o.areas) {
    const c = o.cell(a);
    const p = svgEl("path", { d: a.d, "fill-rule": "evenodd", class: c.p ? "hp-a" : "hp-a na", tabindex: 0, role: "button", "aria-label": c.tip, ...(c.p ? { style: `fill:${c.p.fill}` } : {}) });
    p.append(svgEl("title", {}, c.tip));
    const go = () => { pick(a.k); o.on(a.k); };
    p.addEventListener("click", go);
    p.addEventListener("keydown", (e) => { const k = (e as KeyboardEvent).key; if (k === "Enter" || k === " ") { e.preventDefault(); go(); } });
    el.set(a.k, p);
    g.append(p);
    const nm = o.name(a);
    if (nm == null) continue;
    const z = o.size(a), x = a.x + (a.big?.[0] ?? 0), y = a.y + (a.big?.[1] ?? 0) - (nm ? 0 : z * 0.6);
    const st = o.halo ? "" : `stroke:${c.p?.fill ?? "var(--surface)"}`, ink = o.halo || !c.p ? "var(--text)" : c.p.ink, cls = o.halo ? " halo" : "";
    if (nm) txt.push(svgEl("text", { x, y: y - 1, "font-size": z, class: `hp-n${cls}`, style: st, fill: ink }, nm));
    txt.push(svgEl("text", { x, y: y + z - 0.5, "font-size": /\d/.test(c.txt) ? z - 0.4 : z * 0.86, class: `hp-v${cls}`, style: st, fill: ink }, c.txt));
  }
  g.append(ol, ...txt);
  pick(o.pick);
  return { el: g, pick };
}

/** 색 띠 한 줄: 칸 경계에 값. peak = 고점에서 멀수록 진한 파랑, 아니면 가운데 회색을 두고 양쪽 */
export function stepBar(h: H, peak: boolean, st: number[], note: string): HTMLElement {
  const cells = peak ? [4, 3, 2, 1, 0].map((l) => paint(-1, l)) : [...[3, 2, 1, 0].map((l) => paint(-1, l)), GREY, ...[0, 1, 2, 3].map((l) => paint(1, l))];
  const n = cells.length, lab = h("div", { class: "hp-sl" });
  const put = (i: number, t: string) => lab.append(h("span", { style: `left:${((i / n) * 100).toFixed(2)}%` }, t));
  if (peak) [...st].reverse().forEach((x, i) => put(i + 1, `−${x}%`));
  else [3, 2, 1].forEach((j, i) => { put(i + 1, `−${st[j]}${j === 3 ? "%" : ""}`); put(n - 1 - i, `+${st[j]}${j === 3 ? "%" : ""}`); });
  return h("div", { class: "hp-sw" }, h("div", { class: "hp-sc", style: `--n:${n}`, "aria-hidden": "true" }, ...cells.map((c) => h("i", { style: `background:${c.fill}` }))), lab, h("p", { class: "hp-meta" }, note));
}

// ── 흐름 선 ──
export interface LineOpt {
  label: string; tip: (m: string, v: number) => string;
  /** 고점(빨강)·바닥(회색) 점을 찍을 자리, 지금 값과 같았던 달(점선이 여기서 지금까지) */
  peak?: number; low?: number; same?: number; hh?: number;
  /** 배경 띠: [첫 달 자리, 끝 달 자리, 클래스, 위에 적을 표시] */
  bands?: [number, number, string, string][];
}
export function trendLine(h: H, ms: string[], v: (number | null)[], o: LineOpt): HTMLElement | null {
  const P = v.map((x, i) => [i, x] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (P.length < 3) return null;
  const W = 344, Hh = o.hh ?? 112, L = 6, R = 40, T0 = 20, B = o.low != null ? 32 : 22, n = ms.length - 1;
  const lo = Math.min(...P.map((p) => p[1])), hi = Math.max(...P.map((p) => p[1]));
  const X = (i: number) => L + (i * (W - L - R)) / n, Y = (x: number) => T0 + ((hi - x) * (Hh - T0 - B)) / (hi - lo || 1);
  const s = svgEl("svg", { class: "hp-ln", viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": o.label });
  for (const [a, b, c, t] of o.bands ?? []) {
    const x = X(Math.max(0, a - 0.5)), w = X(Math.min(n, b + 0.5)) - x;
    s.append(svgEl("rect", { x, y: 14, width: w, height: Hh - 29, class: `hp-bd ${c}` }));
    if (w >= 11) s.append(svgEl("text", { x: x + w / 2, y: 10, class: `hp-bt ${c}`, "text-anchor": "middle" }, t));
  }
  // 세로 눈금: 긴 흐름은 해마다, 짧은 흐름은 석 달마다
  const yearly = n > 30, every = n > 100 ? 2 : 1;   // 9년이 넘으면 해 이름은 한 해 걸러 하나
  ms.forEach((m, i) => {
    if (yearly ? !m.endsWith("01") : (n - i) % 3) return;
    s.append(svgEl("line", { x1: X(i), x2: X(i), y1: 14, y2: Hh - 15, class: "hp-g" }), svgEl("text", { x: X(i) + (yearly ? 2 : 0), y: Hh - 4, class: "hp-x", "text-anchor": yearly || i < 2 ? "start" : "middle" }, yearly ? (+m.slice(0, 4) % every ? "" : m.slice(0, 4)) : mShort(m)));
  });
  const [li, lv] = P[P.length - 1];
  if (o.same != null) s.append(svgEl("line", { x1: X(o.same), x2: X(li), y1: Y(lv), y2: Y(lv), class: "hp-same" }));
  s.append(svgEl("path", { d: "M" + P.map(([i, x]) => `${X(i).toFixed(1)},${Y(x).toFixed(1)}`).join("L"), class: "hp-l" }));
  const dot = (i: number, y: number, cls: string, t: string, dx: number, dy: number, an: string) =>
    s.append(svgEl("circle", { cx: X(i), cy: y, r: 4, class: `hp-d ${cls}` }), svgEl("text", { x: X(i) + dx, y: y + dy, class: "hp-t", "text-anchor": an }, t));
  if (o.low != null && v[o.low] != null && o.low !== li) dot(o.low, Y(v[o.low]!), "low", T("바닥", "Low"), 0, 15, "middle");
  if (o.peak != null && v[o.peak] != null && o.peak !== li) dot(o.peak, Y(v[o.peak]!), "up", T("고점", "Peak"), 0, -8, "middle");
  if (o.same != null) { const left = X(o.same) > 62; dot(o.same, Y(lv), "dn", T("같은 값", "Same level"), left ? -8 : 2, left ? 3 : -9, left ? "end" : "start"); }
  dot(li, Y(lv), "now", T("지금", "Now"), 8, 4, "start");
  // 손가락·마우스: 그 달의 값
  const cross = svgEl("line", { y1: 14, y2: Hh - 15, class: "hz-cross", visibility: "hidden" }), hit = svgEl("rect", { x: 0, y: 0, width: W, height: Hh, fill: "transparent" });
  s.append(cross, hit);
  const tip = h("div", { class: "hz-tip hp-tip", hidden: "" });
  const show = (ev: Event) => {
    const r = s.getBoundingClientRect(), px = (((ev as PointerEvent).clientX - r.left) / r.width) * W;
    const [i, x] = P.reduce((a, b) => (Math.abs(X(b[0]) - px) < Math.abs(X(a[0]) - px) ? b : a));
    cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(h("b", {}, mFull(ms[i])), h("span", {}, o.tip(ms[i], x)));
    tip.hidden = false;
    tip.style.left = `${Math.min(Math.max((X(i) / W) * r.width + 10, 0), Math.max(0, r.width - tip.offsetWidth))}px`;
  };
  hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
  return h("div", { class: "hz-wrap hp-lnw" }, s as unknown as Node, tip);
}
/** 지금=100 으로 맞춘 지수의 그 달 값 → '지금보다 12.3% 낮았어요' */
export function vsNow(x: number): string {
  const d = Math.round((x - 100) * 10) / 10;
  return d === 0 ? T("지금과 같은 값", "Same as now") : d < 0 ? T(`지금보다 ${Math.abs(d).toFixed(1)}% 낮음`, `${Math.abs(d).toFixed(1)}% below now`) : T(`지금보다 ${d.toFixed(1)}% 높음`, `${d.toFixed(1)}% above now`);
}

// ── '언제 가격' ──
export interface When { st: "new" | "near" | "below"; m: string | null; early: boolean; low: string; up: number; dir: "up" | "down" | null }
export interface Peak { m: string; v: number }
const WHEN: Paint[] = [
  { fill: mix("hz-up", 92), ink: "var(--sh-on)" }, { fill: mix("hz-up", 30), ink: "var(--text)" },
  { fill: mix("hz-dn", 13), ink: "var(--text)" }, { fill: mix("hz-dn", 27), ink: "var(--text)" }, { fill: mix("hz-dn", 43), ink: "var(--text)" },
  { fill: mix("hz-dn", 62), ink: "#0b1120" }, { fill: mix("hz-dn", 100), ink: "var(--sh-on)" }, { fill: "var(--hp-old)", ink: "var(--sh-on)" }];
/** 0 신고점 갱신 중 · 1 신고점 부근 · 2 최근 1년 안 · 3 2022년 뒤 · 4 2021년 하반기 · 5 2021년 상반기 · 6 2020년 · 7 그보다 전 */
export function whenCls(w: When, asof: string): number {
  if (w.st === "new") return 0;
  if (w.st === "near") return 1;
  if (!w.m) return 7;
  const y = +w.m.slice(0, 4);
  return mDiff(asof, w.m) <= 12 ? 2 : y >= 2022 ? 3 : y === 2021 ? (+w.m.slice(4, 6) > 6 ? 4 : 5) : y === 2020 ? 6 : 7;
}
export const whenPaint = (w: When, asof: string) => WHEN[whenCls(w, asof)];
export const whenCell = (w: When) => (w.st === "new" ? T("신고점", "High") : w.st === "near" ? T("고점권", "Near") : w.m ? mShort(w.m) : "–");
export function whenText(w: When): string {
  if (w.st === "new") return T("신고점 갱신 중", "Setting new highs");
  if (w.st === "near") return T("신고점이거나 그 부근", "At or near its record high");
  if (!w.m) return T("첫 자료보다 낮은 값", "Below the first month on record");
  return w.dir === "up" ? T(`${mFull(w.m)} 가격까지 올라옴`, `Back up to ${mFull(w.m)} prices`) : T(`${mFull(w.m)} 가격으로 되돌아감`, `Back down to ${mFull(w.m)} prices`);
}
export function whenLegend(h: H, used: Set<number>, asof: string, old: string): HTMLElement {
  const yy = Math.floor((+asof.slice(0, 4) * 12 + +asof.slice(4, 6) - 14) / 12);   // 1년보다 더 지난 달 가운데 가장 최근 해
  const lab = [T("신고점 갱신 중", "Setting new highs"), T("고점권(신고점 부근)", "Near a record high"), T("최근 1년 안", "Within the last year"), yy > 2022 ? T(`2022~${yy % 100}년`, `2022–${yy % 100}`) : T("2022년", "2022"),
    T("2021년 하반기", "Late 2021"), T("2021년 상반기", "Early 2021"), T("2020년", "2020"), old];
  return h("div", { class: "hp-lg" }, ...lab.map((t, i) => (used.has(i) ? h("span", {}, h("i", { style: `background:${WHEN[i].fill}` }), t) : "")));
}
/** 2021~22년 고점 뒤 가장 낮았던 달과, 거기서 지금까지 오른 폭(%) */
export function trough(ix: (number | null)[], first: string): { i: number; up: number } | null {
  const a = mDiff("202101", first), b = mDiff("202212", first);
  let pk = -1, lo = -1;
  for (let i = Math.max(0, a); i <= b && i < ix.length; i++) if (ix[i] != null && (pk < 0 || ix[i]! > ix[pk]!)) pk = i;
  if (pk < 0) return null;
  for (let i = pk; i < ix.length; i++) if (ix[i] != null && (lo < 0 || ix[i]! <= ix[lo]!)) lo = i;
  return { i: lo, up: 10000 / ix[lo]! - 100 };
}
/** 자세히 칸: '강남구 2025년 10월 가격으로 되돌아감' + 고점·바닥 한 줄 + 점선 그래프 */
export function whenCard(h: H, name: string, w: When, peak: Peak, ix: (number | null)[], first: string, start: string): (Node | string)[] {
  const t = trough(ix, first), end = ix.length - 1, at = (m: string) => mDiff(m, first);
  const from = Math.max(0, Math.min(at(start), w.m ? at(w.m) - 14 : at(start)));
  const top = peak.v < 0 ? T(`고점(${mFull(peak.m)})보다 ${sign(peak.v)}`, `${sign(peak.v)} from the peak (${mFull(peak.m)})`) : T("고점이 바로 지금", "The peak is now");
  const bot = !t ? "" : t.up < 0.5 ? T("지금이 2022년 고점 뒤 가장 낮은 수준", "the lowest since the 2022 peak") : T(`바닥(${mFull(mAdd(first, t.i))})보다 +${t.up.toFixed(0)}%`, `+${t.up.toFixed(0)}% from the low (${mFull(mAdd(first, t.i))})`);
  const ms = ix.slice(from).map((_, i) => mAdd(first, from + i));
  const g = trendLine(h, ms, ix.slice(from), {
    label: T(`${name} 집값 지수 흐름`, `${name} price index`), tip: (_m, x) => vsNow(x), hh: 132,
    peak: w.st === "new" ? undefined : at(peak.m) - from, low: t && t.i < end - 1 && t.up >= 0.5 ? t.i - from : undefined, same: w.st === "below" && w.m ? at(w.m) - from : undefined,
  });
  return [h("p", { class: `hp-wt ${w.st === "below" ? "dn" : "up"}` }, whenText(w)), h("p", { class: "hp-p" }, [top, bot].filter(Boolean).join(" · ")), g ?? ""];
}

// ── 금액대·가격대 표 ──
export interface HeatCol { t: string; sub?: string; go?: boolean }
export interface HeatRow { name: string; sub?: string; all?: boolean; d: (number | null)[]; un: (i: number) => boolean }
export function heat(h: H, cols: HeatCol[], rows: HeatRow[], st: number[], w: number, label: string): HTMLElement {
  return h("table", { class: "hp-ht", style: `--w:${w}px`, "aria-label": label },
    h("thead", {}, h("tr", {}, h("td", {}), ...cols.map((c) => h("th", { scope: "col" }, c.t, c.sub ? h("small", {}, c.sub) : "")))),
    h("tbody", {}, ...rows.map((r) => h("tr", r.all ? { class: "all" } : {}, h("th", { scope: "row" }, r.name, r.sub ? h("small", {}, r.sub) : ""), ...r.d.map((v, i) => {
      const go = cols[i]?.go ? " go" : "";
      if (v == null) return h("td", { class: `no${go}` }, "–");
      if (r.un(i)) return h("td", { class: `no${go}` }, f1(v));
      const p = paint(v, level(v, st));
      return h("td", { class: go.trim(), style: `background:${p.fill};color:${p.ink}` }, f1(v));
    })))));
}
export const heatLegend = (h: H, grey: string) => h("div", { class: "hp-lg" }, h("span", {}, h("i", { style: `background:${paint(1, 3).fill}` }), T("오름", "Up")), h("span", {}, h("i", { style: `background:${paint(-1, 3).fill}` }), T("내림", "Down")), h("span", {}, grey));

// ── 순위 (접힌 칸) ──
export interface RankRow { k: string; name: string; v: number | null; txt: string; lo?: number | null; hi?: number | null; cls: "up" | "dn" | "flat" | "na"; sub?: string }
export function rankList(h: H, rows: RankRow[], pick: string, on: (k: string) => void, label: string): HTMLElement {
  const S = Math.max(1, ...rows.map((r) => Math.abs(r.v ?? 0))) * (rows.some((r) => r.lo != null) ? 1.25 : 1), X = (v: number) => 50 + Math.max(-1, Math.min(1, v / S)) * 50;
  return h("div", { class: `sh-bars hp-rk${isEN() ? " en" : ""}`, role: "list", "aria-label": label }, ...rows.map((r) => {
    const b = h("button", { type: "button", role: "listitem", class: `sh-row${r.k === pick ? " pick" : ""}`, "data-k": r.k }, h("span", { class: "sh-rn" }, r.name),
      h("span", { class: "sh-rb" }, h("i", { class: `b ${r.cls === "na" ? "flat" : r.cls}`, style: r.v == null ? "width:0" : r.v >= 0 ? `left:50%;width:${X(r.v) - 50}%` : `left:${X(r.v)}%;width:${50 - X(r.v)}%` }),
        r.lo != null && r.hi != null ? h("i", { class: `ci${r.lo < -S ? " cl" : ""}${r.hi > S ? " cr" : ""}`, style: `left:${X(r.lo)}%;width:${X(r.hi) - X(r.lo)}%` }) : null),
      h("span", { class: `sh-rv hz-chg ${r.cls}` }, r.txt), h("span", { class: "sh-rp" }, r.sub ?? ""));
    b.addEventListener("click", () => on(r.k));
    return b;
  }));
}
/** 접힌 칸: 펴 둔 상태를 다시 그려도 지키도록 열림 표시를 밖에서 받음 */
export function fold(h: H, open: Set<string>, key: string, title: string, body: () => (Node | string)[]): HTMLElement {
  const slot = h("div", {}), e = h("details", { class: "hp-more", ...(open.has(key) ? { open: "" } : {}) }, h("summary", {}, title), slot);
  const fill = () => { if (e.open && !slot.childNodes.length) slot.append(...body()); };
  e.addEventListener("toggle", () => { if (e.open) open.add(key); else open.delete(key); fill(); });
  fill();
  return e;
}
/** 자세히 칸 제목: 지도에서 누르기 어려운 작은 곳도 고를 수 있게 목록으로. g 가 있으면 그 이름으로 묶음 */
export function areaSelect(h: H, areas: { k: string; t: string; g?: string }[], pick: string, on: (k: string) => void): HTMLElement {
  const opt = (a: { k: string; t: string }) => h("option", { value: a.k, ...(a.k === pick ? { selected: "" } : {}) }, a.t);
  const s = h("select", { class: "hp-sel", "aria-label": T("지역 고르기", "Choose an area") },
    ...[...new Set(areas.map((a) => a.g))].flatMap((g) => { const os = areas.filter((a) => a.g === g).map(opt); return g ? [h("optgroup", { label: g }, ...os)] : os; }));
  s.addEventListener("change", () => on(s.value));
  return h("h4", { class: "hp-h" }, h("span", { "aria-hidden": "true" }, "📍"), s);
}
export const src = (h: H, xs: { label: string; url: string }[]) => xs.flatMap((s, i) => [i ? " · " : "", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, `${s.label} ↗`)]);
