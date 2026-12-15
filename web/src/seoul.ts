// 한국 탭 '부동산' 칩 위: 서울 25개 구 아파트 매매·전세·월세가 오르는지 내리는지 (자료: seoul-housing.json, scripts/seoul_housing.py)
// 국토교통부 실거래가 → 구·월별 전용 84㎡ 환산 중간값 → 최근 3개월 vs 직전 3개월 / 1년 전 같은 3개월
import { sparkline } from "./home";

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
type Kind = "trade" | "jeonse" | "wolse";
type Cmp = "chg3" | "yoy";
interface Trend { now: number | null; n3: number; chg3: number | null; yoy: number | null; dir: "up" | "down" | "flat" | null; series: [string, number | null, number][] }
interface Gu { code: string; ko: string; trade: Trend; jeonse: Trend; wolse: Trend }
export interface Seoul {
  updated: string; months: string[]; recent: string[]; prev: string[]; provisional: string; flat_band: number; min_n: number;
  gu: Gu[]; summary: Record<Kind, { up: number; down: number; flat: number }>; sources: { label: string; url: string }[]; warnings?: string[];
}

const KIND_LABEL: Record<Kind, string> = { trade: "매매", jeonse: "전세", wolse: "월세" };
const KIND_UNIT: Record<Kind, string> = { trade: "84㎡ 환산 매매가", jeonse: "84㎡ 환산 전세 보증금", wolse: "84㎡ 환산 월세" };
const TILE_UNIT: Record<Kind, string> = { trade: "84㎡ 환산", jeonse: "84㎡ 환산 보증금", wolse: "84㎡ 환산" };
// 서울 지도 모양 타일 배치 [열, 행] — 한강 위 0~2행, 아래 3~4행
const POS: Record<string, [number, number]> = {
  은평구: [1, 0], 강북구: [3, 0], 도봉구: [4, 0], 노원구: [5, 0],
  서대문구: [1, 1], 종로구: [2, 1], 성북구: [3, 1], 동대문구: [4, 1], 중랑구: [5, 1],
  강서구: [0, 2], 마포구: [1, 2], 중구: [2, 2], 용산구: [3, 2], 성동구: [4, 2], 광진구: [5, 2], 강동구: [6, 2],
  양천구: [0, 3], 영등포구: [1, 3], 동작구: [2, 3], 서초구: [3, 3], 강남구: [4, 3], 송파구: [5, 3],
  구로구: [0, 4], 금천구: [1, 4], 관악구: [2, 4],
};

