// 뉴질랜드 탭 '📈 NZ 주식' 칩: 마켓 레이더(Whale_Radar) NZ 주식 자료의 요약
// 자료: ../Whale_Radar/data/nz.json (Whale_Radar scripts/build_nz.py, 평일 NZX 장 초반에 전 거래일 종가로 갱신 — 같은 GitHub Pages 사이트)
// 지수·배당 높은 순·1년 총수익 상위·다가오는 배당락(예상)·세계 경쟁력 기업만 짧게 보여 주고, 정렬·필터·종목 상세는 마켓 레이더 NZ 탭에서.

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
type Kid = string | Node | null | undefined;

interface Dv { dy: number; fq?: string; dn?: number; chg?: number | null; ld?: number; lx?: string; nx?: [string, number][]; dys?: number }
interface Row {
  t: string; y: string; n: string; k: string; s: string; ds: string; ds_en?: string; p: number; d: string;
  /** 총수익 % [1일, 30일, 90일, 180일, 올해, 1년, 3년, 5년] (배당 재투자) */ r: (number | null)[];
  /** [1년 주가 수익률, 3년 주가 수익률] */ pr?: (number | null)[];
  tv: number; dv?: Dv; g?: number; st?: unknown; gl?: unknown;
}
export interface NzStocks {
  generated_at: string; as_of: string;
  index?: { n: string; p: number; d: string; r: (number | null)[]; sp?: number[] };
  rules?: { min_turnover_rank?: number }; rows: Row[];
}

const isEN = (): boolean => !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;
const T = (ko: string, en: string) => (isEN() ? en : ko);
const MON_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** 마켓 레이더 NZ 주식 탭 (같은 사이트의 다른 앱) */
export const NZ_APP = "../Whale_Radar/#nz";

let cache: Promise<NzStocks | null> | null = null;
export function loadNzStocks(): Promise<NzStocks | null> {
  cache ??= fetch("../Whale_Radar/data/nz.json", { cache: "no-cache" })
    .then((r) => (r.ok ? (r.json() as Promise<NzStocks>) : null))
    .then((d) => (d && Array.isArray(d.rows) && d.rows.length ? d : null))
    .catch(() => null)
    .then((d) => { if (!d) cache = null; return d; }); // 실패하면 다음에 칩을 누를 때 다시 받기
  return cache;
}

const isoLocal = (t: Date) => `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
const md = (iso: string) => (isEN() ? `${MON_EN[+iso.slice(5, 7) - 1]} ${+iso.slice(8, 10)}` : `${+iso.slice(5, 7)}월 ${+iso.slice(8, 10)}일`);
const sign = (v: number, d = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`;
const dirCls = (v: number | null | undefined) => (v == null ? "" : Math.abs(v) < 0.05 ? "flat" : v > 0 ? "up" : "dn");
/** 오르면 빨강 ▲ · 내리면 파랑 ▼ (부동산 칩과 같은 한국 시세표 관례) */
const chg = (h: H, v: number | null | undefined, d = 1): HTMLElement =>
  h("span", { class: `hz-chg ${dirCls(v)}` }, v == null ? "–" : `${Math.abs(v) < 0.05 ? "" : v > 0 ? "▲ " : "▼ "}${sign(v, d)}`);
const cents = (a: number) => (a >= 1 ? `NZ$${a.toFixed(2)}` : `${+(a * 100).toFixed(a >= 0.1 ? 1 : 2)}¢`);
const FQ: Record<string, [string, string]> = { w: ["주배당", "Weekly"], m: ["월배당", "Monthly"], q: ["분기배당", "Quarterly"], h: ["반기배당", "Half-yearly"], a: ["연배당", "Annual"] };
const fqLabel = (dv?: Dv) => (!dv?.fq ? "" : dv.dn === 3 || dv.dn === 5 ? T(`연 ${dv.dn}회`, `${dv.dn}× a year`) : FQ[dv.fq] ? T(FQ[dv.fq][0], FQ[dv.fq][1]) : "");
const median = (xs: number[]) => { const s = [...xs].sort((a, b) => a - b), m = s.length >> 1; return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : null; };

