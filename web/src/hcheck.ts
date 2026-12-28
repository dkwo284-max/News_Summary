// 매수 확인판: '집값 흐름 신호' 아래에 붙는 카드. 맨 위 '매수 온도'(0~100, 네 점수 평균)와 과거에 같은 온도였을 때의 1년 뒤 집값,
// 항목 일곱 가지(유리 · 엇갈림 · 불리), 온도·집값·거래·금리를 같은 달 축에 겹친 그래프, 금리 스트레스 테스트. 온도 계산과 시험은 scripts/housing_check.py
// 자료: housing-check.json. 계산에 넣는 대출·소득은 이 기기(localStorage)에만 저장한다.
import { svgEl, type H } from "./regionmap";
import { mAdd, mFull, store, T } from "./pricemap";

type Part = "rate" | "sales" | "price" | "value";
interface Say { n: number; med?: number; up?: number }
interface Test { n: number; from: string; all: Say; bins: Say[]; eras: Say[][] }
interface Area { p: (number | null)[]; s: (number | null)[]; yoy: number | null; lows: [string, string | null][]; t?: (number | null)[]; now?: Record<Part, number> | null; c3?: number | null; c12?: number | null; test?: Test | null }
interface Note { k: string; ko: string; en: string; v: string; ve: string; note: string; note_en: string; side: "buy" | "sell" | "mid"; until: string; url: string; src: string }
export interface CheckData {
  first: string; period: string; rm: [string, string]; areas: Record<string, Area>; rates: { r3?: (number | null)[]; swap2?: (number | null)[]; swap3?: (number | null)[] };
  tm?: string; gap?: { q: string; v: number } | null; breadth?: { now: number | null; n: number; up: number } | null; notes?: { checked: string; rows: Note[] };
  demand?: { mig: { m: string; now: number; ago: number } | null; lend: { m: string; yoy: number; inv: number } | null };
}
export interface Ocr { value: number; previous?: number | null; changed?: string | null; changed_on?: string | null }
let cache: Promise<CheckData | null> | null = null;
export const loadCheck = () => (cache ??= fetch("./data/housing-check.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<CheckData>) : null)).catch(() => null));

type St = "ok" | "mix" | "bad" | "na" | "ask";
const stWord = (s: St) => ({ ok: T("✓ 유리", "✓ In favour"), mix: T("△ 엇갈림", "△ Mixed"), bad: T("✕ 불리", "✕ Against"), na: T("– 자료 없음", "– No data"), ask: T("✎ 입력 필요", "✎ Enter yours") })[s];
const CUTS = [0, 35, 50, 65, 100];
const zone = (t: number) => (t < 35 ? 0 : t < 50 ? 1 : t < 65 ? 2 : 3);
const zoneName = (i: number) => [T("차가움", "Cold"), T("서늘함", "Cool"), T("따뜻함", "Warm"), T("뜨거움", "Hot")][i];
const pct = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}%`;
/** 이번 달의 온도 (자료가 모자란 곳은 null) */
const tempOf = (a?: Area): number | null => (a?.now && a.t?.length ? a.t[a.t.length - 1] : null);
const last = (a: (number | null)[]): number => { for (let i = a.length - 1; i >= 0; i--) if (a[i] != null) return i; return -1; };

/** 원리금 균등 월 상환액 */
const monthly = (loan: number, rate: number, years: number) => { const r = rate / 1200, n = years * 12; return r ? (loan * r) / (1 - (1 + r) ** -n) : loan / n; };
interface Stress { loan?: string; rate?: string; income?: string; years?: string }
const KEY = "hcheck:stress";
const loadStress = (): Stress => { try { return JSON.parse(store.get(KEY) || "{}") as Stress; } catch { return {}; } };

export function checkCard(h: H, d: CheckData, name: (k: string) => string, mortgage: number | null, start: string, ocr: Ocr | null = null): { el: HTMLElement; set: (k: string) => void } {
  const rmAll = (() => { const out = [d.rm[0]]; for (let i = 1; out[out.length - 1] < d.rm[1]; i++) out.push(mAdd(d.rm[0], i)); return out; })();
  const inp = loadStress();
  let pick = d.areas[start] ? start : "nz";

  // ── 스트레스 테스트 ──
  const stress = (): { st: St; rows: [string, number, number][] } => {
    const loan = Number(inp.loan), income = Number(inp.income), rate = Number(inp.rate) || mortgage || 0, years = Number(inp.years) || 30;
    if (!(loan > 0 && income > 0 && rate > 0)) return { st: "ask", rows: [] };
    const rows = ([0, 1.5, 2] as const).map((up) => { const m = monthly(loan, rate + up, years); return [up ? `+${up.toFixed(1)}%p (${(rate + up).toFixed(2)}%)` : T(`지금 ${rate.toFixed(2)}%`, `Now ${rate.toFixed(2)}%`), m, (m / income) * 100] as [string, number, number]; });
    return { st: Math.round(rows[2][2]) <= 40 ? "ok" : Math.round(rows[1][2]) <= 40 ? "mix" : "bad", rows };
  };

  // ── 온도계 ──
  const thermo = (): HTMLElement => {
    const a = d.areas[pick], t = tempOf(a);
    if (t == null) return h("p", { class: "hk-verdict" }, T("거래가 적은 곳이라 온도를 계산하지 않아요. 위에서 전국이나 오클랜드 전체를 골라 보세요.", "Too few sales here for a temperature. Pick New Zealand or all of Auckland above."));
    const z = zone(t), on = t >= 50, own = a.test, ts = own ?? d.areas.nz?.test, b = ts?.bins[z];
    const bins = ts ? h("div", { class: "hk-bins", role: "list" }, ...ts.bins.map((x, i) => h("div", { class: `hk-bin z${i}${i === z ? " on" : ""}`, role: "listitem", ...(i === z ? { "aria-current": "true" } : {}) },
      h("span", {}, zoneName(i)), h("b", {}, x.n ? pct(x.med!) : "–"), h("small", {}, x.n ? T(`오른 때 ${x.up}%`, `${x.up}% rose`) : T("없음", "none"))))) : null;
    const [cold, hot] = ts?.eras[1] ?? [];
    return h("div", { class: "hk-temp" },
      h("div", { class: "hk-top" }, h("span", { class: `hk-deg z${z}` }, `${t}°`), h("p", { class: "hk-verdict" }, h("b", {}, on ? T("매수 온도예요", "Buying weather") : T("아직 매수 온도가 아니에요", "Not buying weather yet")), h("br", {}), on ? T(`${zoneName(z)} · 기준 50°를 넘었어요`, `${zoneName(z)}, above the 50° line`) : T(`${zoneName(z)} · 기준 50°까지 ${50 - t}° 남았어요`, `${zoneName(z)}, ${50 - t}° below the 50° line`))),
      h("div", { class: "hk-tube", role: "img", "aria-label": T(`매수 온도 ${t}도 (0~100, 기준 50)`, `Buying temperature ${t} (0 to 100, line at 50)`) },
        ...CUTS.slice(0, 4).map((c, i) => h("i", { class: `z${i}${i > z ? " off" : ""}`, style: `left:${c}%;width:${CUTS[i + 1] - c}%` })), h("em", { style: "left:50%" }), h("strong", { style: `left:${t}%` })),
      h("div", { class: "hk-scale", "aria-hidden": "true" }, ...CUTS.slice(0, 4).map((c, i) => h("span", { style: `width:${CUTS[i + 1] - c}%` }, zoneName(i)))),
      b?.n ? h("p", { class: "hk-say" }, T(`과거에 ‘${zoneName(z)}’이던 달에는 1년 뒤 집값이 중간값 ${pct(b.med!)}, 오른 때가 ${b.up}%였어요(평소 ${pct(ts!.all.med!)}, ${ts!.all.up}%).`, `In past “${zoneName(z)}” months, prices a year later were ${pct(b.med!)} at the median and up ${b.up}% of the time (usual: ${pct(ts!.all.med!)}, ${ts!.all.up}%).`)) : null,
      bins ? h("h3", { class: "hg-h" }, T("온도별 1년 뒤 집값 (중간값)", "Price change a year later, by temperature (median)")) : null, bins,
      ts ? h("p", { class: "hp-meta" }, T(`${mFull(ts.from)}부터 ${ts.n}개 달, ${own ? "이 지역" : "전국"} 자료예요. 이어진 달끼리 비슷해서 실제 사례 수는 훨씬 적어요.`, `${ts.n} months from ${mFull(ts.from)}, ${own ? "this area" : "national"} data. Neighbouring months overlap, so there are far fewer independent cases.`),
        cold?.n && hot?.n ? h("strong", {}, T(` 2019년부터는 50° 이상 ${pct(hot.med!)}, 50° 미만 ${pct(cold.med!)}로 ${Math.abs(hot.med! - cold.med!) < 2 ? "차이가 거의 없어서, 최근에는 잘 맞지 않았어요" : "갈렸어요"}.`, ` Since 2019: ${pct(hot.med!)} at 50° or above and ${pct(cold.med!)} below${Math.abs(hot.med! - cold.med!) < 2 ? ", almost no difference, so it has not worked well lately" : ""}.`)) : null) : null);
  };

  // ── 항목 ──
  type Item = { st: St; title: string; line: string; part?: Part; body: (Node | string | null)[] };
  const items = (): Item[] => {
    const a = d.areas[pick], swap = d.rates.swap2, r3 = d.rates.r3 ?? [], r = swap ?? r3, i = last(r), k = last(r3), now = a.now ?? null;
    const hi = Math.max(...r.slice(Math.max(0, i - 11), i + 1).filter((v): v is number => v != null)), drop = i < 0 ? 0 : hi - r[i]!;
    const month = new Date().toISOString().slice(0, 7), chg = ocr?.changed ?? "", recent = !!chg && mAdd(chg.replace("-", ""), 6) >= month.replace("-", "");
    const rising = ocr?.previous != null ? recent && ocr.value > ocr.previous : k >= 6 && r3[k]! > (r3[k - 6] ?? Infinity), fell = Math.round(drop * 100) >= 25;
    const sales: St = a.yoy == null ? "na" : a.yoy >= 10 ? "ok" : a.yoy > -10 ? "mix" : "bad", br = d.breadth, g = d.gap, dm = d.demand;
    const up3 = (a.c3 ?? 0) > 0, up12 = (a.c12 ?? 0) > 0, mig = dm?.mig, ln = dm?.lend, mUp = !!mig && mig.now > mig.ago, lUp = !!ln && ln.yoy > 0;
    const today = new Date().toISOString().slice(0, 10), rows = d.notes?.rows ?? [], buy = rows.filter((x) => x.side === "buy").length, sell = rows.filter((x) => x.side === "sell").length, old = rows.some((x) => x.until < today);
    const s = stress();
    return [
      { st: i < 0 ? "na" : fell && !rising ? "ok" : fell || !rising ? "mix" : "bad", title: T("금리", "Rates"), part: "rate",
        line: i < 0 ? "" : T(`시장금리는 ${fell ? "고점에서 내려옴" : "아직 고점 근처"}, 기준금리는 ${rising ? "오르는 중" : "안 오름"}`, `Market rates ${fell ? "off their peak" : "still near their peak"}; OCR ${rising ? "rising" : "not rising"}`),
        body: [i < 0 ? null : T(`${swap ? "2년 스왑금리" : "3개월 금리"} ${r[i]!.toFixed(2)}% (${mFull(rmAll[i])}), 최근 12개월 최고 ${hi.toFixed(2)}%.`, `${swap ? "2-year swap" : "3-month rate"}: ${r[i]!.toFixed(2)}% (${mFull(rmAll[i])}), 12-month high ${hi.toFixed(2)}%.`),
          ocr ? T(` 기준금리 ${ocr.value.toFixed(2)}%${ocr.previous != null ? ` (바뀌기 전 ${ocr.previous.toFixed(2)}%)` : ""}.`, ` OCR ${ocr.value.toFixed(2)}%${ocr.previous != null ? ` (previously ${ocr.previous.toFixed(2)}%)` : ""}.`) : null,
          h("br", {}), T("스왑이 최고에서 0.25%p 넘게 내리고, 최근 6개월 사이 기준금리 인상도 없어야 ‘유리’예요.", "“In favour” needs the swap at least 0.25 points below its high and no OCR rise in the past six months.")] },
      { st: sales, title: T("거래", "Sales"), part: "sales", line: a.yoy == null ? T("거래가 적어 견주지 않음", "Too few sales to compare") : T(`1년 전보다 ${pct(a.yoy)}`, `${pct(a.yoy)} on a year earlier`),
        body: [T(`최근 석 달 합계, ${mFull(d.period)}까지. +10% 이상이면 유리, −10% 이하면 불리예요.`, `Three-month total to ${mFull(d.period)}. In favour at +10% or more, against at −10% or less.`), h("br", {}), T("값이 안 오른 채 거래만 늘었던 때는 1년 뒤 오른 비율이 평소보다 낮았어요(60% · 평소 70%, 1981년부터).", "When sales rose while prices were flat or falling, prices were higher a year later less often than usual (60% vs 70%, since 1981).")] },
      { st: a.c3 == null || a.c12 == null ? "na" : up3 && up12 ? "ok" : up3 || up12 ? "mix" : "bad", title: T("집값 흐름", "Price trend"), part: "price",
        line: a.c3 == null || a.c12 == null ? "" : T(`석 달 ${pct(a.c3)}, 1년 ${pct(a.c12)}`, `${pct(a.c3)} in 3 months, ${pct(a.c12)} in a year`),
        body: [T(`정부 집값 지수, ${mFull(d.period)}까지.`, `Government house price index to ${mFull(d.period)}.`), br?.now != null ? T(` 시·군 가운데 석 달 전보다 오른 곳은 ${br.now}%예요.`, ` ${br.now}% of councils are up on three months earlier.`) : null,
          br?.n ? h("span", {}, h("br", {}), h("b", {}, T("가짜 반등 주의: ", "Beware false starts: ")), T(`전국 집값이 내리던 중 오른 시·군이 60%를 넘은 적이 ${br.n}번 있었는데, 1년 뒤 전국 집값이 오른 것은 ${br.up}번뿐이에요.`, `while national prices were falling, the share of rising councils passed 60% ${br.n} times; national prices were higher a year later only ${br.up} times.`)) : null] },
      { st: !g ? "na" : g.v <= -5 ? "ok" : g.v <= 10 ? "mix" : "bad", title: T("가격 수준", "Price level"), part: "value", line: !g ? "" : T(`소득 대비 집값이 10년 평균보다 ${Math.abs(g.v)}% ${g.v < 0 ? "낮음" : "높음"}`, `Price-to-income ${Math.abs(g.v)}% ${g.v < 0 ? "below" : "above"} its 10-year average`),
        body: [g ? T(`전국 값이에요(${g.q.slice(0, 4)}년 ${g.q.slice(-1)}분기, 여섯 달쯤 늦게 나와요). 싸다는 뜻이지 곧 오른다는 뜻은 아니에요.`, `National figure (${g.q.replace("-", " ")}, about six months behind). It means cheaper, not about to rise.`) : null] },
      { st: !mig || !ln ? "na" : mUp && lUp ? "ok" : mUp || lUp ? "mix" : "bad", title: T("수요", "Demand"), line: !mig || !ln ? "" : T(`순이민 ${mUp ? "늘고" : "줄고"}, 새 대출은 ${lUp ? "늘어남" : "줄어듦"}`, `Net migration ${mUp ? "up" : "down"}, new lending ${lUp ? "up" : "down"}`),
        body: [mig ? T(`순이민 12개월 합 ${mig.now.toLocaleString()}명 (${mFull(mig.m)}, 1년 전 ${mig.ago.toLocaleString()}명, 최근 값은 잠정치).`, `Net migration over 12 months: ${mig.now.toLocaleString()} (${mFull(mig.m)}; ${mig.ago.toLocaleString()} a year earlier; recent figures are provisional).`) : null, h("br", {}),
          ln ? T(`새 모기지 ${pct(ln.yoy)}, 투자자 대출 ${pct(ln.inv)} (${mFull(ln.m)}, 1년 전 대비).`, `New mortgages ${pct(ln.yoy)}, investor lending ${pct(ln.inv)} (${mFull(ln.m)}, on a year earlier).`) : null, h("br", {}), T("전국 값이고, 온도에는 넣지 않았어요.", "National figures, not part of the temperature.")] },
      { st: !rows.length ? "na" : old ? "mix" : buy === rows.length ? "ok" : sell === rows.length ? "bad" : "mix", title: T("깎을 여지", "Room to negotiate"), line: !rows.length ? "" : old ? T("지난 자료가 섞여 있어요", "Some figures are out of date") : T(`${rows.length}개 중 ${buy}개가 사는 쪽에 유리`, `${buy} of ${rows.length} favour buyers`),
        body: [h("ul", { class: "hk-notes" }, ...rows.map((x) => h("li", {}, h("b", {}, `${T(x.ko, x.en)} ${T(x.v, x.ve)}`), x.until < today ? T(" · 지난 자료", " (out of date)") : "", h("br", {}), T(x.note, x.note_en), " · ", h("a", { href: x.url, target: "_blank", rel: "noopener" }, x.src)))),
          T("발표를 보고 손으로 넣는 숫자예요. 과거 자료가 없어 온도에는 넣지 않았어요.", "Entered by hand from published reports; not in the temperature because there is no history to test."),
          h("br", {}), T("집을 보러 갈 때: 올라온 지 며칠인지, 호가를 내렸는지, 경매 유찰 뒤 ‘협상(By Negotiation)’으로 바뀌었는지 확인하세요. 호가 할인 폭은 공개 자료를 찾지 못했어요.", "At viewings, check days on the market, price drops, and whether it was passed in and relisted “by negotiation”. No public data found on vendor discounts.")] },
      { st: s.st, title: T("내 여력", "Your budget"), line: s.st === "ask" ? T("아래 계산기에 대출·소득 넣기", "Enter your loan and income below") : T(`+2.0%p 때 월 상환이 소득의 ${s.rows[2][2].toFixed(0)}%`, `At +2.0 points, ${s.rows[2][2].toFixed(0)}% of income`), body: [T("금리가 2.0%p 올라도 월 상환이 세후 소득의 40% 이하면 ‘유리’, 1.5%p까지만 버티면 ‘엇갈림’이에요. 온도에는 넣지 않아요.", "“In favour” if repayments stay at or under 40% of after-tax income at +2.0 points, “mixed” if only at +1.5. Not part of the temperature.")] },
    ].map((x) => ({ ...x, score: x.part && now ? now[x.part as Part] : null })) as Item[];
  };

  // ── 겹쳐 보기 ──
  const chart = (): HTMLElement => {
    const a = d.areas[pick], n = rmAll.length, wide = innerWidth >= 760, W = wide ? 640 : 344, L = 4, R = 34, B = 312, Y0 = 0, tt = a.t ?? [], X = (i: number) => L + (i * (W - L - R)) / (n - 1);
    const s = svgEl("svg", { class: "hk-ch", viewBox: `0 0 ${W} ${B + 16}`, role: "img", "aria-label": T(`${name(pick)} 매수 온도·집값·거래·금리`, `${name(pick)}: buying temperature, prices, sales and interest rates`) });
    const panel = (title: string, top: number, ht: number, series: [(number | null)[], string][], fmt: (v: number) => string, zero = false, max?: number) => {
      const vals = series.flatMap(([v]) => v.filter((x): x is number => x != null)), lo = zero ? 0 : Math.min(...vals), hi = max ?? Math.max(...vals);
      if (!vals.length) return;
      const Y = (v: number) => top + ht - ((v - lo) * ht) / (hi - lo || 1);
      s.append(svgEl("line", { x1: L, x2: W - R, y1: top + ht, y2: top + ht, class: "hk-g" }), svgEl("text", { x: L, y: top - 5, class: "hk-t" }, title));
      for (const [v, cls] of series) {
        let path = "", pen = false;
        v.forEach((x, i) => { if (x == null) { pen = false; return; } path += `${pen ? "L" : "M"}${X(i).toFixed(1)},${Y(x).toFixed(1)}`; pen = true; });
        s.append(svgEl("path", { d: path, class: `hk-l ${cls}` }));
      }
      const k = last(series[0][0]);
      if (k >= 0) s.append(svgEl("text", { x: X(k) + 3, y: Y(series[0][0][k]!) + 3, class: "hk-v" }, fmt(series[0][0][k]!)));
    };
    rmAll.forEach((m, i) => { if (m.endsWith("01") && +m.slice(0, 4) % 4 === 2) s.append(svgEl("line", { x1: X(i), x2: X(i), y1: Y0, y2: B, class: "hk-g" }), svgEl("text", { x: X(i), y: B + 12, class: "hk-x", "text-anchor": "middle" }, m.slice(0, 4))); });
    for (const [p, q] of a.lows) for (const [m, cls] of [[p, "price"], [q, "sales"]] as const) { const i = m ? rmAll.indexOf(m) : -1; if (i >= 0) s.append(svgEl("line", { x1: X(i), x2: X(i), y1: Y0, y2: B, class: `hk-low ${cls}` })); }
    if (tt.some((v) => v != null)) {
      s.append(svgEl("rect", { x: L, y: 16, width: W - L - R, height: 32, class: "hk-warm" }));
      panel(T("매수 온도 (칠한 곳 = 50° 이상)", "Buying temperature (shaded = 50° or above)"), 16, 64, [[tt, "temp"]], (v) => `${v}°`, true, 100);
    }
    panel(T("집값 (지금 = 100)", "Prices (now = 100)"), 100, 78, [[a.p, "price"]], (v) => v.toFixed(0));
    panel(T("거래 건수 (최근 석 달 합계)", "Sales (3-month total)"), 196, 48, [[a.s, "sales"]], (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)), true);
    const sw = d.rates.swap2;
    panel(sw ? T("금리: 2년 스왑(실선) · 3개월(점선)", "Rates: 2-year swap (solid), 3-month (dashed)") : T("3개월 금리", "3-month rate"), 262, 50, sw ? [[sw, "rate"], [d.rates.r3 ?? [], "rate2"]] : [[d.rates.r3 ?? [], "rate"]], (v) => `${v.toFixed(1)}%`, true);
    const cross = svgEl("line", { y1: Y0, y2: B, class: "hk-cross", visibility: "hidden" }), hit = svgEl("rect", { x: 0, y: 0, width: W, height: B + 16, fill: "transparent" });
    s.append(cross, hit);
    const read = h("p", { class: "hk-read hp-meta", "aria-live": "polite" }, T("그래프를 누르면 그 달의 값이 나와요.", "Tap the chart for a month’s values."));
    const show = (ev: Event) => {
      const r = s.getBoundingClientRect(), px = (((ev as PointerEvent).clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.round(((px - L) / (W - L - R)) * (n - 1))));
      cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
      const f = (v: number | null | undefined, fn: (x: number) => string) => (v == null ? T("아직 없음", "not out yet") : fn(v));
      read.textContent = `${mFull(rmAll[i])} · ${T("온도", "temperature")} ${f(tt[i], (v) => `${v}°`)} · ${T("집값", "price")} ${f(a.p[i], (v) => v.toFixed(1))} · ${T("거래", "sales")} ${f(a.s[i], (v) => v.toLocaleString())} · ${d.rates.swap2?.[i] != null ? T("2년 스왑", "2y swap") : T("3개월 금리", "3m rate")} ${f(d.rates.swap2?.[i] ?? d.rates.r3?.[i], (v) => `${v.toFixed(2)}%`)}`;
    };
    hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show);
    return h("div", { class: "hk-wrap" }, s as unknown as Node, read, h("p", { class: "hp-meta" }, h("i", { class: "hk-key price", "aria-hidden": "true" }), T("과거 집값 바닥 ", "Past price low "), h("i", { class: "hk-key sales", "aria-hidden": "true" }), T("그때의 거래 바닥 · 바닥은 지나고 나서야 알 수 있어요.", "Sales low of the same cycle. Lows are only known in hindsight.")));
  };

  const list = h("ol", { class: "hk-list" }), sum = h("div", { role: "status" }), both = h("p", { class: "hp-meta" }), chartBox = h("div", {}), where = h("span", { class: "board-meta" }), out = h("div", { class: "hk-out", "aria-live": "polite" });
  const drawItems = () => {
    const xs = items() as (Item & { score: number | null })[], open = new Set([...list.querySelectorAll("details[open]")].map((x) => x.getAttribute("data-k")));
    list.replaceChildren(...xs.map((x) => h("li", {}, h("details", { "data-k": x.title, ...(open.has(x.title) ? { open: "" } : {}) },
      h("summary", {}, h("span", { class: "hk-h" }, h("b", {}, x.title), h("span", { class: `hk-st ${x.st}` }, stWord(x.st))), h("span", { class: "hk-line" }, x.line),
        x.score == null ? null : h("span", { class: "hk-bar", role: "img", "aria-label": T(`온도 점수 ${x.score} (100 만점)`, `Temperature score ${x.score} of 100`) }, h("i", { class: `z${zone(x.score)}`, style: `width:${Math.max(2, x.score)}%` }), h("em", {})),
        x.score == null ? null : h("span", { class: "hk-sc" }, `${x.score}°`)),
      h("div", { class: "hk-b" }, ...x.body.filter((y): y is Node | string => y != null))))));
    const t = stress();
    out.replaceChildren(t.rows.length ? h("table", { class: "hp-tb" }, h("thead", {}, h("tr", {}, h("th", { scope: "col" }, T("금리", "Rate")), h("th", { scope: "col" }, T("월 상환", "Monthly")), h("th", { scope: "col" }, T("소득 대비", "Of income")))),
      h("tbody", {}, ...t.rows.map(([k, m, p]) => h("tr", {}, h("th", { scope: "row" }, k), h("td", {}, `$${Math.round(m).toLocaleString()}`), h("td", { class: Math.round(p) > 40 ? "hk-over" : "" }, `${p.toFixed(0)}%`))))) : "");
  };
  const field = (k: keyof Stress, label: string, ph: string) => {
    const i = h("input", { type: "number", min: "0", step: "any", inputmode: "decimal", id: `hk-${k}`, placeholder: ph, value: inp[k] ?? "" }) as HTMLInputElement;
    i.addEventListener("input", () => { inp[k] = i.value; store.set(KEY, JSON.stringify(inp)); drawItems(); });
    return h("label", { for: `hk-${k}` }, h("span", {}, label), i);
  };
  const form = h("div", { class: "hk-form" }, field("loan", T("대출 금액 ($)", "Loan ($)"), T("예: 600000", "e.g. 600000")), field("income", T("가구 세후 월소득 ($)", "Household after-tax income a month ($)"), T("예: 10000", "e.g. 10000")),
    field("rate", T("지금 모기지 금리 (%)", "Mortgage rate now (%)"), mortgage ? String(mortgage) : "5.5"), field("years", T("갚는 기간 (년)", "Term (years)"), "30"));
  const draw = () => { where.textContent = name(pick); chartBox.replaceChildren(chart()); sum.replaceChildren(thermo()); drawItems();
    const other = ["nz", "rg:auckland"].filter((k) => k !== pick && tempOf(d.areas[k]) != null);
    both.textContent = [T(`자료 기준 ${d.tm ? mFull(d.tm) : ""}`, `As of ${d.tm ? mFull(d.tm) : ""}`), ...other.map((k) => `${name(k)} ${tempOf(d.areas[k])}°`)].join(" · ");
  };
  const el = h("section", { class: "costs hp-card hg hk", "aria-labelledby": "hk-title" },
    h("div", { class: "board-head" }, h("h2", { id: "hk-title" }, T("🧭 매수 확인판", "🧭 Buying checklist")), where), sum, both,
    h("h3", { class: "hg-h" }, T("항목별로 보기", "Item by item")), h("p", { class: "hp-meta" }, T("막대가 있는 네 가지의 평균이 온도예요. 누르면 근거가 나와요.", "The temperature is the average of the four items with bars. Tap one for details.")), list,
    h("h3", { class: "hg-h" }, T("온도·집값·거래·금리를 겹쳐 보기", "Temperature, prices, sales and rates together")), chartBox,
    h("h3", { class: "hg-h" }, T("금리 스트레스 테스트", "Rate stress test")), form, out,
    h("p", { class: "hp-meta" }, T("넣은 값은 이 기기에만 저장돼요. 원리금 균등 상환으로 계산한 대략치이고, 보험·레이트(재산세)·관리비는 빠져 있어요.", "What you enter stays on this device. A rough principal-and-interest estimate; insurance, rates and upkeep are not included.")),
    h("p", { class: "board-note" }, T("온도는 과거 자료로 본 분위기이고, 집을 사고팔 때를 정해 주거나 투자를 권하는 것이 아니에요. 점수 눈금은 시험 전에 정한 어림값이에요.", "The temperature describes conditions based on past data. It does not tell you when to buy or sell and is not investment advice. The score scales are rough and were set before testing.")));
  draw();
  let wide = innerWidth >= 760;
  addEventListener("resize", () => { if (el.isConnected && wide !== (innerWidth >= 760)) { wide = !wide; chartBox.replaceChildren(chart()); } });
  return { el, set: (k: string) => { if (d.areas[k] && k !== pick) { pick = k; draw(); } } };
}

/** 부동산 칸 맨 위 '매수 온도' 한 줄: 전국·오클랜드 */
export function tempLine(h: H, d: CheckData, more: Node): HTMLElement | null {
  const a = tempOf(d.areas.nz), b = tempOf(d.areas["rg:auckland"]);
  if (a == null) return null;
  const chip = (t: number) => h("b", { class: `hk-chip z${zone(t)}` }, `${t}°`);
  return h("p", { class: "hz-p hg-line hk" }, T("🌡 매수 온도: ", "🌡 Buying temperature: "), T("전국 ", "NZ "), chip(a), b == null ? null : T(" · 오클랜드 ", " · Auckland "), b == null ? null : chip(b), " ",
    (Math.max(a, b ?? 0) < 50 ? T("아직 매수 온도가 아니에요 ", "not buying weather yet ") : Math.min(a, b ?? 100) >= 50 ? T("매수 온도예요 ", "buying weather ") : T("지역마다 달라요 ", "differs by area ")), more);
}
