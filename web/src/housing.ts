// 부동산 시장판: 뉴질랜드·오클랜드 집값·렌트, 호주와의 동조 (자료: housing.json, scripts/housing.py)
import { sparkline } from "./home";

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

interface Rate { value: number; month: string; year_ago?: number | null; changed?: string; previous?: number }
interface Index { quarter: string; peak_quarter: string; from_peak: number | null; yoy: number | null; yoy_real: number | null; real_from_peak: number | null; hist: [string, number][] }
interface Val { q: string; v: number; hist: [string, number][] }
interface Region { name: string; ko: string; month: string; median: number; yoy: number | null; lodged_yoy: number | null; hist: number[]; hist60?: [string, number][] }
interface City { name: string; ko: string; house: number; house_qoq: number | null; house_yoy: number | null; unit: number | null; unit_yoy: number | null; hist: number[] }
export interface Housing {
  updated: string;
  nz?: { index?: Index; valuation?: { income?: Val; rent?: Val };
    qv?: { month?: string; avg?: number; chg3m?: number; summary?: string; report_url?: string; url: string;
      auckland?: { chg_q?: number; avg?: number; period?: string; ytd?: number; y12?: number; from_peak?: number } } };
  au?: { index?: Index; valuation?: { income?: Val; rent?: Val };
    abs?: { period?: string; quarter?: string; mean_price?: number; mean_change?: number; cities?: City[]; url: string } };
  sync: { basis: string; corr_5y: number | null; corr_10y: number | null; corr_all: number | null; corr_10y_real: number | null;
    lag_q: number; lag_corr: number | null; label: string; series: { q: string; nz: number; au: number }[];
    rolling_5y: { q: string; c: number }[]; latest?: { q: string; nz: number; au: number; gap: number } };
  rates?: { nz: Rate | null; au: Rate | null; series: { m: string; nz: number; au: number | null }[] };
  rent?: { month: string; regions: Region[]; url: string };
  notes: string[]; sources: { label: string; url: string }[]; warnings: string[];
}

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
const money = (v: number | null | undefined) => (v == null ? "–" : v >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : `$${Math.round(v / 1000)}k`);
const qLabel = (q: string) => q.replace(/^(\d{4})-Q(\d)$/, "$1년 $2분기");
const ext = (h: H, href: string, label: string) => h("a", { href, target: "_blank", rel: "noopener noreferrer" }, label);

interface Line { key: string; name: string; cls: string; pts: (number | null)[] }
/** 같은 단위의 선 1~2개 (축 하나). 가로축 라벨은 연도, 0 또는 기준선, 끝 라벨, 마우스를 올리면 그 시점 값. */
function lineChart(h: H, x: string[], lines: Line[], o: { label: string; unit: string; ref?: number; refLabel?: string; fmt?: (v: number) => string; minY?: number; maxY?: number }): HTMLElement {
  // 화면 폭에 맞춰 그려서 휴대폰에서도 글자가 줄어들지 않게
  const W = Math.round(Math.min(640, Math.max(300, (document.querySelector("main")?.clientWidth ?? innerWidth) - 40)));
  const Hh = W < 480 ? 200 : 220, L = 36, R = 58, T = 12, B = 24;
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
    const t = svgEl("text", { x: L - 6, y: Y(v) + 4, class: "hz-tick", "text-anchor": "end" }); t.textContent = `${+v.toFixed(2)}`; svg.append(t);
  }
  if (o.ref != null) {
    svg.append(svgEl("line", { x1: L, x2: W - R, y1: Y(o.ref), y2: Y(o.ref), class: "hz-ref" }));
    if (o.refLabel) { const t = svgEl("text", { x: L + 4, y: Y(o.ref) - 4, class: "hz-tick" }); t.textContent = o.refLabel; svg.append(t); }
  }
  let lastYear = "";
  x.forEach((q, i) => {
    const y = q.slice(0, 4);
    if (y !== lastYear && +y % 5 === 0 && /(-Q1|-01)$/.test(q)) {
      const t = svgEl("text", { x: X(i), y: Hh - 6, class: "hz-tick", "text-anchor": "middle" }); t.textContent = y; svg.append(t);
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
      ends.push({ y: Y(li[0]!), text: fmt(li[0]!), cls: l.cls });   // 이름은 범례에, 끝에는 값만
    }
  }
  // 끝 라벨 겹치지 않게
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;
  for (const e of ends) { const t = svgEl("text", { x: W - R + 8, y: e.y + 4, class: "hz-end" }); t.textContent = e.text; svg.append(t); }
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
    tip.replaceChildren(h("b", {}, qLabel(x[i])), ...lines.map((l) => h("span", {}, h("i", { class: `hz-key ${l.cls}` }), l.name, ` ${l.pts[i] == null ? "–" : fmt(l.pts[i]!)}`)));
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

function tile(h: H, label: string, value: string, sub: string, note?: string): HTMLElement {
  return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, label), h("b", { class: "hz-tv" }, value), h("span", { class: "hz-ts" }, sub), note ? h("span", { class: "hz-tn" }, note) : null);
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

