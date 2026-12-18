// 지역 타일 지도: 오른·내린 지역 수, 지도 모양 타일, 선택 지역 자세히, (두 가격 사분면), 순위 막대
// 서울 25개 구 아파트(seoul.ts)와 뉴질랜드 16개 지역 렌트(housing.ts)가 같이 씀. 상승 빨강 / 하락 파랑 (한국식)
// 단기 보기(cfg.quick, 서울만): '⚡ 최근 4주' 버튼 — 같은 단지·같은 면적형 비교값과 90% 범위로 색칠(범위가 0을 걸치면 회색),
// 순위 막대에 범위 선, 서울 전체 주간 흐름 선(잠정 주 점선 + 주간 거래 수 띠 + 표로 보기)
import { sparkline } from "./home";

export type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
export type Cmp = "chg3" | "yoy" | "quick";
/** series: [달, 값, 건수] — 달은 'YYYYMM' 또는 'YYYY-MM' */
export interface Trend { now: number | null; n3: number; chg3: number | null; yoy: number | null; series: [string, number | null, number][] }
export interface Area { code: string; ko: string; t: Record<string, Trend> }
export interface KindCfg {
  key: string;
  label: string;          // '매매' — 개수 칸·문장 머리
  chip: string;           // '🏠 매매'
  unit: string;           // 순위 제목 '지금 …'
  tileUnit: string;       // 자세히 칸 '매매 · …'
  fmt: (v: number | null) => string;
  band: number;           // ± 이 안은 보합
  steps: [number, number]; // 색 진하기 경계 (2단계, 3단계)
  nText?: (n: number) => string; // 자세히 칸 아래 '최근 3개월 거래 n건'
}
/** 단기 보기 한 칸: 같은 단지·같은 면적형 기준 대비 m(%)과 90% 범위 lo~hi, 비교 단지 수 n, 그 기간 거래 수 c,
 *  sig(1 오름 / -1 내림 / 0 뚜렷하지 않음 / null 판정 없음), 단지별로 오른 곳 up · 비슷 same · 내린 곳 dn */
export interface QVal { m: number | null; lo: number | null; hi: number | null; n: number; c: number; sig: -1 | 0 | 1 | null; up?: number; same?: number; dn?: number }
export interface QuickCfg {
  label: string;          // '⚡ 최근 4주'
  range: string;          // '11/21~12/18'
  baseRange: string;      // '8/29~11/20' — 지도의 비교 기준(직전 12주)
  steps: [number, number]; // 색 진하기 경계 (%)
  minN: number;           // 비교 단지가 이보다 적으면 판정 없음
  areas: Record<string, Record<string, QVal>>;   // 지역 코드 → 종류 → 값
  whole: Record<string, QVal>;                   // 전체(서울) 최근 4주
  weeks: { s: string; e: string; prov: boolean }[];
  wbase: string;          // 주간 흐름의 고정 기준 '7/4~9/25'
  line: Record<string, QVal[]>;                  // 종류 → 주마다 (오래된 주 → 최근 주)
  hint: string;
  notes: string[];
}
export interface MapCfg {
  title: string; meta: string;
  place: string;          // '서울' — 지도 이름
  noun: string;           // '구' | '지역'
  deal: string;           // '거래' | '신규 계약' — 요약 문장
  kinds: KindCfg[]; cmp: Cmp;
  areas: Area[];
  pos: Record<string, [number, number]>;   // code → [열, 행]
  cols: number;
  nameW?: string;         // 순위 막대의 이름 칸 너비 (기본 4.2em)
  divider?: { row: number; cls: string };  // 이 행 위에 가로줄 (한강·쿡 해협)
  side?: boolean;         // 넓은 화면에서 지도 옆에 자세히
  short: (a: Area) => string;
  sub?: (a: Area) => string;               // 자세히 제목 옆 (주요 도시)
  recent: string[]; prev: string[];
  span: string;           // '15개월' | '2년'
  hint: string;
  na: [string, string];   // [범례 '거래 적음', 요약 '거래 적어 판정 없음']
  quad?: { x: string; y: string; title: string; note: string };
  notes: string[];
  quick?: QuickCfg;       // 있으면 비교 기준에 '최근 4주' 버튼
  remember?: string;      // 고른 비교 기준을 이 브라우저에 기억할 localStorage 키
  updated?: string;
  sources: { label: string; url: string }[];
}

const NS = "http://www.w3.org/2000/svg";
const svgEl = (tag: string, attrs: Record<string, string | number>, text?: string) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (text != null) e.textContent = text;
  return e;
};
export const ym = (m: string) => `${+m.slice(-2)}월`;
export const ymFull = (m: string) => `${m.slice(0, 4)}.${+m.slice(-2)}`;
/** '2026-11-21' → '11/21' */
export const md = (iso: string) => `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}`;
export const sign = (v: number | null, d = 1) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
const arrow = (v: number | null, band: number) => (v == null || Math.abs(v) <= band ? "" : v > 0 ? "▲ " : "▼ ");
/** 변화율 → 색 단계 (up1~3 / dn1~3 / flat / na) */
function lvl(v: number | null, k: KindCfg): string {
  if (v == null) return "na";
  const a = Math.abs(v);
  if (a <= k.band) return "flat";
  const s = a < k.steps[0] ? 1 : a < k.steps[1] ? 2 : 3;
  return `${v > 0 ? "up" : "dn"}${s}`;
}
const dirCls = (v: number | null, k: KindCfg) => lvl(v, k).replace(/\d/, "");

