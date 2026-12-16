// 지역 타일 지도: 오른·내린 지역 수, 지도 모양 타일, 선택 지역 자세히, (두 가격 사분면), 순위 막대
// 서울 25개 구 아파트(seoul.ts)와 뉴질랜드 16개 지역 렌트(housing.ts)가 같이 씀. 상승 빨강 / 하락 파랑 (한국식)
import { sparkline } from "./home";

export type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
export type Cmp = "chg3" | "yoy";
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

export function regionMap(h: H, cfg: MapCfg): HTMLElement {
  let kind = cfg.kinds[0], cmp: Cmp = cfg.cmp, pick: string | null = null;
  const kindOf = (key: string) => cfg.kinds.find((k) => k.key === key)!;
  const val = (a: Area, k: KindCfg = kind) => a.t[k.key]?.[cmp] ?? null;
  const root = h("section", { class: "costs sh" });
  const recentTxt = `${ym(cfg.recent[0])}~${ym(cfg.recent[2])}`;
  const cmpTxt = () => (cmp === "chg3" ? `직전 3개월(${ym(cfg.prev[0])}~${ym(cfg.prev[2])})` : "1년 전 같은 3개월");   // 영어 사전에 '… 대비' 꼴로 들어 있음

  const kindSeg = h("div", { class: "chips", role: "group", "aria-label": "가격 종류" });
  const cmpSeg = h("div", { class: "chips", role: "group", "aria-label": "비교 기준" });
  const body = h("div", {});
  const seg = (box: HTMLElement, items: [string, string][], cur: () => string, set: (k: string) => void) => {
    box.replaceChildren(...items.map(([k, label]) => {
      const b = h("button", { type: "button", class: "chip", "aria-pressed": String(cur() === k) }, label);
      b.addEventListener("click", () => { set(k); draw(); });
      return b;
    }));
  };

  // ① 한눈에: 오른·보합·내린 지역 수 (막대 길이 = 지역 수)
  const counts = (k: KindCfg) => {
    const c = { up: 0, flat: 0, down: 0, na: 0 };
    for (const a of cfg.areas) {
      const v = val(a, k);
      if (v == null) c.na++; else if (v > k.band) c.up++; else if (v < -k.band) c.down++; else c.flat++;
    }
    return c;
  };
  const countRow = () => h("div", { class: "sh-counts", style: `--n:${cfg.kinds.length}` }, ...cfg.kinds.map((k) => {
    const c = counts(k), tot = Math.max(1, c.up + c.flat + c.down + c.na);
    const w = (n: number) => `width:${(n / tot) * 100}%`;
    const btn = h("button", { type: "button", class: `sh-count${k === kind ? " on" : ""}`, "aria-pressed": String(k === kind) },
      h("b", {}, k.label),
      h("span", { class: "sh-cnt" }, h("span", { class: "hz-chg up" }, `▲${c.up}`), " ", h("span", { class: "hz-chg flat" }, `–${c.flat}`), " ", h("span", { class: "hz-chg dn" }, `▼${c.down}`)),
      h("span", { class: "sh-stack", role: "img", "aria-label": `${k.label} 상승 ${c.up}, 보합 ${c.flat}, 하락 ${c.down}${c.na ? `, 판정 없음 ${c.na}` : ""}개 ${cfg.noun}` },
        h("i", { class: "up", style: w(c.up) }), h("i", { class: "flat", style: w(c.flat) }), h("i", { class: "dn", style: w(c.down) }), h("i", { class: "na", style: w(c.na) })));
    btn.addEventListener("click", () => { kind = k; draw(); });
    return btn;
  }));

  // ② 지도 모양 타일
  const tileMap = () => {
    const grid = h("div", { class: "sh-map", style: `--cols:${cfg.cols}`, role: "group", "aria-label": `${cfg.place} ${cfg.noun}별 ${kind.label} 변화 지도` });
    for (const a of cfg.areas) {
      const p = cfg.pos[a.code];
      if (!p) continue;
      const v = val(a), nm = cfg.short(a);
      const t = h("button", { type: "button", class: `sh-tile ${lvl(v, kind)}${pick === a.code ? " pick" : ""}`, style: `grid-column:${p[0] + 1};grid-row:${p[1] + 1}`,
        "aria-label": `${a.ko} ${kind.label} ${sign(v)}`, title: `${a.ko} ${kind.label} ${sign(v)} · ${kind.fmt(a.t[kind.key]?.now ?? null)}` },
        h("span", { class: `n${nm.length >= 5 ? " long" : ""}` }, nm), h("span", { class: "v" }, v == null ? "–" : `${arrow(v, kind.band)}${sign(v)}`));
      t.addEventListener("click", () => { pick = pick === a.code ? null : a.code; draw(); });
      grid.append(t);
    }
    if (cfg.divider) grid.append(h("i", { class: `sh-river ${cfg.divider.cls}`, style: `--div:${cfg.divider.row}`, "aria-hidden": "true" }));
    return grid;
  };
  const legend = () => {
    const [b, t2, t3] = [kind.band, ...kind.steps];
    return h("p", { class: "bh-legend sh-leg" },
      ...[["dn3", `−${t3}%↓`], ["dn2", `−${t2}~${t3}`], ["dn1", `−${b}~${t2}`], ["flat", "보합"], ["up1", `+${b}~${t2}`], ["up2", `+${t2}~${t3}`], ["up3", `+${t3}%↑`], ["na", cfg.na[0]]]
        .map(([c, l]) => h("span", {}, h("i", { class: `bh-key sh-k ${c}` }), ` ${l} `)));
  };

  // ③ 선택한 지역 자세히
  const detail = () => {
    const a = cfg.areas.find((x) => x.code === pick);
    if (!a) return h("p", { class: "board-note" }, cfg.hint);
    const sub = cfg.sub?.(a);
    return h("div", { class: "sh-detail" }, h("h4", {}, `📍 ${a.ko}`, sub ? " " : "", sub ? h("small", { class: "muted" }, sub) : ""),
      h("div", { class: "sh-dgrid", style: `--n:${cfg.kinds.length}` }, ...cfg.kinds.map((k) => {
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

  // ④ 두 가격 사분면 (예: 매매 × 전세)
  const quad = () => {
    if (!cfg.quad) return null;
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

  // ⑤ 순위 막대 (0 기준 좌우) + 작은 그래프
  const bars = () => {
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
    seg(cmpSeg, [["chg3", `직전 3개월 대비`], ["yoy", "1년 전 대비"]], () => cmp, (k) => (cmp = k as Cmp));
    const c = counts(kind);
    const mapBox = h("div", { class: `sh-mw${cfg.side ? " side" : ""}` }, h("div", {}, tileMap(), legend()), detail());
    body.replaceChildren(
      countRow(),
      h("p", { class: "sh-sum" }, `${kind.label} — ${recentTxt} ${cfg.deal}, ${cmpTxt()} 대비`, " ",
        h("span", { class: "hz-chg up" }, `▲ 오른 ${cfg.noun} ${c.up}`), " · ", h("span", { class: "hz-chg flat" }, `보합 ${c.flat}`), " · ",
        h("span", { class: "hz-chg dn" }, `▼ 내린 ${cfg.noun} ${c.down}`), c.na ? ` · ${cfg.na[1]} ${c.na}` : ""),
      mapBox,
      quad() ?? "",
      h("h3", { class: "hz-h3" }, `📊 ${cfg.noun}별 ${kind.label} 순위 (${cmpTxt()} 대비 · 지금 ${kind.unit} · ${cfg.span} 흐름)`), bars());
  }
  draw();

  root.append(
    h("div", { class: "board-head" }, h("h2", {}, cfg.title), h("span", { class: "board-meta" }, cfg.meta)),
    h("div", { class: "sh-ctl" }, kindSeg, cmpSeg), body,
    h("ul", { class: "hz-notes" }, ...cfg.notes.map((n) => h("li", {}, n))),
    h("p", { class: "board-note" }, cfg.updated ? `갱신 ${cfg.updated} · ` : "", ...cfg.sources.flatMap((s, i) => [i ? " · " : "", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, `${s.label} ↗`)])));
  return root;
}
