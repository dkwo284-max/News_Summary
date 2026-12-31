// 한국 탭 '부동산' 칩 위: 서울·경기 37곳 아파트값 지도(언제 가격·고점 대비·1년·3개월·최근 4주)와 금액대별 한 달 변화
// 자료: seoul-housing.json (scripts/seoul_housing.py · kr_index.py, 국토교통부 실거래가를 같은 집끼리만 비교) · 지도 모양: kr-shapes.json
import { md, sign, svgEl, type H } from "./regionmap";
import { areaSelect, chipRow, f1, fold, GREY, heat, heatLegend, isEN, level, mFull, mOnly, mShort, paint, rankList, shapeMap, src, stepBar, store, T, trendLine, vsNow, whenCard, whenCell,
  whenCls, whenLegend, whenPaint, type Cell, type Peak, type RankRow, type Shape, type When } from "./pricemap";
import { weeklyLine, type QVal, type Week } from "./krweekly";
import { krBuyers, pirCard, loadBuyers, type Buyers, type KrDeals } from "./buyers";
import { loadSignal, signalCard } from "./hsignal";

type Kind = "trade" | "jeonse" | "wolse";
type Cmp = "peak" | "yoy" | "chg3" | "w4" | "when";
type R2 = [number, number] | null;
interface Trend { now: number | null; n3: number; chg3: number | null; chg3r: R2; yoy: number | null; yoyr: R2; series: [string, number | null, number][] }
interface Gu { code: string; ko: string; trade: Trend; jeonse: Trend; wolse: Trend }
interface Lead { n: string; d: string; a: number; cur: number; k: number; last: string; max: number; maxd: string; v: number; /** 최근 90일 거래 하나하나 [계약일, 만원, 층], 싼 것부터 */ deals?: [string, number, number | null][]; /** 동떨어져서 뺀 최근 거래 수 */ odd?: number }
/** ix: 달마다 지수(지금 = 100), lead: 거래액이 큰 단지 5곳, rec: 최근 3개월 거래 n건 중 신고가 hi · 예전 최고가보다 10% 넘게 낮은 lo */
interface PriceArea { ix: (number | null)[]; peak: Peak; when: When | null; lead: { v: number | null; list: Lead[] } | null; /** 최고가보다 많이 내린 단지 10곳까지 */ drop?: Lead[]; rec: { n: number; hi: number; lo: number } | null }
interface Band { rows: { lo: number | null; hi: number | null; d: (number | null)[]; un: number[] }[]; n: number }
export interface Seoul {
  updated: string; asof: string; recent: string[]; prev: string[]; provisional: string; min_n: number; conv?: number; gu: Gu[]; gg?: Gu[];
  price?: { first: string; silv?: boolean; areas: Record<string, PriceArea | null> }; bands?: { months: string[]; reg: Record<string, Band | null> };
  quick?: { asof: string; recent: [string, string]; base: [string, string]; min_n: number; gu: Record<string, Record<Kind, QVal>>; seoul: Record<Kind, QVal>; weeks: Week[]; wbase: [string, string]; line: Record<Kind, QVal[]> };
  buyers?: KrDeals;
  sources: { label: string; url: string }[];
}
export interface KrShapes { w: number; h: number; credit: string; areas: Shape[] }

const get = <X>(p: string) => fetch(p, { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<X>) : null)).catch(() => null);
type Loaded = [Seoul | null, KrShapes | null, Buyers | null];
let cache: Promise<Loaded> | null = null;
export function loadSeoul(): Promise<Loaded> {
  cache ??= Promise.all([get<Seoul>("./data/seoul-housing.json"), get<KrShapes>("./data/kr-shapes.json"), loadBuyers()]);
  return cache;
}

const KINDS: Kind[] = ["trade", "jeonse", "wolse"];
const kLab = (k: Kind) => ({ trade: T("매매", "Sale"), jeonse: T("전세", "Jeonse"), wolse: T("월세", "Monthly rent") })[k];
/** 만원 → '26.8억' · '8,500만 원' · 월세 '538만 원' */
const won = (k: Kind, v: number | null): string => v == null ? "–"
  : k === "wolse" ? T(`${Math.round(v)}만 원`, `₩${(v / 100).toFixed(1)}m`) : v >= 10000 ? T(`${(v / 10000).toFixed(v >= 100000 ? 1 : 2)}억`, `₩${(v / 100000).toFixed(2)}b`) : T(`${Math.round(v).toLocaleString()}만 원`, `₩${Math.round(v / 100)}m`);
/** 거래를 하나씩 보여 줄 때: 만원 단위까지 구별되게 (26.85억) */
const eok2 = (v: number) => (v >= 10000 && !isEN() ? `${+(v / 10000).toFixed(v % 100 ? 4 : 2)}억` : v >= 10000 ? `₩${+(v / 100000).toFixed(4)}b` : won("trade", v));
const day = (iso: string) => T(`${+iso.slice(5, 7)}월 ${+iso.slice(8)}일`, `${mOnly(iso.replace(/-/g, ""))} ${+iso.slice(8)}`);
const range = (r: [string, string]) => `${md(r[0])}~${md(r[1])}`;
const span = (m: string[]) => (isEN() ? `${mOnly(m[0])}–${mOnly(m[2])}` : `${+m[0].slice(4)}~${+m[2].slice(4)}월`);
const STEP: Record<Exclude<Cmp, "when">, number[]> = { peak: [2, 5, 10, 15], yoy: [0, 5, 12, 20], chg3: [0, 1.5, 3, 5], w4: [0, 1, 2, 4] };
/** 한 칸의 값: dir null = 자료 없음, 0 = 뚜렷하지 않음(90% 범위가 0을 걸침) */
interface Val { v: number | null; dir: -1 | 0 | 1 | null; lo?: number | null; hi?: number | null }
const cls = (v: Val): "up" | "dn" | "flat" | "na" => (v.dir == null ? "na" : v.dir > 0 ? "up" : v.dir < 0 ? "dn" : "flat");
const num = (h: H, v: Val, txt = sign(v.v)) => h("span", { class: `hz-chg ${cls(v) === "na" ? "flat" : cls(v)}` }, txt);