let cache: Promise<Seoul | null> | null = null;
export function loadSeoul(): Promise<Seoul | null> {
  cache ??= fetch("./data/seoul-housing.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<Seoul>) : null)).catch(() => null);
  return cache;
}

const NS = "http://www.w3.org/2000/svg";
const svgEl = (tag: string, attrs: Record<string, string | number>, text?: string) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (text != null) e.textContent = text;
  return e;
};
const short = (ko: string) => (ko === "중구" ? "중구" : ko.replace(/구$/, ""));
const ym = (m: string) => `${+m.slice(4)}월`;
const ymFull = (m: string) => `${m.slice(0, 4)}.${+m.slice(4)}`;
const sign = (v: number | null, d = 1) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`);
const arrow = (v: number | null, band: number) => (v == null || Math.abs(v) <= band ? "" : v > 0 ? "▲ " : "▼ ");
const won = (v: number | null, k: Kind) =>
  v == null ? "–" : k === "wolse" ? `${Math.round(v)}만 원` : v >= 10000 ? `${(v / 10000).toFixed(v >= 100000 ? 1 : 2)}억` : `${Math.round(v).toLocaleString()}만`;
/** 변화율 → 색 단계 (상승 빨강 / 하락 파랑, 보합 회색) */
function lvl(v: number | null, band: number): string {
  if (v == null) return "na";
  const a = Math.abs(v);
  if (a <= band) return "flat";
  const s = a < 2 ? 1 : a < 4 ? 2 : 3;
  return `${v > 0 ? "up" : "dn"}${s}`;
}

export function seoulView(h: H, d: Seoul): HTMLElement {
  let kind: Kind = "trade", cmp: Cmp = "chg3", pick: string | null = null;
  const band = d.flat_band ?? 0.5;
  const val = (g: Gu, k: Kind = kind) => g[k][cmp];
  const root = h("section", { class: "costs sh" });
  const recentTxt = `${ym(d.recent[0])}~${ym(d.recent[2])}`;
  const cmpTxt = () => (cmp === "chg3" ? `직전 3개월(${ym(d.prev[0])}~${ym(d.prev[2])})` : "1년 전 같은 3개월");   // 영어 사전에 '… 대비' 꼴로 들어 있음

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

  // ① 세 가지 한눈에: 상승·보합·하락 구 수 (막대 길이 = 구 수)
  const counts = (k: Kind) => {
    const c = { up: 0, flat: 0, down: 0, na: 0 };
    for (const g of d.gu) {
      const v = val(g, k);
      if (v == null) c.na++; else if (v > band) c.up++; else if (v < -band) c.down++; else c.flat++;
    }
    return c;
  };
  const countRow = () => h("div", { class: "sh-counts" }, ...(["trade", "jeonse", "wolse"] as Kind[]).map((k) => {
    const c = counts(k), tot = Math.max(1, c.up + c.flat + c.down + c.na);
    const w = (n: number) => `width:${(n / tot) * 100}%`;
    const btn = h("button", { type: "button", class: `sh-count${k === kind ? " on" : ""}`, "aria-pressed": String(k === kind) },
      h("b", {}, KIND_LABEL[k]),
      h("span", { class: "sh-cnt" }, h("span", { class: "hz-chg up" }, `▲${c.up}`), " ", h("span", { class: "hz-chg flat" }, `–${c.flat}`), " ", h("span", { class: "hz-chg dn" }, `▼${c.down}`)),
      h("span", { class: "sh-stack", role: "img", "aria-label": `${KIND_LABEL[k]} 상승 ${c.up}, 보합 ${c.flat}, 하락 ${c.down}${c.na ? `, 판정 없음 ${c.na}` : ""}개 구` },
        h("i", { class: "up", style: w(c.up) }), h("i", { class: "flat", style: w(c.flat) }), h("i", { class: "dn", style: w(c.down) }), h("i", { class: "na", style: w(c.na) })));
    btn.addEventListener("click", () => { kind = k; draw(); });
    return btn;
  }));

  // ② 서울 지도 타일
  const tileMap = () => {
    const grid = h("div", { class: "sh-map", role: "group", "aria-label": `서울 구별 ${KIND_LABEL[kind]} 변화 지도` });
    for (const g of d.gu) {
      const [c, r] = POS[g.ko] ?? [0, 0], v = val(g);
      const t = h("button", { type: "button", class: `sh-tile ${lvl(v, band)}${pick === g.code ? " pick" : ""}`, style: `grid-column:${c + 1};grid-row:${r + 1}`,
        "aria-label": `${g.ko} ${KIND_LABEL[kind]} ${sign(v)}`, title: `${g.ko} ${KIND_LABEL[kind]} ${sign(v)} · ${won(g[kind].now, kind)}` },
        h("span", { class: "n" }, short(g.ko)), h("span", { class: "v" }, v == null ? "–" : `${arrow(v, band)}${sign(v)}`));
      t.addEventListener("click", () => { pick = pick === g.code ? null : g.code; draw(); });
      grid.append(t);
    }
    // 한강
    grid.append(h("i", { class: "sh-river", "aria-hidden": "true" }));
    return grid;
  };
  const legend = () => h("p", { class: "bh-legend sh-leg" },
    ...[["dn3", "−4%↓"], ["dn2", "−2~4"], ["dn1", "−0.5~2"], ["flat", "보합"], ["up1", "+0.5~2"], ["up2", "+2~4"], ["up3", "+4%↑"], ["na", "거래 적음"]]
      .map(([c, l]) => h("span", {}, h("i", { class: `bh-key sh-k ${c}` }), ` ${l} `)));

  // ③ 선택한 구 자세히
  const detail = () => {
    const g = d.gu.find((x) => x.code === pick);
    if (!g) return h("p", { class: "board-note" }, "👆 구를 누르면 매매·전세·월세 15개월 흐름이 나와요.");
    return h("div", { class: "sh-detail" }, h("h4", {}, `📍 ${g.ko}`),
      h("div", { class: "sh-dgrid" }, ...(["trade", "jeonse", "wolse"] as Kind[]).map((k) => {
        const t = g[k], vals = t.series.map(([, v]) => v).filter((v): v is number => v != null);
        return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, `${KIND_LABEL[k]} · ${TILE_UNIT[k]}`),
          h("b", { class: "hz-tv" }, won(t.now, k)),
          h("span", { class: "hz-ts" }, "직전 3개월 ", h("span", { class: `hz-chg ${lvl(t.chg3, band).replace(/\d/, "")}` }, `${arrow(t.chg3, band)}${sign(t.chg3)}`),
            " · ", "1년", " ", h("span", { class: `hz-chg ${lvl(t.yoy, band).replace(/\d/, "")}` }, `${arrow(t.yoy, band)}${sign(t.yoy)}`)),
          vals.length > 2 ? (sparkline(vals, { w: 140, h: 30, label: `${g.ko} ${KIND_LABEL[k]} 15개월` }) as unknown as Node) : null,
          h("span", { class: "hz-tn" }, `최근 3개월 거래 ${t.n3}건`));
      })));
  };

  // ④ 매매 × 전세 사분면
  const quad = () => {
    const pts = d.gu.map((g) => ({ g, x: val(g, "trade"), y: val(g, "jeonse") })).filter((p): p is { g: Gu; x: number; y: number } => p.x != null && p.y != null);
    if (pts.length < 5) return null;
    const W = 340, Hh = 260, L = 34, R = 12, T = 14, B = 30;
    const m = Math.max(1, ...pts.flatMap((p) => [Math.abs(p.x), Math.abs(p.y)])) * 1.15;
    const X = (v: number) => L + ((v + m) / (2 * m)) * (W - L - R), Y = (v: number) => T + ((m - v) / (2 * m)) * (Hh - T - B);
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "sh-quad", role: "img", "aria-label": `구별 매매 변화(가로)와 전세 변화(세로), ${cmpTxt()} 대비` });
    svg.append(svgEl("rect", { x: X(0), y: T, width: X(m) - X(0), height: Y(0) - T, class: "q both-up" }),
      svgEl("rect", { x: L, y: Y(0), width: X(0) - L, height: Hh - B - Y(0), class: "q both-dn" }),
      svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), class: "ax0" }), svgEl("line", { x1: X(0), x2: X(0), y1: T, y2: Hh - B, class: "ax0" }),
      svgEl("text", { x: W - R - 2, y: T + 11, "text-anchor": "end", class: "ql up" }, "매매↑ 전세↑"),
      svgEl("text", { x: L + 2, y: T + 11, class: "ql" }, "매매↓ 전세↑"),
      svgEl("text", { x: W - R - 2, y: Hh - B - 5, "text-anchor": "end", class: "ql" }, "매매↑ 전세↓"),
      svgEl("text", { x: L + 2, y: Hh - B - 5, class: "ql dn" }, "매매↓ 전세↓"),
      svgEl("text", { x: (L + W - R) / 2, y: Hh - 6, "text-anchor": "middle", class: "axl" }, `매매 변화 → (${sign(-m, 0)} ~ ${sign(m, 0)})`),
      svgEl("text", { x: 10, y: (T + Hh - B) / 2, "text-anchor": "middle", class: "axl", transform: `rotate(-90 10 ${(T + Hh - B) / 2})` }, "전세 변화 →"));
    // 이름 겹침을 줄이려고 위에서부터 차례로, 가까우면 이름 생략 (점과 툴팁은 유지)
    // 네 모서리 안내 글씨 자리도 비워 둠 (x1, y1, x2, y2)
    const cw = 64;
    const placed: [number, number, number, number][] = [
      [W - R - 2 - cw, T, W - R, T + 14], [L, T, L + 2 + cw, T + 14],
      [W - R - 2 - cw, Hh - B - 17, W - R, Hh - B], [L, Hh - B - 17, L + 2 + cw, Hh - B]];
    for (const p of pts.sort((a, b) => Math.abs(b.x) + Math.abs(b.y) - Math.abs(a.x) - Math.abs(a.y))) {
      const cx = X(p.x), cy = Y(p.y);
      const c = svgEl("circle", { cx, cy, r: pick === p.g.code ? 6 : 4.5, class: `dot ${p.x > band && p.y > band ? "up" : p.x < -band && p.y < -band ? "dn" : "mix"}${pick === p.g.code ? " pick" : ""}` });
      c.append(svgEl("title", {}, `${p.g.ko} 매매 ${sign(p.x)} · 전세 ${sign(p.y)}`));
      c.addEventListener("click", () => { pick = p.g.code; draw(); });
      svg.append(c);
      const bx: [number, number, number, number] = [cx + 5, cy - 15, cx + 7 + short(p.g.ko).length * 10, cy - 2];
      if (!placed.some(([x1, y1, x2, y2]) => bx[0] < x2 && bx[2] > x1 && bx[1] < y2 && bx[3] > y1)) {
        placed.push(bx);
        svg.append(svgEl("text", { x: cx + 6, y: cy - 5, class: "dl" }, short(p.g.ko)));
      }
    }
    return h("figure", { class: "hz-fig" }, h("h3", { class: "hz-h3" }, `🧭 매매와 전세가 같은 방향인가 (${cmpTxt()} 대비)`), svg as unknown as Node,
      h("p", { class: "board-note" }, "오른쪽 위(빨강 바탕)는 매매·전세가 함께 오르는 구, 왼쪽 아래(파랑 바탕)는 함께 내리는 구예요. 전세만 오르면 매매가 대비 전세 비율이 높아지는 쪽이에요. 점을 누르면 그 구를 자세히 봐요."));
  };

  // ⑤ 순위 막대 (0 기준 좌우) + 15개월 작은 그래프
  const bars = () => {
    const rows = d.gu.map((g) => ({ g, v: val(g) })).sort((a, b) => (b.v ?? -1e9) - (a.v ?? -1e9));
    const m = Math.max(1, ...rows.map((r) => Math.abs(r.v ?? 0)));
    return h("div", { class: "sh-bars", role: "list", "aria-label": `구별 ${KIND_LABEL[kind]} 변화 순위` }, ...rows.map(({ g, v }) => {
      const vals = g[kind].series.map(([, x]) => x).filter((x): x is number => x != null);
      const half = v == null ? 0 : (Math.abs(v) / m) * 50;
      const row = h("button", { type: "button", role: "listitem", class: `sh-row${pick === g.code ? " pick" : ""}` },
        h("span", { class: "sh-rn" }, short(g.ko)),
        h("span", { class: "sh-rb" }, h("i", { class: `b ${lvl(v, band).replace(/\d/, "")}`, style: v == null ? "width:0" : v >= 0 ? `left:50%;width:${half}%` : `left:${50 - half}%;width:${half}%` })),
        h("span", { class: `sh-rv hz-chg ${lvl(v, band).replace(/\d/, "")}` }, v == null ? "–" : `${arrow(v, band)}${sign(v)}`),
        h("span", { class: "sh-rp" }, won(g[kind].now, kind)),
        h("span", { class: "sh-rs" }, vals.length > 2 ? (sparkline(vals, { w: 64, h: 20, label: `${g.ko} 15개월` }) as unknown as Node) : null));
      row.addEventListener("click", () => { pick = g.code; draw(); root.scrollIntoView({ behavior: "smooth", block: "start" }); });
      return row;
    }));
  };

  function draw(): void {
    seg(kindSeg, [["trade", "🏠 매매"], ["jeonse", "🔑 전세"], ["wolse", "💵 월세"]], () => kind, (k) => (kind = k as Kind));
    seg(cmpSeg, [["chg3", `직전 3개월 대비`], ["yoy", "1년 전 대비"]], () => cmp, (k) => (cmp = k as Cmp));
    const c = counts(kind);
    body.replaceChildren(
      countRow(),
      h("p", { class: "sh-sum" }, `${KIND_LABEL[kind]} — ${recentTxt} 거래, ${cmpTxt()} 대비`, " ",
        h("span", { class: "hz-chg up" }, `▲ 오른 구 ${c.up}`), " · ", h("span", { class: "hz-chg flat" }, `보합 ${c.flat}`), " · ",
        h("span", { class: "hz-chg dn" }, `▼ 내린 구 ${c.down}`), c.na ? ` · 거래 적어 판정 없음 ${c.na}` : ""),
      tileMap(), legend(), detail(),
      quad() ?? "",
      h("h3", { class: "hz-h3" }, `📊 구별 ${KIND_LABEL[kind]} 순위 (${cmpTxt()} 대비 · 지금 ${KIND_UNIT[kind]} · 15개월 흐름)`), bars());
  }
  draw();

  root.append(
    h("div", { class: "board-head" }, h("h2", {}, "🏙 서울 25개 구 아파트 — 오르나 내리나"), h("span", { class: "board-meta" }, `실거래 ${ymFull(d.recent[0])}~${ymFull(d.recent[2])}`)),
    h("div", { class: "sh-ctl" }, kindSeg, cmpSeg), body,
    h("ul", { class: "hz-notes" },
      h("li", {}, `값은 그 구에서 그 기간에 신고된 아파트 거래를 전용 84㎡로 환산한 중간값이에요(월세는 보증금 크기와 상관없이 월세 금액만). 3개월 거래가 ${d.min_n}건 미만이면 판정하지 않아요.`),
      h("li", {}, `±${band}% 안은 보합으로 봐요. 실거래는 어떤 단지가 거래됐는지에 따라 흔들리니, 한두 달보다 3개월 묶음과 1년 비교를 같이 보세요.`),
      h("li", {}, `${ym(d.provisional)} 숫자는 잠정이에요 — 계약 후 30일 안에 신고하면 되니 아직 늘어나는 중이에요.`)),
    h("p", { class: "board-note" }, `갱신 ${d.updated.slice(0, 10)} · `, ...d.sources.flatMap((s, i) => [i ? " · " : "", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, `${s.label} ↗`)])));
  return root;
}