// ── 단기 보기 도우미 ──
/** 뚜렷한 쪽만 색 (범위가 0을 걸치면 flat = 회색) */
function qlvl(q: QVal | null | undefined, steps: [number, number]): string {
  if (!q || q.m == null || q.sig == null) return "na";
  if (q.sig === 0) return "flat";
  const a = Math.abs(q.m);
  return `${q.sig > 0 ? "up" : "dn"}${a < steps[0] ? 1 : a < steps[1] ? 2 : 3}`;
}
const qdir = (q?: QVal | null) => (!q || q.sig == null ? "na" : q.sig > 0 ? "up" : q.sig < 0 ? "dn" : "flat");
const qarrow = (q?: QVal | null) => (q?.sig === 1 ? "▲ " : q?.sig === -1 ? "▼ " : "");
const verdict = (q?: QVal | null) => (!q || q.sig == null ? "판정 없음" : q.sig > 0 ? "▲ 뚜렷하게 오름" : q.sig < 0 ? "▼ 뚜렷하게 내림" : "뚜렷하지 않음");
const qrange = (q: QVal) => `90% 범위 ${sign(q.lo)}~${sign(q.hi)}`;
function niceStep(raw: number): number {
  const p = 10 ** Math.floor(Math.log10(raw || 1));
  const m = raw / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
}