export function seoulView(h: H, d: Seoul, shp: KrShapes | null, pub: Buyers | null): HTMLElement {
  const sigSlot = h("div", {}), P = d.price;
  void loadSignal().then((g) => {
    const xs = (gs?: Gu[]) => (gs ?? []).map((x) => { const a = shp?.areas.find((y) => y.k === x.code); return { k: x.code, t: T(x.ko, a?.en ?? x.ko) }; }).sort((a, b) => a.t.localeCompare(b.t, isEN() ? "en" : "ko"));
    const card = g && P && signalCard(h, g, { c: "kr", pick: store.get("kr-price:area") ?? "11680", first: P.first, ix: (k) => P.areas[k]?.ix, groups: [[T("서울", "Seoul"), xs(d.gu)], [T("경기", "Gyeonggi"), xs(d.gg)]],
      from: d.sources.slice(0, 1).map((x) => ({ url: x.url, label: T("국토교통부 아파트 매매 실거래가", "MOLIT apartment sale records") })) });
    if (card) sigSlot.replaceWith(card);
  });
  return h("div", { class: "hp" }, mapCard(h, d, shp), pub ? pirCard(h, pub, "kr") : null, pub ? krBuyers(h, pub, d.buyers, shp, { name: mapName, size: zoom }) : null, d.bands ? bandCard(h, d.bands, d.provisional) : null, sigSlot);
}
/** 지도 글씨 크기와 이름. 영어 이름은 길어서 칸보다 넓으면 숫자만 적음 */
const zoom = (a: Shape) => (a.r > 17 ? 10.5 : a.r > 13 ? 9.6 : a.r > 10 ? 8.6 : 7.6) * (isEN() ? 0.82 : 1);
const mapName = (a: Shape) => (isEN() && a.es.length * zoom(a) * 0.56 > a.r * 2.5 ? "" : T(a.s ?? a.ko, a.es));

