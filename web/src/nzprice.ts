// 뉴질랜드 집값 지도(언제 가격·고점 대비·1년·3개월)와 가격대별 한 달 변화 — 뉴질랜드 탭 '부동산' 칩 (housing.ts 가 부름)
// 자료: nz-prices.json (scripts/nz_prices.py, 정부 주택가격지수) · 지도 모양: nz-shapes.json (Stats NZ)
import { sign, type H } from "./regionmap";
import { byPop } from "./nzpop";
import { areaSelect, chipRow, f1, fold, GREY, heat, heatLegend, isEN, level, mFull, mOnly, paint, rankList, shapeMap, src, stepBar, store, T, trendLine, vsNow, mAdd, whenCard, whenCell, whenCls, whenLegend,
  whenPaint, whenText, type Cell, type Peak, type RankRow, type Shape, type When } from "./pricemap";

/** ix: 달마다 지수(지금 = 100, 3개월 묶음), n·med: 최근 1년 매매 건수와 중간 매매가 */
interface Area { ix: (number | null)[]; peak: Peak; m3: number | null; y1: number | null; when: When | null; n: number | null; med: number | null }
export interface NzPrices {
  updated: string; period: string; first: string; areas: Record<string, Area | null>;
  tiers: { months: string[]; reg: { k: string; ko: string; rows: { d: (number | null)[]; y: number | null }[]; price: (number | null)[] }[] };
  sources: { label: string; url: string }[];
}
export interface NzShapes { w: number; credit: string; ta: { h: number; areas: Shape[] }; lb: { h: number; areas: Shape[] } }

const get = <X>(p: string) => fetch(p, { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<X>) : null)).catch(() => null);
let pc: Promise<NzPrices | null> | null = null, sc: Promise<NzShapes | null> | null = null;
export const loadNzPrices = () => (pc ??= get<NzPrices>("./data/nz-prices.json"));
export const loadNzShapes = () => (sc ??= get<NzShapes>("./data/nz-shapes.json"));

type Cmp = "peak" | "yoy" | "chg3" | "when";
const STEP = { peak: [5, 10, 15, 20], yoy: [0, 1.5, 3, 5], chg3: [0, 1, 2, 4] };
const FLAT = 0.5;   // 이 안은 방향을 말하지 않음
const nzd = (v: number) => `$${Math.round(v).toLocaleString("en-NZ")}`;

/** 오클랜드 '주거·생활비' 칩 요약에 넣는 한 줄 */
export function nzWhenLine(h: H, d: NzPrices): HTMLElement | null {
  const a = d.areas["rg:auckland"], n = d.areas.nz;
  if (!a?.when) return null;
  const one = (nm: string, x: Area) => T(`${nm}는 ${x.when!.m ? `${mFull(x.when!.m)} 가격` : whenText(x.when!)} (고점보다 ${sign(x.peak.v)})`, `${nm} is at ${x.when!.m ? `${mFull(x.when!.m)} prices` : "its high"} (${sign(x.peak.v)} from the peak)`);
  return h("p", { class: "hz-p" }, "🕰 ", T("정부 지수로 본 지금 집값: ", "On the government index: "), one(T("오클랜드", "Auckland"), a), n?.when ? ` · ${one(T("뉴질랜드 전체", "New Zealand"), n)}` : "");
}

/** buyers: '사는 사람들' 카드 (buyers.ts) — 지도와 가격대별 표 사이 */
export function nzPriceView(h: H, d: NzPrices, shp: NzShapes | null, buyers: HTMLElement | null): HTMLElement {
  return h("div", { class: "hp" }, mapCard(h, d, shp), buyers, tierCard(h, d));
}