/** 오클랜드 '부동산' 칩 위 요약 카드 */
export function housingSummary(h: H, d: Housing, onMore: () => void): HTMLElement {
  const qv = d.nz?.qv, akl = qv?.auckland, rentA = d.rent?.regions.find((r) => r.name === "Auckland Region");
  const tiles = [
    akl?.avg ? tile(h, "오클랜드 평균 집값 (QV)", money(akl.avg), `${akl.period ? "최근 3개월" : "분기"} ${arrow(akl.chg_q)}${sign(akl.chg_q)}`, akl.from_peak != null ? `2021년 고점보다 약 ${Math.abs(akl.from_peak)}% 낮음` : undefined) : null,
    rentA ? tile(h, `오클랜드 주간 렌트 (${+rentA.month.slice(5)}월 신규)`, `$${rentA.median}`, `1년 전보다 ${arrow(rentA.yoy)}${sign(rentA.yoy)}`) : null,
    d.sync.latest ? tile(h, "호주와 동조 (최근 5년)", d.sync.label, `지금은 뉴질랜드 ${sign(d.sync.latest.nz)} · 호주 ${sign(d.sync.latest.au)}`, `1년 변화율 기준, ${qLabel(d.sync.latest.q)}`) : null,
  ].filter(Boolean) as HTMLElement[];
  const more = h("button", { type: "button", class: "hz-more" }, "집값·렌트·호주 비교 전체 보기 →");
  more.addEventListener("click", onMore);
  return h("section", { class: "costs hz-sum", "aria-labelledby": "hz-sum-t" },
    h("div", { class: "board-head" }, h("h2", { id: "hz-sum-t" }, "🏠 부동산 시장 한눈에"), h("span", { class: "board-meta" }, qv?.month ? `QV ${qv.month}` : "")),
    h("div", { class: "hz-tiles" }, ...tiles), more);
}