export function regionMap(h: H, cfg: MapCfg): HTMLElement {
  const Q = cfg.quick;
  let kind = cfg.kinds[0], pick: string | null = null;
  let cmp: Cmp = cfg.cmp;
  try {
    const v = cfg.remember ? localStorage.getItem(cfg.remember) : null;
    if (v === "chg3" || v === "yoy" || (v === "quick" && Q)) cmp = v;
  } catch { /* 저장소 못 씀 */ }
  const isQ = () => cmp === "quick" && !!Q;
  const kindOf = (key: string) => cfg.kinds.find((k) => k.key === key)!;
  const val = (a: Area, k: KindCfg = kind) => a.t[k.key]?.[cmp as "chg3" | "yoy"] ?? null;
  const qv = (a: Area, k: KindCfg = kind): QVal | null => Q?.areas[a.code]?.[k.key] ?? null;
  const root = h("section", { class: "costs sh" });
  const recentTxt = `${ym(cfg.recent[0])}~${ym(cfg.recent[2])}`;
  const cmpTxt = () => (cmp === "chg3" ? `직전 3개월(${ym(cfg.prev[0])}~${ym(cfg.prev[2])})` : "1년 전 같은 3개월");   // 영어 사전에 '… 대비' 꼴로 들어 있음

  const kindSeg = h("div", { class: "chips", role: "group", "aria-label": "가격 종류" });
  const cmpSeg = h("div", { class: "chips", role: "group", "aria-label": "비교 기준" });
  const body = h("div", {});
  const notesBox = h("ul", { class: "hz-notes" });
  const seg = (box: HTMLElement, items: [string, string][], cur: () => string, set: (k: string) => void) => {
    box.replaceChildren(...items.map(([k, label]) => {
      const b = h("button", { type: "button", class: "chip", "aria-pressed": String(cur() === k) }, label);
      b.addEventListener("click", () => { set(k); draw(); });
      return b;
    }));
  };

  // ① 한눈에: 오른·보합·내린 지역 수 (막대 길이 = 지역 수). 단기 보기에서는 뚜렷하게 오른·내린 지역 수 + 전체 값
  const counts = (k: KindCfg) => {
    const c = { up: 0, flat: 0, down: 0, na: 0 };
    for (const a of cfg.areas) {
      if (isQ()) {
        const s = qv(a, k)?.sig;
        if (s == null) c.na++; else if (s > 0) c.up++; else if (s < 0) c.down++; else c.flat++;
        continue;
      }
      const v = val(a, k);
      if (v == null) c.na++; else if (v > k.band) c.up++; else if (v < -k.band) c.down++; else c.flat++;
    }
    return c;
  };
  const countRow = () => h("div", { class: "sh-counts", style: `--n:${cfg.kinds.length}` }, ...cfg.kinds.map((k) => {
    const c = counts(k), tot = Math.max(1, c.up + c.flat + c.down + c.na);
    const w = (n: number) => `width:${(n / tot) * 100}%`;
    const whole = isQ() ? Q!.whole[k.key] : null;
    const words = isQ() ? ["뚜렷하게 오름", "뚜렷하지 않음", "뚜렷하게 내림"] : ["상승", "보합", "하락"];
    const btn = h("button", { type: "button", class: `sh-count${k === kind ? " on" : ""}`, "aria-pressed": String(k === kind) },
      h("span", { class: "sh-ch" }, h("b", {}, k.label), whole ? h("span", { class: `sh-cw hz-chg ${qdir(whole)}` }, `${cfg.place} ${sign(whole.m)}`) : null),
      h("span", { class: "sh-cnt" }, h("span", { class: "hz-chg up" }, `▲${c.up}`), " ", h("span", { class: "hz-chg flat" }, `–${c.flat}`), " ", h("span", { class: "hz-chg dn" }, `▼${c.down}`)),
      h("span", { class: "sh-stack", role: "img", "aria-label": `${k.label} ${words[0]} ${c.up}, ${words[1]} ${c.flat}, ${words[2]} ${c.down}${c.na ? `, 판정 없음 ${c.na}` : ""}개 ${cfg.noun}` },
        h("i", { class: "up", style: w(c.up) }), h("i", { class: "flat", style: w(c.flat) }), h("i", { class: "dn", style: w(c.down) }), h("i", { class: "na", style: w(c.na) })));
    btn.addEventListener("click", () => { kind = k; draw(); });
    return btn;
  }));

  // ①-2 단기 보기: 전체(서울) 한 줄 + 비교 단지 중 오른·비슷·내린 곳 비율
  const quickHead = () => {
    const q = Q!.whole[kind.key];
    if (!q) return null;
    const tot = Math.max(1, (q.up ?? 0) + (q.same ?? 0) + (q.dn ?? 0));
    const w = (n?: number) => `width:${((n ?? 0) / tot) * 100}%`;
    return h("div", { class: "sh-qhead" },
      h("p", { class: "sh-q1" }, h("b", {}, `${cfg.place} 전체`), " ", h("span", { class: `v hz-chg ${qdir(q)}` }, q.m == null ? "–" : `${qarrow(q)}${sign(q.m)}`), " ",
        q.m == null ? h("span", { class: "muted" }, "판정 없음") : h("span", { class: "muted" }, `(${qrange(q)})`), q.m == null ? "" : " — ",
        q.m == null ? "" : h("span", { class: `hz-chg ${qdir(q)}` }, verdict(q))),
      q.up != null ? h("div", { class: "sh-qshare" },
        h("span", { class: "sh-stack", role: "img", "aria-label": `비교 단지 ${q.n}곳 중 오름 ${q.up}, 비슷 ${q.same}, 내림 ${q.dn}` },
          h("i", { class: "up", style: w(q.up) }), h("i", { class: "flat", style: w(q.same) }), h("i", { class: "dn", style: w(q.dn) })),
        h("span", {}, `비교 단지 ${q.n.toLocaleString()}곳 중`, " ", h("span", { class: "hz-chg up" }, `▲ 오름 ${q.up}`), " · ", h("span", { class: "hz-chg flat" }, `비슷(±1%) ${q.same}`), " · ",
          h("span", { class: "hz-chg dn" }, `▼ 내림 ${q.dn}`))) : null);
  };

  // ② 지도 모양 타일
  const tileMap = () => {
    const grid = h("div", { class: "sh-map", style: `--cols:${cfg.cols}`, role: "group", "aria-label": `${cfg.place} ${cfg.noun}별 ${kind.label} 변화 지도` });
    for (const a of cfg.areas) {
      const p = cfg.pos[a.code];
      if (!p) continue;
      const nm = cfg.short(a);
      let cls: string, vt: string, tip: string;
      if (isQ()) {
        const q = qv(a);
        cls = qlvl(q, Q!.steps);
        vt = q?.m == null ? "–" : `${qarrow(q)}${sign(q.m)}`;
        tip = q?.m == null ? `${a.ko} · ${kind.label} · 비교 단지 ${q?.n ?? 0}곳 · 판정 없음`
          : `${a.ko} · ${kind.label} · 최근 4주 ${sign(q.m)} · ${qrange(q)} · ${verdict(q)} · 비교 단지 ${q.n}곳`;
      } else {
        const v = val(a);
        cls = lvl(v, kind);
        vt = v == null ? "–" : `${arrow(v, kind.band)}${sign(v)}`;
        tip = `${a.ko} ${kind.label} ${sign(v)} · ${kind.fmt(a.t[kind.key]?.now ?? null)}`;
      }
      const t = h("button", { type: "button", class: `sh-tile ${cls}${pick === a.code ? " pick" : ""}`, style: `grid-column:${p[0] + 1};grid-row:${p[1] + 1}`,
        "aria-label": tip, title: tip },
        h("span", { class: `n${nm.length >= 5 ? " long" : ""}` }, nm), h("span", { class: "v" }, vt));
      t.addEventListener("click", () => { pick = pick === a.code ? null : a.code; draw(); });
      grid.append(t);
    }
    if (cfg.divider) grid.append(h("i", { class: `sh-river ${cfg.divider.cls}`, style: `--div:${cfg.divider.row}`, "aria-hidden": "true" }));
    return grid;
  };
  const legend = () => {
    if (isQ()) {
      const [s1, s2] = Q!.steps;
      return h("p", { class: "bh-legend sh-leg" },
        ...[["dn3", `−${s2}%↓`], ["dn2", `−${s1}~${s2}`], ["dn1", `−0~${s1}`], ["flat", "뚜렷하지 않음"], ["up1", `+0~${s1}`], ["up2", `+${s1}~${s2}`], ["up3", `+${s2}%↑`], ["na", cfg.na[0]]]
          .map(([c, l]) => h("span", {}, h("i", { class: `bh-key sh-k ${c}` }), ` ${l} `)));
    }
    const [b, t2, t3] = [kind.band, ...kind.steps];
    return h("p", { class: "bh-legend sh-leg" },
      ...[["dn3", `−${t3}%↓`], ["dn2", `−${t2}~${t3}`], ["dn1", `−${b}~${t2}`], ["flat", "보합"], ["up1", `+${b}~${t2}`], ["up2", `+${t2}~${t3}`], ["up3", `+${t3}%↑`], ["na", cfg.na[0]]]
        .map(([c, l]) => h("span", {}, h("i", { class: `bh-key sh-k ${c}` }), ` ${l} `)));
  };

  // ③ 선택한 지역 자세히
  const detail = () => {
    const a = cfg.areas.find((x) => x.code === pick);
    if (!a) return h("p", { class: "board-note" }, isQ() ? Q!.hint : cfg.hint);
    const sub = cfg.sub?.(a);
    return h("div", { class: "sh-detail" }, h("h4", {}, `📍 ${a.ko}`, sub ? " " : "", sub ? h("small", { class: "muted" }, sub) : ""),
      h("div", { class: "sh-dgrid", style: `--n:${cfg.kinds.length}` }, ...cfg.kinds.map((k) => {
        if (isQ()) {
          const q = qv(a, k);
          if (!q) return "";
          return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, `${k.label} · 최근 4주 (같은 단지)`),
            h("b", { class: `hz-tv hz-chg ${qdir(q)}` }, q.m == null ? "–" : `${qarrow(q)}${sign(q.m)}`),
            h("span", { class: "hz-ts" }, q.m == null ? `비교 단지가 ${Q!.minN}곳 미만이라 판정하지 않아요` : `${qrange(q)} · ${verdict(q)}`),
            h("span", { class: "hz-tn" }, q.up != null && q.m != null ? `비교 단지 ${q.n}곳 · 오름 ${q.up} · 비슷 ${q.same} · 내림 ${q.dn} · 거래 ${q.c}건` : `비교 단지 ${q.n}곳 · 거래 ${q.c}건`));
        }
        const t = a.t[k.key];
        if (!t) return "";
        const vals = t.series.map(([, v]) => v).filter((v): v is number => v != null);
        return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, `${k.label} · ${k.tileUnit}`),
          h("b", { class: "hz-tv" }, k.fmt(t.now)),
          h("span", { class: "hz-ts" }, "직전 3개월 ", h("span", { class: `hz-chg ${dirCls(t.chg3, k)}` }, `${arrow(t.chg3, k.band)}${sign(t.chg3)}`),
            " · ", "1년", " ", h("span", { class: `hz-chg ${dirCls(t.yoy, k)}` }, `${arrow(t.yoy, k.band)}${sign(t.yoy)}`)),
          vals.length > 2 ? (sparkline(vals, { w: 140, h: 30, label: `${a.ko} ${k.label} ${cfg.span}` }) as unknown as Node) : null,
          k.nText ? h("span", { class: "hz-tn" }, k.nText(t.n3)) : "");
      })));
  };

  // ④ 두 가격 사분면 (예: 매매 × 전세) — 단기 보기에서는 숨김(대부분 뚜렷하지 않아 점 위치가 흔들림에 가까움)
  const quad = () => {
    if (!cfg.quad || isQ()) return null;
    const kx = kindOf(cfg.quad.x), ky = kindOf(cfg.quad.y);
    const pts = cfg.areas.map((a) => ({ a, x: val(a, kx), y: val(a, ky) })).filter((p): p is { a: Area; x: number; y: number } => p.x != null && p.y != null);
    if (pts.length < 5) return null;
    const W = 340, Hh = 260, L = 34, R = 12, T = 14, B = 30;
    const m = Math.max(1, ...pts.flatMap((p) => [Math.abs(p.x), Math.abs(p.y)])) * 1.15;
    const X = (v: number) => L + ((v + m) / (2 * m)) * (W - L - R), Y = (v: number) => T + ((m - v) / (2 * m)) * (Hh - T - B);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "sh-quad", role: "img", "aria-label": `${cfg.noun}별 ${kx.label} 변화(가로)와 ${ky.label} 변화(세로), ${cmpTxt()} 대비` });
    svg.append(svgEl("rect", { x: X(0), y: T, width: X(m) - X(0), height: Y(0) - T, class: "q both-up" }),
      svgEl("rect", { x: L, y: Y(0), width: X(0) - L, height: Hh - B - Y(0), class: "q both-dn" }),
      svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), class: "ax0" }), svgEl("line", { x1: X(0), x2: X(0), y1: T, y2: Hh - B, class: "ax0" }),
      svgEl("text", { x: W - R - 2, y: T + 11, "text-anchor": "end", class: "ql up" }, `${kx.label}↑ ${ky.label}↑`),
      svgEl("text", { x: L + 2, y: T + 11, class: "ql" }, `${kx.label}↓ ${ky.label}↑`),
      svgEl("text", { x: W - R - 2, y: Hh - B - 5, "text-anchor": "end", class: "ql" }, `${kx.label}↑ ${ky.label}↓`),
      svgEl("text", { x: L + 2, y: Hh - B - 5, class: "ql dn" }, `${kx.label}↓ ${ky.label}↓`),
      svgEl("text", { x: (L + W - R) / 2, y: Hh - 6, "text-anchor": "middle", class: "axl" }, `${kx.label} 변화 → (${sign(-m, 0)} ~ ${sign(m, 0)})`),
      svgEl("text", { x: 10, y: (T + Hh - B) / 2, "text-anchor": "middle", class: "axl", transform: `rotate(-90 10 ${(T + Hh - B) / 2})` }, `${ky.label} 변화 →`));
    // 이름 겹침을 줄이려고 큰 변화부터 차례로, 겹치면 이름 생략 (점과 툴팁은 유지). 네 모서리 안내 글씨 자리도 비워 둠 (x1, y1, x2, y2)
    const cw = 64;
    const placed: [number, number, number, number][] = [
      [W - R - 2 - cw, T, W - R, T + 14], [L, T, L + 2 + cw, T + 14],
      [W - R - 2 - cw, Hh - B - 17, W - R, Hh - B], [L, Hh - B - 17, L + 2 + cw, Hh - B]];
    for (const p of pts.sort((a, b) => Math.abs(b.x) + Math.abs(b.y) - Math.abs(a.x) - Math.abs(a.y))) {
      const cx = X(p.x), cy = Y(p.y), nm = cfg.short(p.a);
      const c = svgEl("circle", { cx, cy, r: pick === p.a.code ? 6 : 4.5, class: `dot ${p.x > kx.band && p.y > ky.band ? "up" : p.x < -kx.band && p.y < -ky.band ? "dn" : "mix"}${pick === p.a.code ? " pick" : ""}` });
      c.append(svgEl("title", {}, `${p.a.ko} ${kx.label} ${sign(p.x)} · ${ky.label} ${sign(p.y)}`));
      c.addEventListener("click", () => { pick = p.a.code; draw(); });
      svg.append(c);
      const bx: [number, number, number, number] = [cx + 5, cy - 15, cx + 7 + nm.length * 10, cy - 2];
      if (!placed.some(([x1, y1, x2, y2]) => bx[0] < x2 && bx[2] > x1 && bx[1] < y2 && bx[3] > y1)) {
        placed.push(bx);
        svg.append(svgEl("text", { x: cx + 6, y: cy - 5, class: "dl" }, nm));
      }
    }
    return h("figure", { class: "hz-fig" }, h("h3", { class: "hz-h3" }, `${cfg.quad.title} (${cmpTxt()} 대비)`), svg as unknown as Node,
      h("p", { class: "board-note" }, cfg.quad.note));
  };

  // ④-2 단기 보기: 전체(서울) 주간 흐름 — 고정 기준 대비 수준 선 + 90% 띠, 잠정 주는 점선·빈 점, 아래에 주간 거래 수 띠
  const weekly = () => {
    const pts = Q!.line[kind.key] ?? [], wk = Q!.weeks;
    const ok = pts.filter((p) => p.m != null);
    if (ok.length < 3 || pts.length !== wk.length) return null;
    const W = Math.round(Math.min(640, Math.max(300, (document.querySelector("main")?.clientWidth || innerWidth) - 40)));
    const L = 40, R = 46, T = 20, PB = W < 480 ? 170 : 190, SH = 30, Hh = PB + 10 + SH + 22;
    const n = wk.length, step = (W - L - R) / n;
    const X = (i: number) => L + (i + 0.5) * step;
    const vs = ok.flatMap((p) => [p.m!, p.lo ?? p.m!, p.hi ?? p.m!]);
    let lo = Math.min(0, ...vs), hi = Math.max(0, ...vs);
    const pad = (hi - lo) * 0.1 || 1; lo -= pad; hi += pad;
    const Y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (PB - T);
    const last = pts.length - 1 - [...pts].reverse().findIndex((p) => p.m != null);
    const lp = pts[last];
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "hz-chart sh-wk", role: "img",
      "aria-label": `${cfg.place} 전체 ${kind.label} 주간 흐름, 같은 단지 ${Q!.wbase} 거래 대비. 최근 주 ${md(wk[last].s)}~${md(wk[last].e)} ${sign(lp.m)}${wk[last].prov ? " (잠정)" : ""}` });
    // 0 위(기준보다 높음)·아래(낮음) 배경
    const y0 = Y(0);
    svg.append(svgEl("rect", { x: L, y: T, width: W - L - R, height: y0 - T, class: "hz-band up" }),
      svgEl("rect", { x: L, y: y0, width: W - L - R, height: PB - y0, class: "hz-band dn" }));
    // 눈금
    const st = niceStep((hi - lo) / 4);
    for (let v = Math.ceil(lo / st) * st; v <= hi + 1e-9; v += st) {
      const vv = Math.abs(v) < 1e-9 ? 0 : v;
      if (vv !== 0) svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(vv), y2: Y(vv), class: "hz-grid" }));
      svg.append(svgEl("text", { x: L - 6, y: Y(vv) + 4, class: "hz-tick", "text-anchor": "end" }, `${vv > 0 ? "+" : vv < 0 ? "−" : ""}${+Math.abs(vv).toFixed(1)}%`));
    }
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: y0, y2: y0, class: "hz-ref" }));
    // 잠정 구간 (끝난 지 30일이 안 된 주)
    const fp = wk.findIndex((w) => w.prov);
    if (fp >= 0) {
      const x0 = L + fp * step;
      svg.append(svgEl("rect", { x: x0, y: T, width: W - R - x0, height: PB + 10 + SH - T, class: "sh-qprov" }),
        svgEl("line", { x1: x0, x2: x0, y1: T, y2: PB + 10 + SH, class: "sh-qprov-e" }),
        svgEl("text", { x: W - R - 2, y: T - 6, class: "sh-qprov-l", "text-anchor": "end" }, "잠정 · 신고 중"));
    }
    if (y0 - T > 16) svg.append(svgEl("text", { x: L + 4, y: T + 11, class: "hz-band-t up sh-halo" }, "▲ 기준보다 높음"));
    if (PB - y0 > 16) svg.append(svgEl("text", { x: L + 4, y: PB - 5, class: "hz-band-t dn sh-halo" }, "▼ 기준보다 낮음"));
    // 90% 띠 (이어진 구간마다)
    let run: number[] = [];
    const flush = () => {
      if (run.length > 1) {
        const up = run.map((i) => `${X(i).toFixed(1)},${Y(pts[i].hi ?? pts[i].m!).toFixed(1)}`);
        const dn = [...run].reverse().map((i) => `${X(i).toFixed(1)},${Y(pts[i].lo ?? pts[i].m!).toFixed(1)}`);
        svg.append(svgEl("polygon", { points: [...up, ...dn].join(" "), class: "sh-qband" }));
      }
      run = [];
    };
    pts.forEach((p, i) => (p.m == null ? flush() : run.push(i)));
    flush();
    // 선: 확정 주는 실선, 마지막 확정 주부터 잠정 주는 점선
    const idx = pts.map((p, i) => (p.m == null ? -1 : i)).filter((i) => i >= 0);
    const solid = idx.filter((i) => !wk[i].prov), lastSolid = solid[solid.length - 1];
    const dashed = idx.filter((i) => wk[i].prov || i === lastSolid);
    const poly = (ii: number[], cls: string) => ii.length > 1 && svg.append(svgEl("polyline", { points: ii.map((i) => `${X(i).toFixed(1)},${Y(pts[i].m!).toFixed(1)}`).join(" "), class: cls }));
    poly(solid, "sh-qline");
    poly(dashed, "sh-qline prov");
    for (const i of idx) svg.append(svgEl("circle", { cx: X(i), cy: Y(pts[i].m!), r: 4, class: `sh-qdot${wk[i].prov ? " prov" : ""}` }));
    svg.append(svgEl("text", { x: X(last) + 8, y: Y(lp.m!) + 4, class: `hz-end sh-halo ${qdir(lp) === "flat" ? "" : qdir(lp)}` }, sign(lp.m)));
    // 주간 거래 수 띠 (자체 눈금, 같은 가로축)
    const cmax = Math.max(1, ...pts.map((p) => p.c));
    const sy = PB + 10, bw = Math.min(18, step * 0.6);
    svg.append(svgEl("text", { x: L - 6, y: sy + SH / 2 + 4, class: "hz-tick", "text-anchor": "end" }, "거래 수"));
    pts.forEach((p, i) => {
      const bh = Math.max(1, (p.c / cmax) * (SH - 2));
      svg.append(svgEl("rect", { x: X(i) - bw / 2, y: sy + SH - bh, width: bw, height: bh, rx: 2, class: `sh-qc${wk[i].prov ? " prov" : ""}` }));
    });
    // 가로축: 주 끝나는 날 (좁으면 세 주마다, 마지막 주는 항상)
    const every = W < 480 ? 3 : 2;
    wk.forEach((w, i) => {
      if ((n - 1 - i) % every) return;
      svg.append(svgEl("text", { x: X(i), y: Hh - 6, class: "hz-tick", "text-anchor": "middle" }, md(w.e)));
    });
    // 마우스·손가락: 세로선 + 그 주 값
    const cross = svgEl("line", { y1: T, y2: sy + SH, class: "hz-cross", visibility: "hidden" });
    const hit = svgEl("rect", { x: L, y: T, width: W - L - R, height: sy + SH - T, fill: "transparent" });
    svg.append(cross, hit);
    const tip = h("div", { class: "hz-tip", hidden: "" });
    const show = (ev: PointerEvent) => {
      const r = svg.getBoundingClientRect();
      const px = ((ev.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.floor((px - L) / step)));
      const p = pts[i], w = wk[i];
      cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
      tip.replaceChildren(h("b", {}, `${md(w.s)}~${md(w.e)}${w.prov ? " (잠정)" : ""}`),
        h("span", { class: `hz-chg ${qdir(p)}` }, `기준 대비 ${sign(p.m)}`),
        p.m == null ? h("span", {}, "판정 없음") : h("span", {}, qrange(p)),
        h("span", {}, `비교 단지 ${p.n}곳 · 거래 ${p.c}건`));
      tip.hidden = false;
      tip.style.left = `${Math.min(Math.max((X(i) / W) * r.width + 10, 0), r.width - 160)}px`;
    };
    hit.addEventListener("pointermove", show as EventListener);
    hit.addEventListener("pointerdown", show as EventListener);
    hit.addEventListener("pointerleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
    const table = h("details", { class: "sh-qtab" }, h("summary", {}, "표로 보기"),
      h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
        h("thead", {}, h("tr", {}, ...["기간", "기준 대비", "90% 범위", "비교 단지", "거래 수"].map((t, i) => h("th", i ? { class: "num" } : {}, t)), h("th", {}, ""))),
        h("tbody", {}, ...wk.map((w, i) => {
          const p = pts[i];
          return h("tr", {}, h("td", {}, `${md(w.s)}~${md(w.e)}`),
            h("td", { class: "num" }, h("span", { class: `hz-chg ${qdir(p)}` }, sign(p.m))),
            h("td", { class: "num" }, p.m == null ? "–" : `${sign(p.lo)}~${sign(p.hi)}`),
            h("td", { class: "num" }, String(p.n)), h("td", { class: "num" }, String(p.c)), h("td", {}, w.prov ? "잠정" : ""));
        })))));
    return h("figure", { class: "hz-fig sh-wkf" },
      h("h3", { class: "hz-h3" }, `📈 ${cfg.place} 전체 ${kind.label} 주간 흐름`, " ", h("small", { class: "muted" }, `(같은 단지·같은 면적형, ${Q!.wbase} 거래 대비)`)),
      h("div", { class: "hz-legend sh-wkl" }, h("span", {}, h("i", { class: "hz-key sh-kl" }), "기준 대비 변화"), h("span", {}, h("i", { class: "hz-key sh-kb" }), "90% 범위"),
        h("span", {}, h("i", { class: "hz-key sh-kp" }), "잠정(신고 중)")),
      h("div", { class: "hz-wrap" }, svg as unknown as Node, tip),
      h("p", { class: "board-note" }, `선은 주마다 그 주 거래를 같은 단지·같은 면적형의 ${Q!.wbase} 거래와 비교한 값이에요(단지별 변화의 20% 절사 평균). 회색 띠가 0을 걸치면 기준과 뚜렷하게 다르지 않아요. 아래 막대는 주마다 신고된 거래 수 — 최근 주가 짧은 건 아직 신고 중이라서예요.`),
      table);
  };

  // ⑤ 순위 막대 (0 기준 좌우) + 작은 그래프. 단기 보기는 막대 + 90% 범위 선, 오른쪽에 비교 단지 수
  const bars = () => {
    if (isQ()) {
      const rows = cfg.areas.map((a) => ({ a, q: qv(a) })).sort((x, y) => (y.q?.m ?? -1e9) - (x.q?.m ?? -1e9));
      const has = rows.filter((r) => r.q?.m != null).map((r) => r.q!);
      const maxM = Math.max(1, ...has.map((q) => Math.abs(q.m!)));
      const maxCI = Math.max(maxM, ...has.flatMap((q) => [Math.abs(q.lo ?? 0), Math.abs(q.hi ?? 0)]));
      const S = Math.min(maxCI, maxM * 1.6);
      const X = (v: number) => 50 + Math.max(-1, Math.min(1, v / S)) * 50;
      return h("div", { class: "sh-bars q", style: cfg.nameW ? `--nw:${cfg.nameW}` : "", role: "list", "aria-label": `${cfg.noun}별 ${kind.label} 최근 4주 변화 순위` }, ...rows.map(({ a, q }) => {
        const m = q?.m ?? null, d = qdir(q);
        const row = h("button", { type: "button", role: "listitem", class: `sh-row${pick === a.code ? " pick" : ""}`,
          title: q && m != null ? `${a.ko} · ${sign(m)} · ${qrange(q)} · ${verdict(q)} · 비교 단지 ${q.n}곳` : `${a.ko} · 비교 단지 ${q?.n ?? 0}곳 · 판정 없음` },
          h("span", { class: "sh-rn" }, cfg.short(a).replace(/\n/g, " ")),
          h("span", { class: "sh-rb" },
            h("i", { class: `b ${d === "na" ? "flat" : d}`, style: m == null ? "width:0" : m >= 0 ? `left:50%;width:${X(m) - 50}%` : `left:${X(m)}%;width:${50 - X(m)}%` }),
            q && m != null && q.lo != null && q.hi != null ? h("i", { class: `ci${q.lo < -S ? " cl" : ""}${q.hi > S ? " cr" : ""}`, style: `left:${X(q.lo)}%;width:${X(q.hi) - X(q.lo)}%` }) : null),
          h("span", { class: `sh-rv hz-chg ${d}` }, m == null ? "–" : `${qarrow(q)}${sign(m)}`),
          h("span", { class: "sh-rp" }, `단지 ${q?.n ?? 0}`));
        row.addEventListener("click", () => { pick = a.code; draw(); root.scrollIntoView({ behavior: "smooth", block: "start" }); });
        return row;
      }));
    }
    const rows = cfg.areas.map((a) => ({ a, v: val(a) })).sort((x, y) => (y.v ?? -1e9) - (x.v ?? -1e9));
    const m = Math.max(1, ...rows.map((r) => Math.abs(r.v ?? 0)));
    return h("div", { class: "sh-bars", style: cfg.nameW ? `--nw:${cfg.nameW}` : "", role: "list", "aria-label": `${cfg.noun}별 ${kind.label} 변화 순위` }, ...rows.map(({ a, v }) => {
      const t = a.t[kind.key], vals = (t?.series ?? []).map(([, x]) => x).filter((x): x is number => x != null);
      const half = v == null ? 0 : (Math.abs(v) / m) * 50;
      const row = h("button", { type: "button", role: "listitem", class: `sh-row${pick === a.code ? " pick" : ""}` },
        h("span", { class: "sh-rn" }, cfg.short(a).replace(/\n/g, " ")),
        h("span", { class: "sh-rb" }, h("i", { class: `b ${dirCls(v, kind)}`, style: v == null ? "width:0" : v >= 0 ? `left:50%;width:${half}%` : `left:${50 - half}%;width:${half}%` })),
        h("span", { class: `sh-rv hz-chg ${dirCls(v, kind)}` }, v == null ? "–" : `${arrow(v, kind.band)}${sign(v)}`),
        h("span", { class: "sh-rp" }, kind.fmt(t?.now ?? null)),
        h("span", { class: "sh-rs" }, vals.length > 2 ? (sparkline(vals, { w: 64, h: 20, label: `${a.ko} ${cfg.span}` }) as unknown as Node) : null));
      row.addEventListener("click", () => { pick = a.code; draw(); root.scrollIntoView({ behavior: "smooth", block: "start" }); });
      return row;
    }));
  };

  function draw(): void {
    seg(kindSeg, cfg.kinds.map((k) => [k.key, k.chip]), () => kind.key, (k) => (kind = kindOf(k)));
    seg(cmpSeg, [["chg3", `직전 3개월 대비`], ["yoy", "1년 전 대비"], ...(Q ? [["quick", Q.label] as [string, string]] : [])], () => cmp, (k) => {
      cmp = k as Cmp;
      try { if (cfg.remember) localStorage.setItem(cfg.remember, cmp); } catch { /* 저장소 못 씀 */ }
    });
    const c = counts(kind);
    const mapBox = h("div", { class: `sh-mw${cfg.side ? " side" : ""}` }, h("div", {}, tileMap(), legend()), detail());
    const sum = isQ()
      ? h("p", { class: "sh-sum" }, `${kind.label} — 최근 4주(${Q!.range}) ${cfg.deal}, 같은 단지·같은 면적형의 직전 12주(${Q!.baseRange}) 대비`, " ",
        h("span", { class: "hz-chg up" }, `▲ 뚜렷하게 오른 ${cfg.noun} ${c.up}`), " · ", h("span", { class: "hz-chg flat" }, `뚜렷하지 않음 ${c.flat}`), " · ",
        h("span", { class: "hz-chg dn" }, `▼ 뚜렷하게 내린 ${cfg.noun} ${c.down}`), c.na ? ` · ${cfg.na[1]} ${c.na}` : "")
      : h("p", { class: "sh-sum" }, `${kind.label} — ${recentTxt} ${cfg.deal}, ${cmpTxt()} 대비`, " ",
        h("span", { class: "hz-chg up" }, `▲ 오른 ${cfg.noun} ${c.up}`), " · ", h("span", { class: "hz-chg flat" }, `보합 ${c.flat}`), " · ",
        h("span", { class: "hz-chg dn" }, `▼ 내린 ${cfg.noun} ${c.down}`), c.na ? ` · ${cfg.na[1]} ${c.na}` : "");
    body.replaceChildren(
      countRow(),
      sum,
      (isQ() ? quickHead() : null) ?? "",
      mapBox,
      quad() ?? "",
      (isQ() ? weekly() : null) ?? "",
      isQ()
        ? h("h3", { class: "hz-h3" }, `📊 ${cfg.noun}별 ${kind.label} 순위`, " ", h("small", { class: "muted" }, "최근 4주 · 가는 선 = 90% 범위"))
        : h("h3", { class: "hz-h3" }, `📊 ${cfg.noun}별 ${kind.label} 순위 (${cmpTxt()} 대비 · 지금 ${kind.unit} · ${cfg.span} 흐름)`),
      bars());
    notesBox.replaceChildren(...(isQ() ? Q!.notes : cfg.notes).map((n) => h("li", {}, n)));
  }
  draw();

  root.append(
    h("div", { class: "board-head" }, h("h2", {}, cfg.title), h("span", { class: "board-meta" }, cfg.meta)),
    h("div", { class: "sh-ctl" }, kindSeg, cmpSeg), body,
    notesBox,
    h("p", { class: "board-note" }, cfg.updated ? `갱신 ${cfg.updated} · ` : "", ...cfg.sources.flatMap((s, i) => [i ? " · " : "", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, `${s.label} ↗`)])));
  return root;
}
