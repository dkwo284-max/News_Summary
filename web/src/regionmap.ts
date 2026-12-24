// 지역 타일 지도: 오른·내린 지역 수, 지도 모양 타일, 선택 지역 자세히, 순위 막대 — 뉴질랜드 16개 지역 렌트(housing.ts)
// 상승 빨강 / 하락 파랑 (한국식). 집값 지도(실제 지도 모양)는 pricemap.ts · seoul.ts · nzprice.ts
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
  notes: string[];
  updated?: string;
  sources: { label: string; url: string }[];
}

const NS = "http://www.w3.org/2000/svg";
export const svgEl = (tag: string, attrs: Record<string, string | number>, text?: string) => {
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

export function regionMap(h: H, cfg: MapCfg): HTMLElement {
  let kind = cfg.kinds[0], pick: string | null = null;
  let cmp: Cmp = cfg.cmp;
  const kindOf = (key: string) => cfg.kinds.find((k) => k.key === key)!;
  const val = (a: Area, k: KindCfg = kind) => a.t[k.key]?.[cmp] ?? null;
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
      h("span", { class: "sh-ch" }, h("b", {}, k.label)),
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
      const nm = cfg.short(a);
      const v = val(a), cls = lvl(v, kind);
      const vt = v == null ? "–" : `${arrow(v, kind.band)}${sign(v)}`;
      const tip = `${a.ko} ${kind.label} ${sign(v)} · ${kind.fmt(a.t[kind.key]?.now ?? null)}`;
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

  // ④ 순위 막대 (0 기준 좌우) + 작은 그래프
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
    const sum = h("p", { class: "sh-sum" }, `${kind.label} — ${recentTxt} ${cfg.deal}, ${cmpTxt()} 대비`, " ",
      h("span", { class: "hz-chg up" }, `▲ 오른 ${cfg.noun} ${c.up}`), " · ", h("span", { class: "hz-chg flat" }, `보합 ${c.flat}`), " · ",
      h("span", { class: "hz-chg dn" }, `▼ 내린 ${cfg.noun} ${c.down}`), c.na ? ` · ${cfg.na[1]} ${c.na}` : "");
    body.replaceChildren(
      countRow(),
      sum,
      mapBox,
      h("h3", { class: "hz-h3" }, `📊 ${cfg.noun}별 ${kind.label} 순위 (${cmpTxt()} 대비 · 지금 ${kind.unit} · ${cfg.span} 흐름)`),
      bars());
    notesBox.replaceChildren(...cfg.notes.map((n) => h("li", {}, n)));
  }
  draw();

  root.append(
    h("div", { class: "board-head" }, h("h2", {}, cfg.title), h("span", { class: "board-meta" }, cfg.meta)),
    h("div", { class: "sh-ctl" }, kindSeg, cmpSeg), body,
    notesBox,
    h("p", { class: "board-note" }, cfg.updated ? `갱신 ${cfg.updated} · ` : "", ...cfg.sources.flatMap((s, i) => [i ? " · " : "", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, `${s.label} ↗`)])));
  return root;
}