function mapCard(h: H, d: Seoul, shp: KrShapes | null): HTMLElement {
  const all: Gu[] = [...d.gu, ...(d.gg ?? [])], by = new Map(all.map((g) => [g.code, g])), S = new Map((shp?.areas ?? []).map((a) => [a.k, a]));
  const P = d.price?.areas ?? {}, first = d.price?.first ?? "202001", asof = d.recent[2], Q = d.quick;
  const nm = (c: string) => T(by.get(c)?.ko ?? "", S.get(c)?.en ?? by.get(c)?.ko ?? ""), sh = (c: string) => T(S.get(c)?.s ?? by.get(c)?.ko ?? "", S.get(c)?.es ?? by.get(c)?.ko ?? "");
  const CMPS: { k: Cmp; t: string }[] = [
    ...(d.price ? [{ k: "when" as const, t: T("언제 가격", "How far back") }, { k: "peak" as const, t: T("고점 대비", "From peak") }] : []),
    { k: "yoy", t: T("1년", "1 year") }, { k: "chg3", t: T("3개월", "3 months") }, ...(Q ? [{ k: "w4" as const, t: T("4주", "4 weeks") }] : [])];
  let kind: Kind = "trade", cmp = (CMPS.find((c) => c.k === store.get("kr-price:view")) ?? CMPS[0]).k, back: Cmp = cmp;
  let pick = by.has(store.get("kr-price:area") ?? "") ? store.get("kr-price:area")! : "11680";
  const open = new Set<string>();

  const val = (c: string, k: Kind = kind, m: Cmp = cmp): Val => {
    if (m === "peak" || m === "when") { const v = (m === "peak" ? P[c]?.lead?.v : P[c]?.peak?.v) ?? null; return { v, dir: v == null ? null : -1 }; }
    if (m === "w4") { const q = Q?.gu[c]?.[k]; return { v: q?.m ?? null, dir: q?.m == null ? null : q.sig, lo: q?.lo, hi: q?.hi }; }
    const t = by.get(c)?.[k], v = (m === "yoy" ? t?.yoy : t?.chg3) ?? null, r = m === "yoy" ? t?.yoyr : t?.chg3r;
    return { v, dir: v == null ? null : !r || r[0] * r[1] <= 0 ? 0 : v > 0 ? 1 : -1, lo: r?.[0], hi: r?.[1] };
  };
  const word = (v: Val) => (v.dir === 0 ? T(" (뚜렷하지 않음)", " (unclear)") : "");
  const cell = (a: Shape): Cell => {
    const none: Cell = { p: null, txt: "–", tip: `${nm(a.k)} · ${T("자료를 모으는 중", "collecting data")}` };
    if (cmp === "when") { const w = P[a.k]?.when; return w ? { p: whenPaint(w, asof), txt: whenCell(w), tip: `${nm(a.k)} · ${whenText1(w)}` } : none; }
    const x = val(a.k);
    if (x.v == null) return none;
    const st = STEP[cmp], l = level(x.v, cmp === "peak" ? st : st.slice(1));
    return { p: x.dir === 0 ? GREY : paint(cmp === "peak" ? -1 : x.v, l), txt: cmp === "peak" && x.v > -0.05 ? T("고점", "Peak") : cmp === "yoy" && Math.abs(x.v) >= 10 ? sign(x.v, 0).slice(0, -1) : f1(x.v), tip: `${nm(a.k)} ${kLab(kind)} ${sign(x.v)}${word(x)}` };
  };
  const whenText1 = (w: When) => (w.st === "below" && w.m ? T(`${mFull(w.m)} 가격`, `${mFull(w.m)} prices`) : whenCell(w));

  // 서울 25개 구 한눈에: 신고점 부근 / 2022년 뒤 어느 달 가격 / 2021년까지의 가격
  const ys = (xs: string[]) => { const y = xs.map((c) => +(P[c]!.when!.m ?? "2020").slice(0, 4)), a = Math.min(...y), b = Math.max(...y); return a === b ? T(`${a}년`, `${a}`) : T(`${a}~${b % 100}년`, `${a}–${b % 100}`); };
  const S25 = d.gu.map((g) => g.code).filter((c) => P[c]?.when), high = S25.filter((c) => P[c]!.when!.st !== "below"), low = S25.filter((c) => P[c]!.when!.st === "below");
  const later = low.filter((c) => (P[c]!.when!.m ?? "0") >= "202201"), older = low.filter((c) => !later.includes(c));
  const names = (xs: string[]) => (xs.length ? ` (${xs.slice(0, 3).map(sh).join(T("·", ", "))}${xs.length > 3 ? T(` 외 ${xs.length - 3}곳`, ` +${xs.length - 3}`) : ""})` : "");
  const topLine = S25.length ? h("p", { class: "hp-top" }, h("b", {}, T("서울 25개 구", "Seoul’s 25 districts")), " ", [
    T(`신고점 부근 ${high.length}곳`, `${high.length} near a record high`),
    later.length ? T(`${ys(later)} 가격 ${later.length}곳`, `${later.length} at ${ys(later)} prices`) : "",
    older.length ? T(`${ys(older)} 가격 ${older.length}곳`, `${older.length} at ${ys(older)} prices`) : ""].filter(Boolean).join("\u00a0· ")) : null;

  const say = (): string => ({
    peak: T("지도: 구마다 거래액이 큰 단지 5곳의 최근 90일 최저가를 2020년 뒤 최고 실거래가와 비교", "Map: lowest deal of the last 90 days in each area’s 5 biggest-selling complexes vs their record price since 2020"),
    yoy: T(`최근 3개월(${span(d.recent)})을 1년 전 같은 3개월과 비교 · 같은 단지·면적끼리`, `Last 3 months (${span(d.recent)}) vs the same months a year ago · same complex and size only`),
    chg3: T(`최근 3개월(${span(d.recent)})을 직전 3개월(${span(d.prev)})과 비교 · 같은 단지·면적끼리`, `Last 3 months (${span(d.recent)}) vs the 3 before (${span(d.prev)}) · same complex and size only`),
    w4: Q ? T(`최근 4주(${range(Q.recent)})를 직전 12주(${range(Q.base)})와 비교 · 같은 단지·면적끼리`, `Last 4 weeks (${range(Q.recent)}) vs the 12 before (${range(Q.base)}) · same complex and size only`) : "",
    when: T("고점으로 오르던 길에서 지금 값과 같았던 달 · 같은 단지·면적끼리 비교한 지수", "The month on the way up to the peak when prices matched today’s · same-home index"),
  })[cmp];

  const count = (k: Kind) => { const v = all.map((g) => val(g.code, k)); return { up: v.filter((x) => x.dir === 1).length, dn: v.filter((x) => x.dir === -1).length, un: v.filter((x) => x.dir === 0).length, na: v.filter((x) => x.dir == null).length }; };
  const big = (): (Node | string)[] => {
    if (cmp === "peak") {
      const v = all.map((g) => val(g.code).v).filter((x): x is number => x != null).sort((a, b) => a - b), n = v.length, m = n ? (v[(n - 1) >> 1] + v[n >> 1]) / 2 : 0;
      return n ? [h("div", { class: "hp-big" }, h("span", {}, T(`${n}곳 가운데 값`, `Middle of ${n} areas`)), h("b", { class: "hz-chg dn" }, `▼ ${Math.abs(m).toFixed(1)}%`))] : [];
    }
    if (cmp === "when") return [h("div", { class: "hp-sum" },
      h("div", { style: "--c:var(--hz-up);--p:15%" }, h("b", {}, T(`${high.length}곳`, `${high.length}`)), T("신고점이거나 그 부근", "at or near a record high")),
      h("div", { style: "--c:var(--hz-dn);--p:12%" }, h("b", {}, T(`${later.length}곳`, `${later.length}`)), later.length ? T(`${ys(later)} 가격${names(later)}`, `at ${ys(later)} prices${names(later)}`) : T("2022년 뒤 어느 달 가격", "at a price from 2022 on")),
      h("div", { style: "--c:var(--hz-dn);--p:28%" }, h("b", {}, T(`${older.length}곳`, `${older.length}`)), older.length ? T(`아직 ${ys(older)} 가격${names(older)}`, `still at ${ys(older)} prices${names(older)}`) : T("2021년까지의 가격", "at a price from 2021 or before"))),
      h("p", { class: "hp-meta" }, T("위 숫자는 서울 25개 구", "Counts cover Seoul’s 25 districts"))];
    const c = count(kind), q = cmp === "w4" ? Q!.seoul[kind] : null;
    return [h("div", { class: "hp-big" }, h("b", { class: "hz-chg up" }, T(`▲ ${c.up}곳`, `▲ ${c.up}`)), h("span", { class: "muted" }, T(`뚜렷하지 않음 ${c.un}곳`, `${c.un} unclear`)), h("b", { class: "hz-chg dn" }, T(`▼ ${c.dn}곳`, `▼ ${c.dn}`))),
      h("p", { class: "hp-meta" }, ...(q?.m != null ? [T("서울 전체 ", "All of Seoul "), num(h, { v: q.m, dir: q.sig }), T(` (90% 범위 ${sign(q.lo)}~${sign(q.hi)}) · `, ` (90% range ${sign(q.lo)} to ${sign(q.hi)}) · `)] : []),
        KINDS.filter((k) => k !== kind).map((k) => { const x = count(k); return `${kLab(k)} ▲${x.up} ▼${x.dn}`; }).join(" · "), c.na ? T(` · 비교할 거래가 적은 곳 ${c.na}`, ` · ${c.na} with too few deals`) : "")];
  };

  // ── 고른 곳 자세히 ──
  const kinds3 = (cells: (k: Kind) => (Node | string)[], head: string[]) => h("table", { class: "hp-tb k3" }, h("thead", {}, h("tr", {}, h("td", {}), ...head.map((t) => h("th", { scope: "col" }, t)))),
    h("tbody", {}, ...KINDS.map((k) => h("tr", k === kind ? { class: "on" } : {}, h("th", { scope: "row" }, kLab(k)), ...cells(k).map((c) => h("td", {}, c))))));
  const leadTable = (list: Lead[], pre: string, low: string, cut = list.length): Node[] => {
    const rows = list.map((x, i) => {
      const many = (x.deals?.length ?? 0) > 1, id = `hp-${pre}-${i}`, row = h("tr", {}, h("th", { scope: "row", "data-noi18n": "" }, x.n, h("small", {}, `${x.d} · `, h("span", { class: "nw" }, `${x.a}㎡`))),
        h("td", {}, many ? h("button", { type: "button", class: "hp-dlb", "aria-expanded": "false", "aria-controls": id }, eok2(x.cur), h("small", {}, T(`${x.k}건`, `${x.k} deals`), h("i", { "aria-hidden": "true" }))) : eok2(x.cur), many ? "" : h("small", {}, day(x.last))),
        h("td", {}, eok2(x.max), h("small", {}, mShort(x.maxd.replace("-", "").slice(0, 6)))), h("td", {}, num(h, { v: x.v, dir: x.v < 0 ? -1 : 0 })));
      if (!many) return [row];
      const more = x.k - x.deals!.length, box = h("tr", { class: "hp-dl", id, hidden: "" }, h("td", { colspan: "4" }, h("ol", { "aria-label": T(`${x.n} 최근 거래`, `${x.n}: recent deals`) }, ...x.deals!.map(([dt, v, fl], j) =>
        h("li", j ? {} : { class: "low" }, h("b", {}, eok2(v)), h("span", {}, `${day(dt)}${fl != null ? T(` · ${fl}층`, ` · fl ${fl}`) : ""}`)))), more > 0 ? h("small", {}, T(`싼 것부터 ${x.deals!.length}건 · 그 밖에 ${more}건`, `${x.deals!.length} lowest shown · ${more} more`)) : ""));
      row.querySelector("button")!.addEventListener("click", (e) => { box.hidden = !box.hidden; (e.currentTarget as HTMLElement).setAttribute("aria-expanded", String(!box.hidden)); });
      return [row, box];
    });
    const body = h("tbody", {}, ...rows.slice(0, cut).flat()), tb = h("table", { class: "hp-tb lead" }, h("thead", {}, h("tr", {}, ...[T("단지", "Complex"), low, T("최고 거래", "Record"), T("차이", "Gap")].map((x) => h("th", { scope: "col" }, x)))), body);
    if (rows.length <= cut) return [tb];
    const b = h("button", { type: "button", class: "hp-mb" }, T(`${rows.length}곳까지 보기`, `Show all ${rows.length}`));
    b.addEventListener("click", () => { body.append(...rows.slice(cut).flat()); b.remove(); (rows[cut][0].querySelector("button") as HTMLElement | null)?.focus({ preventScroll: true }); });
    return [tb, b];
  };
  const detail = (): (Node | string)[] => {
    const g = by.get(pick)!, p = P[pick], t = g[kind], out: (Node | string)[] = [];
    if (cmp === "peak") {
      const list = p?.lead?.list ?? [], drop = p?.drop ?? [];
      if (!p || !(list.length || drop.length)) return [h("p", { class: "hp-p" }, T("최근 거래가 적어 비교할 단지가 모자라요.", "Too few recent deals to compare."))];
      if (drop.length) out.push(h("h3", { class: "hp-h3" }, T("📉 가장 많이 내린 단지", "📉 Biggest falls")), ...leadTable(drop, "dr", T("최근 최저가", "Recent low"), 5),
        h("p", { class: "hp-meta" }, T("최고가를 찍은 뒤 최근 90일(거래가 없으면 180일)에 팔린 가장 싼 거래와 비교 · 전용 40㎡ 이상 · 같은 집 시세와 20% 넘게 동떨어진 한 건은 빼요.",
          "Lowest deal in the last 90 days (180 if none) after the record price · 40㎡ and up · one-off deals more than 20% away from similar sales are left out.")));
      if (list.length) out.push(h("h3", { class: "hp-h3" }, T("🔁 거래 많은 단지", "🔁 Most traded")), ...leadTable(list, "dl", T("90일 최저가", "90-day low")));
      out.push(h("p", { class: "hp-meta" }, T("건수를 누르면 거래마다 금액·계약일·층이 나와요.", "Tap the number of deals to see each price, date and floor.")));
      if (p.peak.v < 0) out.push(h("p", { class: "hp-meta" }, T(`이 구 아파트 전체 지수로는 고점(${mFull(p.peak.m)})보다 ${sign(p.peak.v)}예요. 위 표는 단지마다 최저가와 최고가를 견줘서 더 크게 나와요.`,
        `Across all apartments here, the index is ${sign(p.peak.v)} from its peak (${mFull(p.peak.m)}). The tables compare the lowest deal with the highest, so gaps look bigger.`)));
      else out.push(h("p", { class: "hp-meta" }, T("이 구 아파트 전체 지수로는 지금이 고점이에요. 위 표는 단지마다 최저가와 최고가를 견줘서 차이가 나와요.", "Across all apartments here, the index is at its peak now. The tables compare the lowest deal with the highest, so gaps remain.")));
      return out;
    }
    if (cmp === "when") {
      if (!p?.when) return [h("p", { class: "hp-p" }, T("2020년부터의 거래를 모으는 중이라 며칠 뒤에 나와요.", "Still collecting deals back to 2020 — check back in a few days."))];
      out.push(...whenCard(h, nm(pick), p.when, p.peak, p.ix, first, "202001"));
      if (p.rec) {
        const r = Math.round((p.rec.hi / p.rec.n) * 100), f = Math.round((p.rec.lo / p.rec.n) * 100);
        out.push(h("div", { class: "hp-rec", role: "img", "aria-label": T(`신고가 ${r}%, 최고가보다 10% 넘게 낮음 ${f}%`, `Record highs ${r}%, more than 10% below the record ${f}%`) }, h("i", { class: "up", style: `width:${r}%` }), h("i", { style: `width:${100 - r - f}%` }), h("i", { class: "dn", style: `width:${f}%` })),
          h("div", { class: "hp-recl" }, h("span", {}, T("신고가 ", "Record highs "), h("b", {}, `${r}%`)), h("span", {}, T("최고가보다 10% 넘게 낮음 ", "Over 10% below record "), h("b", {}, `${f}%`))),
          h("p", { class: "hp-meta" }, T(`최근 3개월에 팔린 ${p.rec.n.toLocaleString()}건을 같은 단지·같은 면적의 예전 최고가와 비교${p.rec.n < 50 ? " (거래가 적어 흔들림이 커요)" : ""}`,
            `${p.rec.n.toLocaleString()} deals in the last 3 months vs the earlier record for the same complex and size${p.rec.n < 50 ? " (few deals, so noisy)" : ""}`)));
      }
      return out;
    }
    if (cmp === "w4") return [kinds3((k) => { const q = Q!.gu[pick]?.[k]; return q?.m == null ? ["–", T("비교할 거래가 적음", "too few deals"), "–"] : [num(h, val(pick, k, "w4")), `${f1(q.lo!)} ~ ${f1(q.hi!)}`, `▲${q.up} ▼${q.dn}`]; },
      [T("최근 4주", "4 weeks"), T("90% 범위", "90% range"), T("오른·내린 단지", "Up · down")]),
      h("p", { class: "hp-meta" }, T("범위가 0을 걸치면 뚜렷하지 않은 것으로 봐요(회색). 거래가 몇 건뿐인 구는 범위가 넓어요.", "If the range crosses 0 the move is unclear (grey). Areas with only a few deals have wide ranges."))];
    out.push(kinds3((k) => [won(k, g[k].now), num(h, val(pick, k, "chg3")), num(h, val(pick, k, "yoy"))], [T("84㎡ 환산", "Per 84㎡"), T("3개월", "3 months"), T("1년", "1 year")]));
    const v = val(pick), rg = v.lo != null && v.hi != null ? T(` · 90% 범위 ${f1(v.lo)}~${f1(v.hi)}`, ` · 90% range ${f1(v.lo)} to ${f1(v.hi)}`) : "";
    const line = kind === "trade" && p?.ix
      ? trendLine(h, p.ix.map((_, i) => `${2020 + Math.floor(i / 12)}${String((i % 12) + 1).padStart(2, "0")}`), p.ix, { label: T(`${nm(pick)} 매매 지수 흐름`, `${nm(pick)} sale price index`), tip: (_m, x) => vsNow(x), peak: p.ix.reduce<number>((a, x, i) => (x != null && (p.ix[a] == null || x > p.ix[a]!) ? i : a), 0) })
      : trendLine(h, t.series.map((x) => x[0]), t.series.map((x) => x[1]), { label: T(`${nm(pick)} ${kLab(kind)} 흐름`, `${nm(pick)} ${kLab(kind)} trend`), tip: (_m, x) => won(kind, x) });
    if (line) out.push(line);
    out.push(h("p", { class: "hp-meta" }, T(`최근 3개월 ${kLab(kind)} ${t.n3.toLocaleString()}건${rg}`, `${t.n3.toLocaleString()} ${kLab(kind).toLowerCase()} deals in the last 3 months${rg}`)));
    return out;
  };

  // ── 접힌 칸들 ──
  const rank = () => {
    const rows: (RankRow & { o: number })[] = all.map((g) => {
      const c = g.code, x = val(c), w = P[c]?.when;
      if (cmp === "when") return { k: c, name: sh(c), v: x.v, txt: w ? whenCell(w) : "–", cls: w?.st === "below" ? "dn" : w ? "up" : "na", sub: x.v == null ? "" : sign(x.v), o: !w ? -1 : w.st === "new" ? 3e6 : w.st === "near" ? 2e6 : +(w.m ?? 0) };
      return { k: c, name: sh(c), v: x.v, txt: x.v == null ? "–" : sign(x.v), lo: x.lo, hi: x.hi, cls: cls(x), sub: cmp === "peak" || cmp === "w4" ? "" : won(kind, g[kind].now), o: x.v ?? -1e9 };
    });
    rows.sort((a, b) => b.o - a.o || (b.v ?? -99) - (a.v ?? -99));
    return [h("p", { class: "hp-meta" }, cmp === "when" ? T("막대와 오른쪽 숫자 = 2020년 뒤 고점과의 차이", "Bar and right-hand number = gap from the peak since 2020") : cmp === "peak" ? "" : T("가는 선 = 90% 범위", "Thin line = 90% range")),
      rankList(h, rows, pick, (k) => { choose(k); root.scrollIntoView({ behavior: "smooth", block: "start" }); }, T("지역 순위", "Areas ranked"))];
  };
  const quad = (): (Node | string)[] => {
    const pts = all.map((g) => ({ c: g.code, x: val(g.code, "trade"), y: val(g.code, "jeonse") })).filter((p) => p.x.v != null && p.y.v != null), W = 340, Hh = 260, L = 26, R = 10, Tp = 12, B = 26, sl = kLab("trade"), je = kLab("jeonse");
    const ext = (q: "x" | "y") => { const v = pts.map((p) => p[q].v!), M = Math.max(1, ...v.map(Math.abs)); return [Math.min(Math.min(...v) * 1.15, -0.28 * M), Math.max(Math.max(...v) * 1.15, 0.28 * M)] as const; };
    const [x0, x1] = ext("x"), [y0, y1] = ext("y"), X = (v: number) => L + ((v - x0) / (x1 - x0)) * (W - L - R), Y = (v: number) => Tp + ((y1 - v) / (y1 - y0)) * (Hh - Tp - B);
    const s = svgEl("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "sh-quad", role: "img", "aria-label": T("구별 매매 변화(가로)와 전세 변화(세로)", "Sale change (across) and jeonse change (up) by area") }), tx = (x: number, y: number, c: string, t: string, an = "start") => svgEl("text", { x, y, class: c, "text-anchor": an }, t);
    s.append(svgEl("rect", { x: X(0), y: Tp, width: W - R - X(0), height: Y(0) - Tp, class: "q both-up" }), svgEl("rect", { x: L, y: Y(0), width: X(0) - L, height: Hh - B - Y(0), class: "q both-dn" }),
      svgEl("line", { x1: L, x2: W - R, y1: Y(0), y2: Y(0), class: "ax0" }), svgEl("line", { x1: X(0), x2: X(0), y1: Tp, y2: Hh - B, class: "ax0" }),
      tx(W - R - 2, Tp + 11, "ql up", `${sl}↑ ${je}↑`, "end"), tx(L + 2, Tp + 11, "ql", `${sl}↓ ${je}↑`), tx(W - R - 2, Hh - B - 5, "ql", `${sl}↑ ${je}↓`, "end"), tx(L + 2, Hh - B - 5, "ql dn", `${sl}↓ ${je}↓`),
      tx((L + W - R) / 2, Hh - 6, "axl", T(`매매 변화 → (${sign(x0, 0)} ~ ${sign(x1, 0)})`, `Sale change → (${sign(x0, 0)} to ${sign(x1, 0)})`), "middle"), svgEl("text", { x: 10, y: (Tp + Hh - B) / 2, class: "axl", "text-anchor": "middle", transform: `rotate(-90 10 ${(Tp + Hh - B) / 2})` }, T(`전세 변화 → (${sign(y0, 0)} ~ ${sign(y1, 0)})`, `Jeonse change → (${sign(y0, 0)} to ${sign(y1, 0)})`)));
    const used: number[][] = [[W - R - 70, Tp, W - R, Tp + 14], [L, Tp, L + 70, Tp + 14], [W - R - 70, Hh - B - 17, W - R, Hh - B], [L, Hh - B - 17, L + 70, Hh - B]];   // 네 모서리 글씨 자리
    for (const p of pts.sort((a, b) => Math.abs(b.x.v!) + Math.abs(b.y.v!) - Math.abs(a.x.v!) - Math.abs(a.y.v!))) {
      const cx = X(p.x.v!), cy = Y(p.y.v!), n = sh(p.c), c = svgEl("circle", { cx, cy, r: 4.5, class: `dot ${p.x.dir === 1 && p.y.dir === 1 ? "up" : p.x.dir === -1 && p.y.dir === -1 ? "dn" : "mix"}` });
      c.append(svgEl("title", {}, `${nm(p.c)} ${sl} ${sign(p.x.v)} · ${je} ${sign(p.y.v)}`)); c.addEventListener("click", () => choose(p.c)); s.append(c);
      const bx = [cx + 5, cy - 15, cx + 7 + n.length * (isEN() ? 6 : 10), cy - 2];
      if (bx[2] < W && !used.some((u) => bx[0] < u[2] && bx[2] > u[0] && bx[1] < u[3] && bx[3] > u[1])) { used.push(bx); s.append(tx(cx + 6, cy - 5, "dl", n)); }
    }
    return [s as unknown as Node, h("p", { class: "hp-meta" }, T("오른쪽 위는 매매·전세가 함께 오르는 곳, 왼쪽 아래는 함께 내리는 곳이에요. 회색 점은 둘 중 하나라도 방향이 뚜렷하지 않거나 엇갈리는 곳이에요.",
      "Top right: sale and jeonse both rising. Bottom left: both falling. Grey dots: mixed, or at least one is unclear."))];
  };
  const notes = (): (Node | string)[] => [h("ul", { class: "hz-notes" }, ...[
    T("값의 변화는 같은 집(단지와 전용면적이 같은 집)끼리만 비교해요. 두 시기에 모두 팔린 집이 값을 정하고 층 차이는 따로 빼서, 그달에 비싼 집이 많이 팔렸는지에 흔들리지 않아요.",
      "Changes compare the same home only (same complex and floor area). Homes sold in both periods set the number and floor differences are removed, so it doesn’t swing with whether pricey homes happened to sell."),
    T("90% 범위가 0을 걸치면 '뚜렷하지 않음'(회색)이에요. 우연한 흔들림과 구별되지 않는다는 뜻이지 그대로라는 뜻은 아니에요.", "If the 90% range crosses 0 it’s ‘unclear’ (grey): the move can’t be told apart from noise, which is not the same as unchanged."),
    T("고점 대비는 구마다 최근 3년 거래액이 가장 큰 단지 5곳에서, 거래가 가장 많은 면적(전용 59~85㎡)의 최근 90일 최저 거래가(4층 이상)를 2020년 뒤 최고 실거래가와 견준 뒤 가운데 값을 써요. 급매 한 건으로도 크게 움직일 수 있어요.",
      "‘From peak’ takes the 5 complexes with the largest sales value over 3 years, compares the lowest deal of the last 90 days (most-traded size of 59–85㎡, 4th floor and up) with the highest deal since 2020, and shows the middle one. A single urgent sale can move it a lot."),
    T(`많이 내린 단지는 구 안의 모든 단지에서, 최고가를 찍은 뒤에 나온 최근 최저가가 최고가보다 가장 많이 낮은 순서예요. 같은 면적 거래가 2020년 뒤 8건 이상인 집만 보고, 동떨어진 한 건은 가족 간 거래나 신고 실수일 수 있어 빼요.${d.price?.silv ? " 등기 전 단지의 분양권·입주권 거래도 넣었어요." : " 등기 전에 분양권·입주권으로 신고된 거래는 아직 없어서, 새 아파트의 최고가는 실제보다 낮을 수 있어요."}`,
      `‘Biggest falls’ ranks every complex in the area by how far the lowest recent deal after the record sits below it. Only sizes with 8+ deals since 2020 count, and one-off outliers (family sales, typing errors) are dropped.${d.price?.silv ? " Pre-registration rights deals are included." : " Pre-registration rights deals are not included yet, so records for brand-new complexes may be too low."}`),
    T("언제 가격은 2020년부터 만든 구별 지수에서, 고점으로 오르던 길에 지금 값과 같았던 달이에요. 고점과의 차이가 1% 안이거나 오차 안이면 신고점 부근으로 봐요.",
      "‘How far back’ uses each area’s index since 2020: the month on the way up to the peak when the index equalled today’s. Within 1% or the margin of error counts as near the high."),
    T("신고가 비율은 2020년 뒤 예전 거래가 5건 이상 있는 집만 세요.", "The share of record highs counts only homes with at least 5 earlier deals since 2020."),
    T(`매매는 해제·직거래를, 전월세는 갱신 계약을 빼요. 월세는 보증금에 연 ${+((d.conv ?? 0.05) * 100).toFixed(1)}%를 적용해 더한 환산 월세예요. 84㎡ 환산 값은 전용 50~100㎡ 거래의 중간값이에요.`,
      `Sales exclude cancelled and direct deals; rentals exclude renewals. Monthly rent adds the deposit at an assumed ${+((d.conv ?? 0.05) * 100).toFixed(1)}% a year. Per-84㎡ values are medians of 50–100㎡ deals.`),
    T(`물가를 빼지 않은 금액이에요. 계약 후 30일 안에 신고하면 되니 ${mOnly(d.provisional)} 숫자는 아직 바뀌는 잠정치예요. 매일 아침(한국 06:41)에 다시 계산해요.`,
      `Not adjusted for inflation. Deals can be reported up to 30 days after signing, so ${mOnly(d.provisional)} is provisional. Recalculated every morning (06:41 Korea time).`),
    T("참고용 통계예요. 집을 사고파는 결정에 대한 조언이 아니에요.", "For reference only. Not advice on buying or selling a home."),
  ].map((x) => h("li", {}, x))),
    h("p", { class: "hp-meta" }, T(`${d.updated.slice(0, 10)} 갱신 · `, `Updated ${d.updated.slice(0, 10)} · `), ...src(h, d.sources.map((x, i) => ({ url: x.url, label: i ? T("국토교통부 전월세 실거래가", "MOLIT rental transactions") : T("국토교통부 매매 실거래가", "MOLIT sale transactions") })))),
    shp ? h("p", { class: "hp-meta", lang: "ko", "data-noi18n": "" }, `${T("지도", "Map")}: ${shp.credit}`) : ""];

  // ── 그리기 ──
  const root = h("section", { class: "costs hp-card", "aria-labelledby": "hp-kr-t" }), kindBox = h("div", {}), cmpBox = h("div", {}), body = h("div", {}), dt = h("div", { class: "hp-dt" });
  let map: { el: SVGElement; pick: (k: string) => void } | null = null;
  // 목록은 서울·경기로 나눠 각각 가나다순 (영어 화면은 ABC순)
  const byName = (gs: Gu[], g: string) => gs.map((x) => ({ k: x.code, t: nm(x.code), g })).sort((a, b) => a.t.localeCompare(b.t, isEN() ? "en" : "ko"));
  const drawDetail = () => dt.replaceChildren(areaSelect(h, [...byName(d.gu, T("서울", "Seoul")), ...byName(d.gg ?? [], T("경기", "Gyeonggi"))], pick, choose), ...detail());
  function choose(k: string): void {
    pick = k; store.set("kr-price:area", k); map?.pick(k); drawDetail();
    root.querySelectorAll<HTMLElement>(".hp-rk .sh-row").forEach((e) => e.classList.toggle("pick", e.dataset.k === k));
  }
  const setCmp = (k: Cmp) => { cmp = back = k; store.set("kr-price:view", k); draw(); };
  const setKind = (k: Kind) => { kind = k; cmp = k !== "trade" && (back === "peak" || back === "when") ? "chg3" : back; draw(); };   // 전세·월세는 2020년부터의 지수가 없음
  function draw(): void {
    const only = kind === "trade" ? undefined : T("매매만 볼 수 있어요", "Sale prices only");
    kindBox.replaceChildren(chipRow(h, T("가격 종류", "Price type"), KINDS.map((k) => ({ k, t: kLab(k) })), kind, (k) => setKind(k as Kind)));
    cmpBox.replaceChildren(chipRow(h, T("비교 기준", "Compare with"), CMPS.map((c) => ({ ...c, off: c.k === "peak" || c.k === "when" ? only : undefined })), cmp, (k) => setCmp(k as Cmp)));
    map = shp ? shapeMap({ w: shp.w, h: shp.h, areas: shp.areas.filter((a) => by.has(a.k)), label: T("서울·경기 37곳 지도", "Map of 37 areas in Seoul and Gyeonggi"), pick, on: choose, cell, name: mapName, size: zoom }) : null;
    const used = new Set(all.map((g) => P[g.code]?.when).filter((w): w is When => !!w).map((w) => whenCls(w, asof)));
    const leg = cmp === "when" ? whenLegend(h, used, asof, T("2020년 1월보다 낮음", "Below Jan 2020")) : stepBar(h, cmp === "peak", STEP[cmp], cmp === "peak" ? T("색이 강할수록 고점에서 멀어요", "Stronger colour = further below the peak") : T("가운데 회색 = 방향이 뚜렷하지 않음", "Grey in the middle = direction unclear"));
    drawDetail();
    const wk = cmp === "w4" && Q ? weeklyLine(h, "서울", { trade: "매매", jeonse: "전세", wolse: "월세" }[kind], Q.line[kind] ?? [], Q.weeks, range(Q.wbase)) : null;
    body.replaceChildren(h("p", { class: "hp-meta hp-say" }, say()), ...big(),
      h("div", { class: "hp-mw" }, h("div", {}, map ? (map.el as unknown as Node) : "", map ? leg : ""), dt), wk ?? "",
      fold(h, open, "rank", T("📊 37곳 순위로 보기", "📊 All 37 areas ranked"), rank),
      cmp === "yoy" || cmp === "chg3" ? fold(h, open, "quad", T("🧭 매매와 전세가 같은 방향인가", "🧭 Do sale and jeonse move together?"), quad) : "",
      fold(h, open, "notes", T("ⓘ 계산 방법과 자료", "ⓘ Method and sources"), notes));
  }
  if (!shp) open.add("rank");
  draw();
  root.append(h("div", { class: "board-head" }, h("h2", { id: "hp-kr-t" }, T("🗺️ 서울·경기 아파트값 지도", "🗺️ Seoul & Gyeonggi apartment prices")), h("span", { class: "board-meta" }, T(`국토교통부 실거래가 · ${day(d.asof)}까지`, `MOLIT deals to ${day(d.asof)}`))),
    topLine ?? "", kindBox, cmpBox, body);
  return root;
}

// ── 금액대별 한 달 변화 ──
function bandCard(h: H, b: NonNullable<Seoul["bands"]>, prov: string): HTMLElement | null {
  const regs = Object.keys(b.reg).filter((r) => b.reg[r]?.rows.length), ms = b.months.slice(1);
  if (!regs.length) return null;
  const EN: Record<string, string> = { 서울: "Seoul", 경기: "Gyeonggi", 부산: "Busan" }, eok = (x: number) => (x / 10).toFixed(1).replace(/\.0$/, "");
  const name = (r: Band["rows"][0]) => (r.lo == null ? T("전체", "All") : !r.lo ? T(`${r.hi}억 미만`, `< ₩${eok(r.hi!)}b`) : r.hi == null ? T(`${r.lo}억 이상`, `₩${eok(r.lo)}b +`) : T(`${r.lo}~${r.hi}억`, `₩${eok(r.lo)}–${eok(r.hi)}b`));
  let reg = regs[0];
  const chips = h("div", {}), body = h("div", {});
  const draw = () => {
    chips.replaceChildren(chipRow(h, T("지역", "Region"), regs.map((r) => ({ k: r, t: T(r, EN[r] ?? r) })), reg, (k) => { reg = k; draw(); }));
    const rows = b.reg[reg]!.rows, li = ms[ms.length - 1] === prov ? ms.length - 2 : ms.length - 1;   // 문장은 신고가 끝난 달로
    const c = rows.filter((r) => r.lo != null && r.d[li] != null && !r.un[li]).sort((x, y) => y.d[li]! - x.d[li]!), top = c[0], bot = c[c.length - 1];
    const parts = [top && top.d[li]! > 0 ? T(`${name(top)}이 ${sign(top.d[li])}로 가장 많이 오름`, `${name(top)} rose most (${sign(top.d[li])})`) : "", bot && bot.d[li]! < 0 ? T(`${name(bot)}이 ${sign(bot.d[li])}로 가장 많이 내림`, `${name(bot)} fell most (${sign(bot.d[li])})`) : ""].filter(Boolean);
    body.replaceChildren(parts.length ? h("p", { class: "hp-top" }, h("b", {}, `${mOnly(ms[li])}`), " ", parts.join(" · ")) : "",
      heat(h, ms.map((m) => ({ t: mOnly(m), sub: m === prov ? T("진행 중", "so far") : m.endsWith("01") ? T(`${m.slice(2, 4)}년`, m.slice(0, 4)) : undefined, go: m === prov })),
        rows.map((r) => ({ name: name(r), all: r.lo == null, d: r.d, un: (i) => !!r.un[i] })), [0.5, 1, 2, 3], isEN() ? 74 : 62, T(`${reg} 금액대별 한 달 변화`, `${EN[reg] ?? reg}: monthly change by price band`)),
      heatLegend(h, T("회색 글자 = 방향이 뚜렷하지 않음", "Grey = direction unclear")));
  };
  draw();
  return h("section", { class: "costs hp-card" }, h("h2", { class: "hp-h2" }, T("💰 금액대별 한 달 변화 (%)", "💰 Monthly change by price band (%)")),
    h("p", { class: "hp-meta" }, T("앞 달보다 얼마나 움직였나 · 실거래 · 같은 단지·면적끼리", "Change from the month before · actual deals · same complex and size only")), chips, body);
}