function tile(h: H, label: string, value: Kid | Kid[], sub: Kid | Kid[], note?: string): HTMLElement {
  const kids = (x: Kid | Kid[]) => (Array.isArray(x) ? x : [x]).filter((k) => k != null && k !== "") as (string | Node)[];
  return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, label), h("b", { class: "hz-tv" }, ...kids(value)), h("span", { class: "hz-ts" }, ...kids(sub)),
    note ? h("span", { class: "hz-tn" }, note) : null);
}

/** 한 줄: 순위 · 티커+이름(+작은 설명) · 오른쪽 값 */
function row(h: H, rk: string, r: Row, sub: Kid[], value: Kid, valueSub?: string): HTMLElement {
  return h("li", { class: "nzs-row" },
    h("span", { class: "nzs-rk" }, rk),
    h("span", { class: "nzs-nm" }, h("b", {}, h("span", { class: "nzs-tk" }, r.t), r.n), h("small", {}, ...(sub.filter((k) => k != null && k !== "") as (string | Node)[]))),
    h("span", { class: "nzs-v" }, value, valueSub ? h("small", {}, valueSub) : null));
}

function list(h: H, title: string, note: string, items: HTMLElement[], empty: string, cls = ""): HTMLElement {
  return h("section", { class: `nzs-list${cls ? " " + cls : ""}` }, h("h3", {}, title), h("p", {}, note),
    items.length ? h("ol", {}, ...items) : h("p", { class: "muted" }, empty));
}

