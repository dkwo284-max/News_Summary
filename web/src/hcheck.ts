// 매수 확인판: '집값 흐름 신호' 아래에 붙는 카드. 네 가지를 '충족 · 아직 · 자료 없음'으로 보여 주고(신호 규칙은 바꾸지 않음),
// 집값·거래·금리를 같은 달 축에 겹쳐 그리고, 금리가 더 올라도 버틸 수 있는지 계산한다. 자료: housing-check.json (scripts/housing_check.py)
// 계산에 넣는 대출·소득은 이 기기(localStorage)에만 저장한다.
import { svgEl, type H } from "./regionmap";
import { mAdd, mFull, store, T } from "./pricemap";

interface Area { p: (number | null)[]; s: (number | null)[]; yoy: number | null; lows: [string, string | null][] }
export interface CheckData { first: string; period: string; rm: [string, string]; areas: Record<string, Area>; rates: { r3?: (number | null)[]; swap2?: (number | null)[]; swap3?: (number | null)[] } }
let cache: Promise<CheckData | null> | null = null;
export const loadCheck = () => (cache ??= fetch("./data/housing-check.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<CheckData>) : null)).catch(() => null));

type St = "ok" | "tight" | "no" | "na";
const stWord = (s: St) => ({ ok: T("✓ 충족", "✓ Met"), tight: T("△ 빠듯", "△ Tight"), no: T("· 아직", "· Not yet"), na: T("– 자료 없음", "– No data") })[s];
const last = (a: (number | null)[]): number => { for (let i = a.length - 1; i >= 0; i--) if (a[i] != null) return i; return -1; };

/** 원리금 균등 월 상환액 */
const monthly = (loan: number, rate: number, years: number) => { const r = rate / 1200, n = years * 12; return r ? (loan * r) / (1 - (1 + r) ** -n) : loan / n; };
interface Stress { loan?: string; rate?: string; income?: string; years?: string }
const KEY = "hcheck:stress";
const loadStress = (): Stress => { try { return JSON.parse(store.get(KEY) || "{}") as Stress; } catch { return {}; } };

export function checkCard(h: H, d: CheckData, name: (k: string) => string, mortgage: number | null, start: string): { el: HTMLElement; set: (k: string) => void } {
  const rmAll = (() => { const out = [d.rm[0]]; for (let i = 1; out[out.length - 1] < d.rm[1]; i++) out.push(mAdd(d.rm[0], i)); return out; })();
  const inp = loadStress();
  let pick = d.areas[start] ? start : "nz";

  // ── 스트레스 테스트 ──
  const stress = (): { st: St; rows: [string, number, number][] } => {
    const loan = Number(inp.loan), income = Number(inp.income), rate = Number(inp.rate) || mortgage || 0, years = Number(inp.years) || 30;
    if (!(loan > 0 && income > 0 && rate > 0)) return { st: "na", rows: [] };
    const rows = ([0, 1.5, 2] as const).map((up) => { const m = monthly(loan, rate + up, years); return [up ? `+${up.toFixed(1)}%p (${(rate + up).toFixed(2)}%)` : T(`지금 ${rate.toFixed(2)}%`, `Now ${rate.toFixed(2)}%`), m, (m / income) * 100] as [string, number, number]; });
    return { st: Math.round(rows[2][2]) <= 40 ? "ok" : Math.round(rows[1][2]) <= 40 ? "tight" : "no", rows };
  };

  // ── 네 항목 ──
  const items = (): { st: St; title: string; body: (Node | string)[] }[] => {
    const a = d.areas[pick], swap = d.rates.swap2, r = swap ?? d.rates.r3 ?? [], i = last(r);
    const rname = swap ? T("2년 스왑금리", "2-year swap rate") : T("3개월 금리(스왑금리 자료가 없어 대신 봄)", "3-month rate (no swap data, used instead)");
    const hi = Math.max(...r.slice(Math.max(0, i - 11), i + 1).filter((v): v is number => v != null)), drop = i < 0 ? 0 : hi - r[i]!;
    const stressNow = stress();
    return [
      { st: i < 0 ? "na" : drop >= 0.25 ? "ok" : "no", title: T("1. 금리 고점 통과", "1. Rates past their peak"), body: i < 0 ? [] : [
        T(`${rname} ${r[i]!.toFixed(2)}% (${mFull(rmAll[i])}), 최근 12개월 최고 ${hi.toFixed(2)}%. 최고에서 0.25%p 넘게 내려오면 충족이에요.`, `${rname}: ${r[i]!.toFixed(2)}% (${mFull(rmAll[i])}), 12-month high ${hi.toFixed(2)}%. Met once it is 0.25 points or more below that high.`), ...(drop >= 0.25 ? [h("br", {}), h("small", { class: "muted" }, T("월말 값 하나로 본 것이라 다시 오를 수 있어요.", "Based on a single month-end value, so it can rise again."))] : [])] },
      { st: a.yoy == null ? "na" : a.yoy >= 10 ? "ok" : "no", title: T("2. 거래 반등", "2. Sales picking up"), body: [
        a.yoy == null ? T("거래가 적은 곳이라 견주지 않아요.", "Too few sales here to compare.") : T(`최근 석 달 거래가 1년 전보다 ${a.yoy > 0 ? "+" : ""}${a.yoy}% (${mFull(d.period)}). +10% 이상이면 충족이에요.`, `Sales in the last three months: ${a.yoy > 0 ? "+" : ""}${a.yoy}% on a year earlier (${mFull(d.period)}). Met at +10% or more.`),
        h("br", {}), T("평균 매도 기간·매물 재고: 무료 공개 자료를 찾지 못해 넣지 않았어요.", "Days to sell and listings: no free public data found, so not included."),
        h("br", {}), h("small", { class: "muted" }, T("과거에는 값이 안 오른 채 거래만 늘었던 때, 1년 뒤 오른 비율이 평소보다 낮았어요(60% · 평소 70%, 1981년부터). 이것만으로 바닥이라고 보지 마세요.", "Historically, when sales rose while prices were flat or falling, prices were higher a year later less often than usual (60% vs 70%, since 1981). Don't treat this alone as the bottom."))] },
      { st: "na", title: T("3. 할인 폭·경매 유찰", "3. Vendor discounts and passed-in auctions"), body: [
        T("무료 공개 자료를 찾지 못했어요. 집을 보러 갈 때 직접 확인하세요.", "No free public data found. Check these yourself at viewings."),
        h("ul", {}, h("li", {}, T("경매에서 팔리지 않고 ‘협상(By Negotiation)’으로 바뀌었는지", "Passed in at auction and relisted “by negotiation”")), h("li", {}, T("올라온 지 며칠인지, 호가를 내린 적이 있는지", "Days on the market, and any price drops")), h("li", {}, T("호가와 주변 실제 거래가의 차이", "Gap between the asking price and recent sales nearby")))] },
      { st: stressNow.st, title: T("4. 금리가 더 올라도 버틸 수 있나", "4. Can you carry higher rates"), body: [stressNow.st === "na" ? T("아래 계산기에 대출·소득을 넣어 주세요.", "Enter your loan and income below.") : T(`+2.0%p 일 때 월 상환이 세후 소득의 ${stressNow.rows[2][2].toFixed(0)}% 예요. 40% 이하면 충족이에요.`, `At +2.0 points, repayments are ${stressNow.rows[2][2].toFixed(0)}% of after-tax income. Met at 40% or less.`)] },
    ];
  };

  // ── 겹쳐 보기 ──
  const chart = (): HTMLElement => {
    const a = d.areas[pick], n = rmAll.length, W = 344, L = 4, R = 34, X = (i: number) => L + (i * (W - L - R)) / (n - 1);
    const s = svgEl("svg", { class: "hk-ch", viewBox: `0 0 ${W} 250`, role: "img", "aria-label": T(`${name(pick)} 집값·거래·금리`, `${name(pick)}: prices, sales and interest rates`) });
    const panel = (title: string, top: number, ht: number, series: [(number | null)[], string][], fmt: (v: number) => string, zero = false) => {
      const vals = series.flatMap(([v]) => v.filter((x): x is number => x != null)), lo = zero ? 0 : Math.min(...vals), hi = Math.max(...vals);
      const Y = (v: number) => top + ht - ((v - lo) * ht) / (hi - lo || 1);
      s.append(svgEl("text", { x: L, y: top - 5, class: "hk-t" }, title), svgEl("line", { x1: L, x2: W - R, y1: top + ht, y2: top + ht, class: "hk-g" }));
      for (const [v, cls] of series) {
        let path = "", pen = false;
        v.forEach((x, i) => { if (x == null) { pen = false; return; } path += `${pen ? "L" : "M"}${X(i).toFixed(1)},${Y(x).toFixed(1)}`; pen = true; });
        s.append(svgEl("path", { d: path, class: `hk-l ${cls}` }));
      }
      const k = last(series[0][0]);
      if (k >= 0) s.append(svgEl("text", { x: X(k) + 3, y: Y(series[0][0][k]!) + 3, class: "hk-v" }, fmt(series[0][0][k]!)));
    };
    rmAll.forEach((m, i) => { if (m.endsWith("01") && +m.slice(0, 4) % 4 === 2) s.append(svgEl("line", { x1: X(i), x2: X(i), y1: 8, y2: 234, class: "hk-g" }), svgEl("text", { x: X(i), y: 246, class: "hk-x", "text-anchor": "middle" }, m.slice(0, 4))); });
    for (const [p, q] of a.lows) for (const [m, cls] of [[p, "price"], [q, "sales"]] as const) { const i = m ? rmAll.indexOf(m) : -1; if (i >= 0) s.append(svgEl("line", { x1: X(i), x2: X(i), y1: 8, y2: 234, class: `hk-low ${cls}` })); }
    panel(T("집값 (지금 = 100)", "Prices (now = 100)"), 18, 82, [[a.p, "price"]], (v) => v.toFixed(0));
    panel(T("거래 건수 (최근 석 달 합계)", "Sales (3-month total)"), 116, 52, [[a.s, "sales"]], (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(v)), true);
    const sw = d.rates.swap2;
    panel(sw ? T("금리: 2년 스왑(실선) · 3개월(점선)", "Rates: 2-year swap (solid), 3-month (dashed)") : T("3개월 금리", "3-month rate"), 184, 50, sw ? [[sw, "rate"], [d.rates.r3 ?? [], "rate2"]] : [[d.rates.r3 ?? [], "rate"]], (v) => `${v.toFixed(1)}%`, true);
    const cross = svgEl("line", { y1: 8, y2: 234, class: "hk-cross", visibility: "hidden" }), hit = svgEl("rect", { x: 0, y: 0, width: W, height: 250, fill: "transparent" });
    s.append(cross, hit);
    const read = h("p", { class: "hk-read hp-meta", "aria-live": "polite" }, T("그래프를 누르면 그 달의 값이 나와요.", "Tap the chart for a month’s values."));
    const show = (ev: Event) => {
      const r = s.getBoundingClientRect(), px = (((ev as PointerEvent).clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.round(((px - L) / (W - L - R)) * (n - 1))));
      cross.setAttribute("x1", String(X(i))); cross.setAttribute("x2", String(X(i))); cross.setAttribute("visibility", "visible");
      const f = (v: number | null | undefined, fn: (x: number) => string) => (v == null ? T("아직 없음", "not out yet") : fn(v));
      read.textContent = `${mFull(rmAll[i])} · ${T("집값", "price")} ${f(a.p[i], (v) => v.toFixed(1))} · ${T("거래", "sales")} ${f(a.s[i], (v) => v.toLocaleString())} · ${d.rates.swap2?.[i] != null ? T("2년 스왑", "2y swap") : T("3개월 금리", "3m rate")} ${f(d.rates.swap2?.[i] ?? d.rates.r3?.[i], (v) => `${v.toFixed(2)}%`)}`;
    };
    hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show);
    return h("div", { class: "hk-wrap" }, s as unknown as Node, read, h("p", { class: "hp-meta" }, h("i", { class: "hk-key price", "aria-hidden": "true" }), T("과거 집값 바닥 ", "Past price low "), h("i", { class: "hk-key sales", "aria-hidden": "true" }), T("그때의 거래 바닥 · 바닥은 지나고 나서야 알 수 있어요.", "Sales low of the same cycle. Lows are only known in hindsight.")));
  };

  const list = h("ol", { class: "hk-list" }), sum = h("p", { class: "hg-say", role: "status" }), chartBox = h("div", {}), where = h("span", { class: "board-meta" }), out = h("div", { class: "hk-out", "aria-live": "polite" });
  const drawItems = () => {
    const xs = items();
    sum.textContent = T(`네 가지 가운데 ${xs.filter((x) => x.st === "ok").length}가지 충족 · 자료 없음 ${xs.filter((x) => x.st === "na").length}가지`, `${xs.filter((x) => x.st === "ok").length} of 4 met, ${xs.filter((x) => x.st === "na").length} without data`);
    list.replaceChildren(...xs.map((x) => h("li", {}, h("div", { class: "hk-h" }, h("b", {}, x.title), h("span", { class: `hk-st ${x.st}` }, stWord(x.st))), h("div", { class: "hk-b" }, ...x.body))));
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
  const draw = () => { where.textContent = name(pick); chartBox.replaceChildren(chart()); drawItems(); };
  const el = h("section", { class: "costs hp-card hg hk", "aria-labelledby": "hk-title" },
    h("div", { class: "board-head" }, h("h2", { id: "hk-title" }, T("🧭 매수 확인판", "🧭 Buying checklist")), where), sum, list,
    h("h3", { class: "hg-h" }, T("집값·거래·금리를 겹쳐 보기", "Prices, sales and rates together")), chartBox,
    h("h3", { class: "hg-h" }, T("금리 스트레스 테스트", "Rate stress test")), form, out,
    h("p", { class: "hp-meta" }, T("넣은 값은 이 기기에만 저장돼요. 원리금 균등 상환으로 계산한 대략치이고, 보험·레이트(재산세)·관리비는 빠져 있어요.", "What you enter stays on this device. A rough principal-and-interest estimate; insurance, rates and upkeep are not included.")),
    h("p", { class: "board-note" }, T("집을 사고팔 때를 정해 주는 신호가 아니고, 투자 조언이 아니에요.", "This does not tell you when to buy or sell and is not investment advice.")));
  draw();
  return { el, set: (k: string) => { if (d.areas[k] && k !== pick) { pick = k; draw(); } } };
}
