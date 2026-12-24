// 서울 전체 주간 흐름 (최근 4주 보기 아래): 고정 기준 대비 수준 선 + 90% 띠, 잠정 주는 점선·빈 점, 아래에 주간 거래 수 띠, 표로 보기
// 문구는 영어 사전(i18n-dict.js)에 있는 꼴 그대로
import { md, sign, svgEl, type H } from "./regionmap";

/** 단기 보기 한 칸: 같은 단지·같은 면적형 기준 대비 m(%)과 90% 범위 lo~hi, 비교 단지 수 n, 그 기간 거래 수 c,
 *  sig(1 오름 / -1 내림 / 0 뚜렷하지 않음 / null 판정 없음), 단지별로 오른 곳 up · 비슷 same · 내린 곳 dn */
export interface QVal { m: number | null; lo: number | null; hi: number | null; n: number; c: number; sig: -1 | 0 | 1 | null; up?: number; same?: number; dn?: number }
export interface Week { s: string; e: string; prov: boolean }
export const qdir = (q?: QVal | null) => (!q || q.sig == null ? "na" : q.sig > 0 ? "up" : q.sig < 0 ? "dn" : "flat");
export const qrange = (q: QVal) => `90% 범위 ${sign(q.lo)}~${sign(q.hi)}`;
function niceStep(raw: number): number {
  const p = 10 ** Math.floor(Math.log10(raw || 1));
  const m = raw / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
}

export function weeklyLine(h: H, place: string, label: string, pts: QVal[], wk: Week[], wbase: string): HTMLElement | null {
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
    "aria-label": `${place} 전체 ${label} 주간 흐름, 같은 단지 ${wbase} 거래 대비. 최근 주 ${md(wk[last].s)}~${md(wk[last].e)} ${sign(lp.m)}${wk[last].prov ? " (잠정)" : ""}` });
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
    h("h3", { class: "hz-h3" }, `📈 ${place} 전체 ${label} 주간 흐름`, " ", h("small", { class: "muted" }, `(같은 단지·같은 면적형, ${wbase} 거래 대비)`)),
    h("div", { class: "hz-legend sh-wkl" }, h("span", {}, h("i", { class: "hz-key sh-kl" }), "기준 대비 변화"), h("span", {}, h("i", { class: "hz-key sh-kb" }), "90% 범위"),
      h("span", {}, h("i", { class: "hz-key sh-kp" }), "잠정(신고 중)")),
    h("div", { class: "hz-wrap" }, svg as unknown as Node, tip),
    h("p", { class: "board-note" }, `선은 주마다 그 주 거래를 같은 단지·같은 면적형의 ${wbase} 거래와 비교한 값이에요(단지별 변화의 20% 절사 평균). 회색 띠가 0을 걸치면 기준과 뚜렷하게 다르지 않아요. 아래 막대는 주마다 신고된 거래 수 — 최근 주가 짧은 건 아직 신고 중이라서예요.`),
    table);
}