function mapCard(h: H, d: NzPrices, shp: NzShapes | null): HTMLElement {
  const A = d.areas, CM: [Cmp, string][] = [["when", T("언제 가격", "How far back")], ["peak", T("고점 대비", "From peak")], ["yoy", T("1년", "1 year")], ["chg3", T("3개월", "3 months")]];
  let area: "lb" | "ta" = store.get("nz-price:map") === "ta" ? "ta" : "lb", cmp = (CM.find((c) => c[0] === store.get("nz-price:view")) ?? CM[0])[0];
  const picks = { lb: store.get("nz-price:lb") ?? "lb:waitemata", ta: store.get("nz-price:ta") ?? "ta:wellingtoncity" }, open = new Set<string>();
  const list = () => shp?.[area].areas ?? [], cur = () => list().find((a) => a.k === picks[area]) ?? list()[0];
  const nm = (a: Shape) => T(a.ko, a.en), v = (k: string, m: Cmp = cmp) => { const x = A[k]; return !x ? null : m === "yoy" ? x.y1 : m === "chg3" ? x.m3 : x.peak.v; };
  const few = T("거래가 적어 지수가 나오지 않는 곳", "too few sales for an index");
  const cell = (a: Shape): Cell => {
    const x = A[a.k], none: Cell = { p: null, txt: "–", tip: `${nm(a)} · ${few}` };
    if (!x) return none;
    if (cmp === "when") return x.when ? { p: whenPaint(x.when, d.period), txt: whenCell(x.when), tip: `${nm(a)} · ${whenText(x.when)}` } : none;
    const y = v(a.k);
    if (y == null) return none;
    const st = STEP[cmp], pk = cmp === "peak";
    return { p: !pk && Math.abs(y) < FLAT ? GREY : paint(pk ? -1 : y, level(y, pk ? st : st.slice(1))), txt: pk && y > -0.05 ? T("고점", "Peak") : f1(y), tip: `${nm(a)} ${sign(y)}` };
  };
  const whole = () => (area === "lb" ? { k: "rg:auckland", t: T("오클랜드 전체", "All of Auckland") } : { k: "nz", t: T("뉴질랜드 전체", "All of New Zealand") });
  const big = (): (Node | string)[] => {
    const w = whole(), x = A[w.k];
    if (!x) return [];
    if (cmp === "when") {
      const at = (k: string) => A[k]?.when, city = (shp?.ta.areas ?? []).filter((a) => a.big), hi = city.filter((a) => { const q = at(a.k); return q && q.st !== "below"; });
      const row = (t: string, q: When | null | undefined, c: string, p: number) => (q ? h("div", { style: `--c:var(--hz-${c});--p:${p}%` }, h("span", {}, t), h("b", {}, q.st === "below" && q.m ? T(`${mFull(q.m)} 가격`, `${mFull(q.m)} prices`) : T("신고점 부근", "Near record high"))) : null);
      return [h("div", { class: "hp-rows" }, hi.length ? row(hi.map((a) => T(a.ko, a.es)).join(" · "), at(hi[0].k), "up", 15) : null,
        row(T("뉴질랜드 전체", "New Zealand"), at("nz"), "dn", 12), row(T("오클랜드 전체", "Auckland"), at("rg:auckland"), "dn", 26), row(T("웰링턴 시", "Wellington City"), at("ta:wellingtoncity"), "dn", 38))];
    }
    const y = v(w.k)!, un = cmp !== "peak" && Math.abs(y) < FLAT, n = list().map((a) => v(a.k)).filter((z): z is number => z != null);
    return [h("div", { class: "hp-big" }, h("span", {}, w.t), h("b", { class: `hz-chg ${un ? "flat" : y < 0 ? "dn" : "up"}` }, `${y < 0 ? "▼" : "▲"} ${Math.abs(y).toFixed(1)}%`), h("span", { class: "muted" }, cmp === "peak" ? T(`${mFull(x.peak.m)} 고점 대비`, `from the ${mFull(x.peak.m)} peak`) : cmp === "yoy" ? T("1년 전보다", "vs a year ago") : T("3개월 전보다", "vs 3 months ago"))),
      cmp === "peak" ? "" : h("p", { class: "hp-meta" }, T(`오른 곳 ${n.filter((z) => z >= FLAT).length} · 비슷 ${n.filter((z) => Math.abs(z) < FLAT).length} · 내린 곳 ${n.filter((z) => z <= -FLAT).length}`, `Up ${n.filter((z) => z >= FLAT).length} · flat ${n.filter((z) => Math.abs(z) < FLAT).length} · down ${n.filter((z) => z <= -FLAT).length}`))];
  };
  const detail = (): (Node | string)[] => {
    const a = cur(), x = a && A[a.k];
    if (!a) return [];
    const sub = a.sub ? h("p", { class: "hp-meta" }, T(a.sub, a.sube ?? "")) : "";
    if (!x) return [sub, h("p", { class: "hp-p" }, T("최근 매매가 적어 정부 지수가 나오지 않는 곳이에요.", "Too few recent sales for the government index."))];
    const med = x.med != null ? h("p", { class: "hp-meta" }, T(`중간 매매가 ${nzd(x.med)} · 최근 1년 매매 ${(x.n ?? 0).toLocaleString()}건${(x.n ?? 0) < 100 ? " (적어서 값이 크게 흔들려요)" : ""}`,
      `Median sale price ${nzd(x.med)} · ${(x.n ?? 0).toLocaleString()} sales in the last year${(x.n ?? 0) < 100 ? " (few, so the index is noisy)" : ""}`)) : "";
    if (cmp === "when" && x.when) return [sub, ...whenCard(h, nm(a), x.when, x.peak, x.ix, d.first, "201901"), med];
    const from = 60, one = (t: string, y: number | null) => h("div", {}, h("span", {}, t), h("b", { class: `hz-chg ${y == null || Math.abs(y) < FLAT ? "flat" : y > 0 ? "up" : "dn"}` }, y == null ? "–" : sign(y)));   // 2015년 1월 + 60달 = 2020년부터
    const pk = x.ix.reduce<number>((m, y, i) => (y != null && (x.ix[m] == null || y > x.ix[m]!) ? i : m), 0);
    return [sub, h("div", { class: "hp-tri" }, one(T("고점 대비", "From peak"), x.peak.v), one(T("1년", "1 year"), x.y1), one(T("3개월", "3 months"), x.m3)),
      trendLine(h, x.ix.slice(from).map((_, i) => mAdd(d.first, from + i)), x.ix.slice(from), { label: T(`${nm(a)} 집값 지수 흐름`, `${nm(a)} price index`), tip: (_m, y) => vsNow(y), peak: pk >= from ? pk - from : undefined }) ?? "",
      h("p", { class: "hp-meta" }, x.peak.v < 0 ? T(`고점은 ${mFull(x.peak.m)}`, `Peak: ${mFull(x.peak.m)}`) : T("지금이 고점", "At its peak now")), med];
  };
  const rank = (): (Node | string)[] => {
    const rows: (RankRow & { o: number })[] = list().map((a) => {
      const x = A[a.k], y = v(a.k), w = x?.when, nam = T(area === "lb" ? a.s ?? a.ko : a.ko, a.es);
      if (cmp === "when") return { k: a.k, name: nam, v: y, txt: w ? whenCell(w) : "–", cls: !w ? "na" : w.st === "below" ? "dn" : "up", sub: y == null ? "" : sign(y), o: !w ? -1 : w.st === "new" ? 3e6 : w.st === "near" ? 2e6 : +(w.m ?? 0) };
      return { k: a.k, name: nam, v: y, txt: y == null ? "–" : sign(y), cls: y == null ? "na" : cmp !== "peak" && Math.abs(y) < FLAT ? "flat" : y > 0 ? "up" : y < 0 ? "dn" : "flat", sub: x?.med != null ? nzd(x.med) : "", o: y ?? -1e9 };
    });
    rows.sort((a, b) => b.o - a.o || (b.v ?? -99) - (a.v ?? -99));
    return [h("p", { class: "hp-meta" }, cmp === "when" ? T("막대와 오른쪽 숫자 = 고점과의 차이", "Bar and right-hand number = gap from the peak") : T("오른쪽 숫자 = 최근 1년 중간 매매가", "Right-hand number = median sale price, last year")),
      rankList(h, rows, cur()?.k ?? "", (k) => { choose(k); root.scrollIntoView({ behavior: "smooth", block: "start" }); }, T("지역 순위", "Areas ranked"))];
  };
  const notes = (): (Node | string)[] => [h("ul", { class: "hz-notes" }, ...[
    T("뉴질랜드 정부(MCERT, 옛 HUD)가 실제 매매 자료로 만든 주택가격지수예요. 새 자료가 나올 때마다 지난 달 값도 다시 계산돼서 조금씩 바뀌어요.",
      "The house price index from the New Zealand government (MCERT, formerly HUD), built from actual sales. Past months are recalculated with every release, so they can change a little."),
    T(`값은 3개월 묶음이에요(마지막 묶음은 ${mFull(d.period)}까지). 지도에서 ±${FLAT}% 안은 회색으로 둬요.`, `Values are 3-month windows (the last ends ${mFull(d.period)}). Moves within ±${FLAT}% are grey.`),
    T("언제 가격은 1980년부터의 지수에서, 고점으로 오르던 길에 지금 값과 같았던 달이에요. 고점과의 차이가 1% 안이면 신고점 부근으로 봐요. 아파트가 많은 오클랜드 시티처럼 오래 오르지 않은 곳은 훨씬 전 달이 나와요.",
      "‘How far back’ is the month on the way up to the peak when the index equalled today’s, using data since 1980. Within 1% of the peak counts as near the high. Areas that hardly rose for years, such as the apartment-heavy Auckland city centre, show a much earlier month."),
    T("물가를 빼지 않은 금액이에요. 발표 기관이 일반 정보용이라고 안내하는 통계라, 집을 사고파는 결정의 근거로 쓰지 마세요.", "Not adjusted for inflation. The publisher offers it as general information only; don’t rely on it to buy or sell a home."),
  ].map((x) => h("li", {}, x))), h("p", { class: "hp-meta" }, T("자료: ", "Source: "), ...src(h, d.sources.map((x) => ({ url: x.url, label: T("MCERT(옛 HUD) 주택가격지수·매매 통계", "MCERT (formerly HUD) house price index and sales") }))), " (CC BY 4.0) · ", T("지도: ", "Map: "), shp?.credit ?? "Stats NZ")];

  const root = h("section", { class: "costs hp-card", "aria-labelledby": "hp-nz-t" }), ctl = h("div", {}), body = h("div", {}), dt = h("div", { class: "hp-dt" });
  let map: { el: SVGElement; pick: (k: string) => void } | null = null;
  const drawDetail = () => dt.replaceChildren(areaSelect(h, [...list()].sort(byPop).map((a) => ({ k: a.k, t: nm(a) })), cur()?.k ?? "", choose), ...detail());
  function choose(k: string): void {
    picks[area] = k; store.set(`nz-price:${area}`, k); map?.pick(k); drawDetail();
    root.querySelectorAll<HTMLElement>(".hp-rk .sh-row").forEach((e) => e.classList.toggle("pick", e.dataset.k === k));
  }
  function draw(): void {
    ctl.replaceChildren(chipRow(h, T("지도 범위", "Map area"), [{ k: "lb", t: T("오클랜드", "Auckland") }, { k: "ta", t: T("전국", "New Zealand") }], area, (k) => { area = k as "lb" | "ta"; store.set("nz-price:map", k); draw(); }),
      chipRow(h, T("비교 기준", "Compare with"), CM.map(([k, t]) => ({ k, t })), cmp, (k) => { cmp = k as Cmp; store.set("nz-price:view", k); draw(); }));
    const ta = area === "ta", L = shp?.[area];
    map = L ? shapeMap({ w: shp!.w, h: L.h, areas: L.areas, label: ta ? T("뉴질랜드 시·군 지도", "Map of New Zealand councils") : T("오클랜드 구역 지도", "Map of Auckland local boards"), pick: cur().k, on: choose, cell, halo: ta,
      name: (a) => (ta ? (a.big ? T(a.ko, a.es) : null) : T(a.s ?? a.ko, a.es)), size: (a) => (ta ? 9.5 : (a.r > 20 ? 10 : a.r > 13 ? 8.8 : 7.4) * (isEN() ? 0.9 : 1)) }) : null;
    const used = new Set((L?.areas ?? []).map((a) => A[a.k]?.when).filter((w): w is When => !!w).map((w) => whenCls(w, d.period)));
    const dash = ta || (L?.areas ?? []).some((a) => !A[a.k]) ? T(" · 점선 = 거래가 적어 지수 없음", " · dashed = too few sales") : "";
    const leg = cmp === "when" ? h("div", {}, whenLegend(h, used, d.period, T("2019년 이전", "2019 or earlier")), dash ? h("p", { class: "hp-meta" }, dash.slice(3)) : "") : stepBar(h, cmp === "peak", STEP[cmp], (cmp === "peak" ? T("색이 강할수록 고점에서 멀어요", "Stronger colour = further below the peak") : T("가운데 회색 = 방향이 뚜렷하지 않음", "Grey in the middle = little change")) + dash);
    drawDetail();
    body.replaceChildren(...big(), h("div", { class: "hp-mw" }, h("div", {}, map ? (map.el as unknown as Node) : "", map ? leg : ""), dt),
      shp ? fold(h, open, "rank", ta ? T("📊 시·군 순위로 보기", "📊 Councils ranked") : T("📊 오클랜드 구역 순위로 보기", "📊 Auckland local boards ranked"), rank) : "", fold(h, open, "notes", T("ⓘ 계산 방법과 자료", "ⓘ Method and sources"), notes));
  }
  draw();
  root.append(h("div", { class: "board-head" }, h("h2", { id: "hp-nz-t" }, T("🗺️ 뉴질랜드 집값 지도", "🗺️ New Zealand house prices")), h("span", { class: "board-meta" }, T(`정부 집값 지수 · ${mFull(d.period)}까지`, `Government index to ${mFull(d.period)}`))), ctl, body);
  return root;
}