/** 뉴질랜드 탭 '집값·호주' 칩 전체 화면 */
export function housingView(h: H, d: Housing): HTMLElement {
  const root = h("div", { class: "hz" });
  const qv = d.nz?.qv, akl = qv?.auckland, nzI = d.nz?.index, auI = d.au?.index;
  const rentA = d.rent?.regions.find((r) => r.name === "Auckland Region");
  const ocr = d.rates?.nz, rba = d.rates?.au;

  // ① 시장 온도
  const tiles = [
    qv?.avg != null ? tile(h, `뉴질랜드 평균 집값 (QV ${qv.month ?? ""})`, money(qv.avg), `3개월 ${arrow(qv.chg3m)}${sign(qv.chg3m)}`,
      nzI ? `지수 고점(${qLabel(nzI.peak_quarter)})보다 ${sign(nzI.from_peak)}, 물가 반영 ${sign(nzI.real_from_peak)}` : undefined) : null,
    akl?.avg != null ? tile(h, "오클랜드 평균 집값 (QV)", money(akl.avg), `최근 3개월 ${arrow(akl.chg_q)}${sign(akl.chg_q)}${akl.ytd != null ? ` · 올해 ${sign(akl.ytd)}` : ""}`,
      akl.from_peak != null ? `2021년 고점보다 약 ${Math.abs(akl.from_peak)}% 낮음 (QV 감정평가사)` : undefined) : null,
    rentA ? tile(h, `오클랜드 주간 렌트 (${+rentA.month.slice(5)}월 신규 계약)`, `$${rentA.median}`, `1년 전보다 ${arrow(rentA.yoy)}${sign(rentA.yoy)}`,
      rentA.lodged_yoy != null ? `새 임대차 건수 ${sign(rentA.lodged_yoy)} (최근 3개월, 1년 전 대비)` : undefined) : null,
    ocr ? tile(h, "기준금리 OCR", `${ocr.value.toFixed(2)}%`, ocr.previous != null && ocr.changed ? `${+ocr.changed.slice(5)}월 ${ocr.value > ocr.previous ? "인상" : "인하"} · 이전 ${ocr.previous.toFixed(2)}%` : "",
      rba ? `호주 ${rba.value.toFixed(2)}% · 차이 ${(rba.value - ocr.value).toFixed(2)}%p` : undefined) : null,
  ].filter(Boolean) as HTMLElement[];
  root.append(h("section", { class: "costs" },
    h("div", { class: "board-head" }, h("h2", {}, "🌡 지금 시장 온도"), h("span", { class: "board-meta" }, `${d.updated.slice(0, 10)} 갱신`)),
    h("div", { class: "hz-tiles hz-4" }, ...tiles),
    qv?.summary ? h("p", { class: "board-note" }, "QV 요약(원문): ", qv.summary, " ", qv.report_url ? ext(h, qv.report_url, "월간 보고서 ↗") : null) : null));

  // ② 호주와의 동조
  const s = d.sync;
  if (s.series?.length) {
    const box = h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "🇦🇺 호주와 얼마나 같이 움직이나"), h("span", { class: "board-meta" }, s.basis)));
    const stats = h("div", { class: "hz-tiles hz-4" },
      tile(h, "최근 5년 동조", s.corr_5y != null ? s.corr_5y.toFixed(2) : "–", s.label, "1 = 완전히 같이, 0 = 무관, −1 = 반대"),
      tile(h, "최근 10년 동조", s.corr_10y != null ? s.corr_10y.toFixed(2) : "–", s.corr_10y_real != null ? `물가 반영 기준 ${s.corr_10y_real.toFixed(2)}` : ""),
      tile(h, "앞뒤 관계 (10년)", s.lag_q === 0 ? "동시" : s.lag_q > 0 ? `호주 ${s.lag_q}분기 앞` : `뉴질랜드 ${-s.lag_q}분기 앞`, lagText(s)),
      s.latest ? tile(h, `지금 (${qLabel(s.latest.q)})`, `${s.latest.gap > 0 ? "+" : ""}${s.latest.gap.toFixed(1)}%p`, `뉴질랜드 ${sign(s.latest.nz)} vs 호주 ${sign(s.latest.au)}`,
        Math.abs(s.latest.gap) >= 5 ? "평소보다 크게 벌어짐" : "비슷한 흐름") : tile(h, "지금", "–", ""));
    let mode: "yoy" | "idx" = "yoy";
    const slot = h("div", {});
    const seg = h("div", { class: "chips", role: "group", "aria-label": "그래프 종류" });
    const draw = () => {
      if (mode === "yoy") {
        slot.replaceChildren(lineChart(h, s.series.map((p) => p.q), [
          { key: "nz", name: "뉴질랜드", cls: "s-nz", pts: s.series.map((p) => p.nz) },
          { key: "au", name: "호주", cls: "s-au", pts: s.series.map((p) => p.au) }],
        { label: "뉴질랜드와 호주 집값 1년 변화율", unit: "%", ref: 0, fmt: (v) => sign(v) }));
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
    box.append(stats, seg, slot);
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
      h("div", { class: "board-head" }, h("h2", {}, "🏦 기준금리: 뉴질랜드 OCR vs 호주"), h("span", { class: "board-meta" }, `${r[r.length - 1].m} 월말, BIS`)),
      lineChart(h, r.map((p) => p.m), [
        { key: "nz", name: "뉴질랜드", cls: "s-nz", pts: r.map((p) => p.nz) },
        { key: "au", name: "호주", cls: "s-au", pts: r.map((p) => p.au) }], { label: "기준금리 추이", unit: "%", fmt: (v) => `${v.toFixed(2)}%` }),
      h("p", { class: "board-note" }, "모기지 고정금리는 기준금리 예상에 따라 먼저 움직여요. 금리가 오르는 구간에는 보통 집값이 약해져요.")));
  }

  // ④ 지역 렌트
  if (d.rent?.regions?.length) {
    const rows = d.rent.regions.map((r) => h("tr", {},
      h("th", { scope: "row" }, r.ko),
      h("td", { class: "num" }, `$${r.median}`),
      h("td", { class: "num" }, `${arrow(r.yoy)}${sign(r.yoy)}`),
      h("td", { class: "num hz-hide-s" }, sign(r.lodged_yoy, 0)),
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

  // ⑥ 호주 도시
  const ab = d.au?.abs;
  if (ab?.cities?.length) {
    root.append(h("section", { class: "costs" },
      h("div", { class: "board-head" }, h("h2", {}, "🏙 호주 주요 도시 집값"), h("span", { class: "board-meta" }, `${ab.quarter ? qLabel(ab.quarter) : ""} ABS`)),
      ab.mean_price ? h("p", { class: "hz-p" }, `호주 전체 주택 평균 ${money(ab.mean_price)} (직전 분기보다 ${ab.mean_change! > 0 ? "+" : "−"}$${Math.abs(Math.round(ab.mean_change! / 1000))}k)`) : null,
      h("div", { class: "hz-tablewrap" }, h("table", { class: "hz-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "도시"), h("th", { scope: "col", class: "num" }, "단독주택 중간값"), h("th", { scope: "col", class: "num" }, "분기"),
          h("th", { scope: "col", class: "num" }, "1년"), h("th", { scope: "col", class: "num hz-hide-s" }, "아파트 등 1년"))),
        h("tbody", {}, ...ab.cities.map((c) => h("tr", {}, h("th", { scope: "row" }, c.ko), h("td", { class: "num" }, money(c.house)),
          h("td", { class: "num" }, sign(c.house_qoq)), h("td", { class: "num" }, `${arrow(c.house_yoy)}${sign(c.house_yoy)}`), h("td", { class: "num hz-hide-s" }, sign(c.unit_yoy))))))),
      h("p", { class: "board-note" }, "거래된 집의 중간값이라 분기마다 어떤 집이 팔렸는지에 따라 흔들려요. 흐름은 1년 변화로 보세요. ", ext(h, ab.url, "ABS ↗"))));
  }

  root.append(h("section", { class: "costs" },
    h("h2", { class: "hz-h3" }, "읽는 법과 출처"),
    h("ul", { class: "hz-notes" }, ...d.notes.map((n) => h("li", {}, n))),
    h("p", { class: "board-note" }, ...d.sources.flatMap((x, i) => [i ? " · " : "", ext(h, x.url, x.label)])),
    d.warnings.length ? h("p", { class: "board-note" }, `이번 갱신에서 빠진 자료: ${d.warnings.join(", ")}`) : null));
  return root;
}