export function nzStocksView(h: H, d: NzStocks): HTMLElement {
  const minTv = d.rules?.min_turnover_rank ?? 50000;
  // 거래가 충분하고 정상 거래 중인 개별 종목만 (ETF·거래 정지·시세 오류·거래 적은 종목 제외)
  const ok = (r: Row) => r.k !== "e" && !r.st && !r.gl && r.tv >= minTv;
  const dsOf = (r: Row) => (isEN() && r.ds_en ? r.ds_en : r.ds);
  const ix = d.index, ixR = (i: number) => ix?.r?.[i] ?? null;

  const divPool = d.rows.filter((r) => ok(r) && r.dv && r.dv.dy >= 2);
  // 요약 목록은 '꾸준한' 고배당만: 배당을 10% 넘게 줄였거나 1년 주가가 10% 넘게 떨어진 종목은 뺌 (전체는 마켓 레이더)
  const shaky = (r: Row) => (r.dv!.chg != null && r.dv!.chg <= -10) || (r.pr?.[0] != null && r.pr[0]! <= -10);
  const divTop = divPool.filter((r) => !shaky(r)).sort((a, b) => b.dv!.dy - a.dv!.dy).slice(0, 5);
  const nShaky = divPool.filter(shaky).length;
  const retPool = d.rows.filter((r) => ok(r) && r.r[5] != null);
  const retTop = [...retPool].sort((a, b) => b.r[5]! - a.r[5]!).slice(0, 5);
  const today = isoLocal(new Date()), in30 = isoLocal(new Date(Date.now() + 30 * 864e5));
  const ups = d.rows.filter((r) => ok(r) && r.dv?.nx?.length)
    .flatMap((r) => r.dv!.nx!.filter(([dt, a]) => typeof dt === "string" && dt >= today && a > 0).map(([dt, a]) => ({ r, dt, a })))
    .sort((a, b) => a.dt.localeCompare(b.dt));
  const ups30 = ups.filter((u) => u.dt <= in30);
  const glob = d.rows.filter((r) => r.g).sort((a, b) => a.g! - b.g!);
  const yMed = median(divPool.map((r) => r.dv!.dy));
  const nHalf = divPool.filter((r) => r.dv!.fq === "h").length;
  const beat1y = ixR(5) != null ? retPool.filter((r) => r.r[5]! > ixR(5)!).length : null;
  const ageDays = Math.round((Date.parse(today) - Date.parse(d.as_of)) / 864e5);

  const tiles = [
    ix ? tile(h, ix.n || "S&P/NZX 50", ix.p.toLocaleString("en-NZ", { maximumFractionDigits: 0 }), [T("1일 ", "1 day "), chg(h, ixR(0)), T(" · 1년 ", " · 1 year "), chg(h, ixR(5))],
      T(`올해 ${ixR(4) == null ? "–" : sign(ixR(4)!)} · 5년 ${ixR(7) == null ? "–" : sign(ixR(7)!)} (배당 재투자)`, `YTD ${ixR(4) == null ? "–" : sign(ixR(4)!)} · 5 years ${ixR(7) == null ? "–" : sign(ixR(7)!)} (dividends reinvested)`)) : null,
    yMed != null ? tile(h, T("배당주 연배당률 (가운데 값)", "Dividend yield (median)"), `${yMed.toFixed(1)}%`,
      T(`연 2% 이상 ${divPool.length}종목`, `${divPool.length} stocks yielding 2%+`), nHalf ? T(`그중 ${nHalf}종목이 반기배당 — NZ는 1년에 두 번이 보통`, `${nHalf} pay half-yearly — twice a year is typical in NZ`) : undefined) : null,
    tile(h, T("30일 안 배당락 (예상)", "Ex-dividend in 30 days (est.)"), T(`${ups30.length}종목`, `${ups30.length}`),
      ups[0] ? T(`가장 가까운 날 ${md(ups[0].dt)} · ${ups[0].r.t}`, `Next: ${md(ups[0].dt)} · ${ups[0].r.t}`) : T("예정된 배당락 없음", "None scheduled")),
    beat1y != null ? tile(h, T("1년 성적이 지수보다 좋은 종목", "Beat the index over 1 year"), `${beat1y}/${retPool.length}`,
      T(`NZX 50 ${sign(ixR(5)!)}보다 높은 총수익`, `Total return above NZX 50's ${sign(ixR(5)!)}`)) : null,
  ].filter(Boolean) as HTMLElement[];

  const divRows = divTop.map((r, i) => {
    const dv = r.dv!, p1 = r.pr?.[0], warn: Kid[] = [];
    if (dv.dys) warn.push(h("span", { class: "nzs-warn" }, T(`특별 +${dv.dys.toFixed(1)}%`, `Special +${dv.dys.toFixed(1)}%`)));
    if (p1 != null && p1 < 0) warn.push(h("span", { class: "nzs-warn" }, T(`1년 주가 ${sign(p1, 0)}`, `Price ${sign(p1, 0)} 1y`)));
    return row(h, String(i + 1), r, [fqLabel(dv) ? h("span", { class: "nzs-fq" }, fqLabel(dv)) : null, ...warn, dsOf(r)], `${dv.dy.toFixed(1)}%`,
      r.r[5] != null ? T(`1년 총수익 ${sign(r.r[5]!)}`, `1y total ${sign(r.r[5]!)}`) : undefined);
  });
  const retRows = retTop.map((r, i) => {
    const v = r.r[5]!, gap = ixR(5) != null ? v - ixR(5)! : null;
    return row(h, String(i + 1), r, [gap != null ? T(`지수보다 ${sign(gap).replace("%", "%p")} · `, `${sign(gap).replace("%", " pts")} vs index · `) : null, dsOf(r)], chg(h, v),
      r.dv && r.dv.dy >= 2 ? T(`배당 ${r.dv.dy.toFixed(1)}%`, `Yield ${r.dv.dy.toFixed(1)}%`) : undefined);
  });
  const upRows = ups.slice(0, 5).map((u) => row(h, md(u.dt), u.r, [fqLabel(u.r.dv) ? h("span", { class: "nzs-fq" }, fqLabel(u.r.dv)) : null, T(`연배당률 ${u.r.dv!.dy.toFixed(1)}%`, `Yield ${u.r.dv!.dy.toFixed(1)}%`)],
    cents(u.a), T("주당 (예상)", "per share (est.)")));
  const globRows = glob.slice(0, 5).map((r, i) => row(h, String(i + 1), r, [dsOf(r)], chg(h, r.r[7]), T("5년 총수익", "5y total")));

  const more = h("a", { class: "hz-more nzs-more", href: NZ_APP }, T("마켓 레이더 NZ 주식 탭에서 전체 보기 →", "See everything in Market Radar's NZ tab →"));
  return h("section", { class: "costs hz-sum nzs", "aria-labelledby": "nzs-t" },
    h("div", { class: "board-head" }, h("h2", { id: "nzs-t" }, T("📈 NZ 주식 한눈에", "📈 NZ stocks at a glance")),
      h("span", { class: "board-meta" }, T(`NZX ${md(d.as_of)} 종가`, `NZX close ${md(d.as_of)}`))),
    ageDays > 5 ? h("p", { class: "nzs-stale" }, T(`자료가 ${ageDays}일 지났어요. 마켓 레이더 갱신이 멈췄을 수 있어요.`, `This data is ${ageDays} days old — Market Radar may not be updating.`)) : null,
    h("div", { class: "hz-tiles hz-4" }, ...tiles),
    h("div", { class: "nzs-lists" },
      list(h, T("💰 배당 높은 순", "💰 Highest dividend yield"), T(`최근 12개월 정규 배당 ÷ 주가 (특별배당 제외)${nShaky ? ` · 배당을 10% 넘게 줄였거나 1년 주가가 10% 넘게 떨어진 ${nShaky}종목은 뺐어요` : ""}`, `Last 12 months' regular dividends ÷ price (specials excluded)${nShaky ? ` · ${nShaky} stocks that cut dividends or fell 10%+ in a year are left out` : ""}`), divRows, T("조건에 맞는 배당주가 없어요.", "No dividend stocks match.")),
      list(h, T("🚀 1년 총수익 상위", "🚀 Top 1-year total return"), T(`주가 + 배당 재투자${ixR(5) != null ? ` · 같은 기간 NZX 50 ${sign(ixR(5)!)}` : ""}`, `Price + reinvested dividends${ixR(5) != null ? ` · NZX 50 ${sign(ixR(5)!)} over the same year` : ""}`), retRows, T("수익률 자료가 없어요.", "No return data.")),
      list(h, T("📅 다가오는 배당락 (예상)", "📅 Upcoming ex-dividend dates (est.)"), T("지난 기록으로 추정한 날짜예요. 이 날 전에 사 두어야 배당을 받고, 입금은 보통 2~4주 뒤예요.", "Estimated from past records. Buy before this date to get the dividend; payment usually follows 2–4 weeks later."), upRows, T("앞으로 예상되는 배당락이 없어요.", "No upcoming ex-dividend dates."), "dates"),
      list(h, T("🌏 세계 경쟁력 NZ 기업", "🌏 Globally competitive NZ companies"), T(`수출·해외 매출이 크거나 자기 분야 세계 상위권인 ${glob.length}곳 중 5곳 (편집 선정)`, `5 of ${glob.length} picked for export reach or global leadership (editorial)`), globRows, T("목록이 없어요.", "No list."))),
    more,
    h("p", { class: "nzs-note" }, T("Yahoo Finance의 NZX 전 거래일 종가로 마켓 레이더가 계산한 값이에요. 총수익에는 세액공제(임퓨테이션) 크레딧이 빠져 있고, 거래가 적은 종목·ETF는 뺐어요. 투자 권유가 아니에요.",
      "Computed by Market Radar from Yahoo Finance NZX previous closes. Total returns exclude imputation credits; thinly traded stocks and ETFs are left out. Not investment advice.")));
}