// ── 가격대별 한 달 변화 ──
function tierCard(h: H, d: NzPrices): HTMLElement | null {
  const t = d.tiers, N = [[T("전체", "All"), ""], [T("하위 25%", "Lowest 25%"), T("싼 집", "cheapest")], [T("중간 아래", "Lower mid"), ""], [T("중간 위", "Upper mid"), ""], [T("상위 25%", "Top 25%"), T("비싼 집", "priciest")]];
  if (!t?.reg.length) return null;
  const EN: Record<string, string> = { nz: "New Zealand", "rg:auckland": "Auckland", "rg:wellington": "Wellington", "ta:christchurchcity": "Christchurch", "rg:waikato": "Waikato" };
  let k = t.reg.some((r) => r.k === "rg:auckland") ? "rg:auckland" : t.reg[0].k;
  const chips = h("div", {}), body = h("div", {}), nam = (r: (typeof t.reg)[0]) => T(r.ko, EN[r.k] ?? r.ko);
  const draw = () => {
    const r = t.reg.find((x) => x.k === k)!, p = r.price;
    chips.replaceChildren(chipRow(h, T("지역", "Region"), t.reg.map((x) => ({ k: x.k, t: nam(x) })), k, (c) => { k = c; draw(); }));
    const y = r.rows.map((x, i) => [N[i][0], x.y] as const).slice(1).filter((x): x is readonly [string, number] => x[1] != null);
    body.replaceChildren(y.length ? h("p", { class: "hp-top" }, h("b", {}, T("1년 변화", "Over a year")), " ", y.map(([n, x]) => `${n} ${sign(x)}`).join(" · ")) : "",
      heat(h, t.months.map((m) => ({ t: mOnly(m), sub: m.endsWith("01") ? T(`${m.slice(2, 4)}년`, m.slice(0, 4)) : undefined })), r.rows.map((x, i) => ({ name: N[i][0], sub: N[i][1] || undefined, all: !i, d: x.d, un: (j) => Math.abs(x.d[j] ?? 0) < 0.15 })), [0.3, 0.6, 1, 1.5], isEN() ? 76 : 62,
        T(`${nam(r)} 가격대별 한 달 변화`, `${nam(r)}: monthly change by price tier`)),
      heatLegend(h, T("회색 글자 = ±0.15% 안", "Grey = within ±0.15%")),
      p.every((x) => x != null) ? h("p", { class: "hp-meta" }, T(`최근 1년 팔린 집의 가격선: 하위 25% ${nzd(p[0]!)} · 중간 ${nzd(p[1]!)} · 상위 25% ${nzd(p[2]!)}`, `Sale prices over the last year: lower quartile ${nzd(p[0]!)} · median ${nzd(p[1]!)} · upper quartile ${nzd(p[2]!)}`)) : "");
  };
  draw();
  return h("section", { class: "costs hp-card" }, h("h2", { class: "hp-h2" }, T("💰 가격대별 한 달 변화 (%)", "💰 Monthly change by price tier (%)")),
    h("p", { class: "hp-meta" }, T("집을 비싼 순서로 네 묶음 · 정부 지수(3개월 묶음)의 앞 달 대비", "Homes split into four price tiers · government index (3-month windows), change from the month before")), chips, body);
}
