// 한국 탭 '📈 한국 주식' 칩: 국내 상장 '비과세' ETF 정리
// 자료: data/kr-etf.json (손으로 확인해 갱신 — 종목별 수익률·분배율은 habitfactory 연금 ETF 비교 페이지, 세금 규칙은 운용사 공지·기사)
// ① 국내 커버드콜 ETF: 분배금 중 옵션 프리미엄·주식 매매차익 몫이 비과세 → 분배율·1년 수익률 순
// ② 매매차익 비과세 국내주식형 ETF: 분배는 적고 팔 때 차익이 비과세 → 1년 총수익 순 (대표 종목만, 전체 순위 아님)

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
type Kid = string | Node | null | undefined;

interface Src { name: string; name_en?: string; url: string }
interface CC {
  t: string; n: string; iss: string; u: string; u_en?: string;
  /** 최근 1년(상장 1년 미만이면 상장 뒤) 분배금 합 ÷ 현재가, % */ yd: number;
  /** 1년 가격 수익률 % (분배 제외) */ p1y: number | null; tr1y?: number;
  m6: number | null; aum: number; fee: number;
  tx: "zero" | "low" | "mid" | "high"; txv: boolean; txn: string; txn_en?: string;
  asof: string; url: string; listed?: string; mo?: { v: number; d: string; src: string };
}
interface GR { t: string; n: string; iss: string; u: string; u_en?: string; tr1y: number; m6: number | null; aum: number; fee: number; yd: number; asof: string; url: string; price_only?: boolean }
interface Tax { ic: string; t: string; t_en?: string; v: string; v_en?: string; d: string; d_en?: string; src: string }
export interface KrEtf {
  checked: string; as_of: string;
  bench?: { t: string; n: string; u: string; tr1y: number; m6: number | null; yd: number; fee: number; asof: string; url: string };
  k200_3m?: { v: number; d: string; src: string };
  tax: Tax[]; covered: CC[]; growth: GR[]; sources: Record<string, Src>;
}

const isEN = (): boolean => !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;
const T = (ko: string, en: string) => (isEN() ? en : ko);
const L = (ko: string, en?: string) => (isEN() && en ? en : ko);
const MON_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

let cache: Promise<KrEtf | null> | null = null;
export function loadKrEtf(): Promise<KrEtf | null> {
  cache ??= fetch("./data/kr-etf.json", { cache: "no-cache" })
    .then((r) => (r.ok ? (r.json() as Promise<KrEtf>) : null))
    .then((d) => (d && Array.isArray(d.covered) && d.covered.length ? d : null))
    .catch(() => null)
    .then((d) => { if (!d) cache = null; return d; }); // 실패하면 다음에 칩을 누를 때 다시 받기
  return cache;
}

const md = (iso: string) => (isEN() ? `${MON_EN[+iso.slice(5, 7) - 1]} ${+iso.slice(8, 10)}` : `${+iso.slice(5, 7)}월 ${+iso.slice(8, 10)}일`);
const sign = (v: number, d = 1) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}%`;
const dirCls = (v: number | null | undefined) => (v == null ? "" : Math.abs(v) < 0.05 ? "flat" : v > 0 ? "up" : "dn");
/** 오르면 빨강 ▲ · 내리면 파랑 ▼ (한국 시세표 관례, NZ 주식 칩과 같음) */
const chg = (h: H, v: number | null | undefined, d = 1): HTMLElement =>
  h("span", { class: `hz-chg ${dirCls(v)}` }, v == null ? "–" : `${Math.abs(v) < 0.05 ? "" : v > 0 ? "▲ " : "▼ "}${sign(v, d)}`);
const aumTxt = (eok: number) => (eok >= 10000 ? T(`${(eok / 10000).toFixed(eok >= 100000 ? 0 : 1)}조`, `KRW ${(eok / 10000).toFixed(1)}tn`) : T(`${eok.toLocaleString("ko-KR")}억`, `KRW ${(eok / 10).toFixed(0)}bn`));
const monthsSince = (from: string, to: string) => Math.max(1, Math.round((Date.parse(to) - Date.parse(from)) / (30.44 * 864e5)));
const safe = (u: string) => (/^https:\/\//i.test(u) ? u : "#");

const TX: Record<CC["tx"], [string, string, string]> = {
  zero: ["전액 비과세 확인", "Confirmed tax-free", "krs-tx0"],
  low: ["대부분 비과세", "Mostly tax-free", "krs-tx1"],
  mid: ["일부 과세", "Partly taxed", "krs-tx2"],
  high: ["과세 몫 큼", "Largely taxed", "krs-tx3"],
};
const txBadge = (h: H, r: CC) => h("span", { class: `krs-tx ${TX[r.tx][2]}`, title: L(r.txn, r.txn_en) }, T(TX[r.tx][0], TX[r.tx][1]));

function tile(h: H, label: string, value: Kid | Kid[], sub: Kid | Kid[], note?: string): HTMLElement {
  const kids = (x: Kid | Kid[]) => (Array.isArray(x) ? x : [x]).filter((k) => k != null && k !== "") as (string | Node)[];
  return h("div", { class: "hz-tile" }, h("span", { class: "hz-tl" }, label), h("b", { class: "hz-tv" }, ...kids(value)), h("span", { class: "hz-ts" }, ...kids(sub)),
    note ? h("span", { class: "hz-tn" }, note) : null);
}

/** 한 줄: 순위 · 티커+이름(+작은 설명, 누르면 세금 설명 펼침) · 오른쪽 값 */
function row(h: H, rk: string, r: { t: string; n: string; url: string }, sub: Kid[], value: Kid, valueSub?: string, detail?: string): HTMLElement {
  const nm = h("span", { class: "nzs-nm" },
    h("b", {}, h("span", { class: "nzs-tk" }, r.t), h("a", { href: safe(r.url), target: "_blank", rel: "noopener" }, r.n)),
    h("small", {}, ...(sub.filter((k) => k != null && k !== "") as (string | Node)[])));
  if (detail) nm.append(h("small", { class: "krs-detail" }, detail));
  return h("li", { class: "nzs-row" }, h("span", { class: "nzs-rk" }, rk), nm,
    h("span", { class: "nzs-v" }, value, valueSub ? h("small", {}, valueSub) : null));
}

function list(h: H, title: string, note: string, items: HTMLElement[], empty: string): HTMLElement {
  return h("section", { class: "nzs-list" }, h("h3", {}, title), h("p", {}, note),
    items.length ? h("ol", {}, ...items) : h("p", { class: "muted" }, empty));
}

export function krEtfView(h: H, d: KrEtf): HTMLElement {
  const today = new Date();
  const ageDays = Math.round((today.getTime() - Date.parse(d.as_of)) / 864e5);
  const full = (r: CC) => !r.listed || monthsSince(r.listed, r.asof) >= 12;
  const byYield = [...d.covered].sort((a, b) => Number(full(b)) - Number(full(a)) || b.yd - a.yd);
  const byRet = d.covered.filter((r) => r.p1y != null).sort((a, b) => b.p1y! - a.p1y!);
  const growth = [...d.growth].sort((a, b) => b.tr1y - a.tr1y);
  const topFull = byYield.find(full);
  const zero = d.covered.find((r) => r.tx === "zero");
  const monthly = d.covered.filter((r) => r.mo).sort((a, b) => b.aum - a.aum)[0];
  const b = d.bench;
  const srcLink = (k: string) => { const s = d.sources[k]; return s ? h("a", { href: safe(s.url), target: "_blank", rel: "noopener" }, L(s.name, s.name_en)) : null; };

  const tiles = [
    b ? tile(h, T(`${b.u} 1년 (${b.n})`, `KOSPI 200, 1 year (${b.n})`), chg(h, b.tr1y), [T("최근 6개월 ", "Last 6 months "), chg(h, b.m6)], T("분배 포함 총수익 · 매매차익 비과세 기준선", "Total return · the tax-free-gains baseline")) : null,
    topFull ? tile(h, T("분배율 1위 (1년 이상 상장)", "Top payout (listed 1y+)"), `${topFull.yd.toFixed(1)}%`, topFull.n, T("최근 1년 분배금 ÷ 현재가", "Last 12 months' payouts ÷ price")) : null,
    monthly?.mo ? tile(h, T("최근 월 분배율", "Latest monthly payout"), `${monthly.mo.v.toFixed(2)}%`, monthly.n,
      T(`${md(monthly.mo.d)} 종가 기준 · 12배 하면 약 ${(monthly.mo.v * 12).toFixed(0)}%`, `${md(monthly.mo.d)} close · about ${(monthly.mo.v * 12).toFixed(0)}% if repeated`)) : null,
    zero ? tile(h, T("분배금 과세 0원 확인", "Taxable base KRW 0"), zero.n, T("상장 뒤 6개월 연속 전액 비과세", "All 6 payouts since listing tax-free"), T("배당 회피 전략 (한화자산운용)", "Dividend-avoidance strategy (Hanwha AM)")) : null,
  ].filter(Boolean) as HTMLElement[];

  const taxRows = d.tax.map((x) => h("li", { class: "krs-taxrow" },
    h("span", { class: "krs-ic", "aria-hidden": "true" }, x.ic),
    h("span", { class: "krs-tt" }, h("b", {}, L(x.t, x.t_en)), h("small", {}, L(x.d, x.d_en))),
    h("span", { class: `krs-tv${/비과세|Tax-free/.test(L(x.v, x.v_en)) ? " ok" : ""}` }, L(x.v, x.v_en))));

  const yRows = byYield.map((r, i) => {
    const part = !full(r) && r.listed ? monthsSince(r.listed, r.asof) : 0;
    // 세금 설명은 운용사 확인 값이 있거나 과세 몫이 있는 종목만 펼쳐 보이고, 나머지는 배지에 마우스를 올리면 보임 (같은 문장 반복 방지)
    const detail = r.txv || r.tx !== "low" ? L(r.txn, r.txn_en) : undefined;
    return row(h, part ? T("새", "New") : String(i + 1), r, [txBadge(h, r), `${r.iss} · ${L(r.u, r.u_en)}`, r.p1y != null ? T(` · 주가 1년 ${sign(r.p1y)}`, ` · price 1y ${sign(r.p1y)}`) : null],
      `${r.yd.toFixed(1)}%`, part ? T(`상장 ${part}개월치`, `${part} months since listing`) : T("최근 1년 분배", "last 12 months"), detail);
  });
  const rRows = byRet.map((r, i) => row(h, String(i + 1), r, [txBadge(h, r), T(`분배율 ${r.yd.toFixed(1)}% · 6개월 ${r.m6 == null ? "–" : sign(r.m6)}`, `Payout ${r.yd.toFixed(1)}% · 6m ${r.m6 == null ? "–" : sign(r.m6)}`)],
    chg(h, r.p1y), r.tr1y != null ? T(`분배 재투자 ${sign(r.tr1y)}`, `with payouts ${sign(r.tr1y)}`) : T("주가 기준 (분배 제외)", "price only (ex payouts)")));
  const gRows = growth.map((r, i) => row(h, String(i + 1), r, [`${r.iss} · ${L(r.u, r.u_en)}`, T(` · 6개월 ${r.m6 == null ? "–" : sign(r.m6)} · 보수 ${r.fee}% · ${aumTxt(r.aum)}`, ` · 6m ${r.m6 == null ? "–" : sign(r.m6)} · fee ${r.fee}% · ${aumTxt(r.aum)}`)],
    chg(h, r.tr1y), r.price_only ? T("1년 · 주가 기준", "1y · price") : T("1년 총수익", "1y total"),
    r.asof !== d.as_of ? T(`${md(r.asof)} 기준`, `As of ${md(r.asof)}`) : undefined));

  const k3 = d.k200_3m;
  return h("section", { class: "costs hz-sum nzs krs", "aria-labelledby": "krs-t" },
    h("div", { class: "board-head" }, h("h2", { id: "krs-t" }, T("📈 한국 주식 · 비과세 ETF", "📈 Korean stocks · tax-free ETFs")),
      h("span", { class: "board-meta" }, T(`${md(d.as_of)} 종가 기준 · ${md(d.checked)} 확인`, `Close ${md(d.as_of)} · checked ${md(d.checked)}`))),
    ageDays > 35 ? h("p", { class: "nzs-stale" }, T(`자료가 ${ageDays}일 지났어요. 숫자가 많이 바뀌었을 수 있어요.`, `This data is ${ageDays} days old and may have changed a lot.`)) : null,
    h("p", { class: "krs-warn" }, T(
      `분배율이 20~40%대로 높아 보이는 건 최근 6개월 새 주가가 40~50% 떨어졌기 때문이에요(1년 분배금 ÷ 지금 가격).${k3 ? ` 코스피200은 ${md(k3.d)}까지 3개월 ${sign(k3.v)}.` : ""} 커버드콜은 하락은 거의 다 받고 상승은 일부만 받아요.`,
      `Payouts look like 20–40% because prices fell 40–50% in six months (12-month payouts ÷ today's price).${k3 ? ` KOSPI 200: ${sign(k3.v)} in 3 months to ${md(k3.d)}.` : ""} Covered calls take most of the fall and only part of the rise.`)),
    h("div", { class: "hz-tiles hz-4" }, ...tiles),
    h("section", { class: "nzs-list krs-tax" }, h("h3", {}, T("🧾 '비과세'는 어디까지?", "🧾 What is tax-free?")),
      h("p", {}, T("일반계좌, 한국 거주자 기준. ISA·연금계좌나 해외 거주자는 다르게 적용될 수 있어요.", "Regular account, Korean resident. ISA, pension accounts and non-residents can differ.")),
      h("ol", {}, ...taxRows)),
    h("div", { class: "nzs-lists" },
      list(h, T("💰 분배율 높은 순 · 국내 커버드콜", "💰 Highest payout · Korean covered calls"),
        T("최근 1년 분배금 ÷ 현재가. '새'는 상장 1년 미만이라 분배 기간이 짧아 낮게 나와요. 종목명을 누르면 출처 페이지.", "Last 12 months' payouts ÷ price. 'New' funds are under a year old, so the figure is understated. Tap a name for the source page."),
        yRows, T("자료가 없어요.", "No data.")),
      list(h, T("🚀 1년 수익률 높은 순 · 국내 커버드콜", "🚀 Top 1-year return · Korean covered calls"),
        T("상장 1년 이상만. 주가 기준이라 분배금을 더하면 실제 수익은 더 높아요.", "Listed 1y+ only. Price return; add payouts for the real total."),
        rRows, T("1년 수익률 자료가 없어요.", "No 1-year data.")),
      list(h, T("📈 매매차익 비과세 · 국내주식형 1년 수익 상위", "📈 Tax-free gains · top Korean-equity ETFs"),
        T(`분배는 거의 없고 팔 때 차익이 비과세예요. 많이 오른 대표 종목만 골랐어요(전체 순위 아님)${b ? ` · 같은 기간 ${b.n} ${sign(b.tr1y)}` : ""}.`, `Almost no payouts; gains are tax-free on sale. A few big gainers, not a full ranking${b ? ` · ${b.n} ${sign(b.tr1y)} over the same year` : ""}.`),
        gRows, T("자료가 없어요.", "No data."))),
    h("p", { class: "nzs-note" }, T(
      "수익률·분배율·순자산은 연금 ETF 비교(habitfactory) 종목 페이지 값이고 세금 구분은 운용사 공지·기사 기준이에요. '대부분 비과세'·'일부 과세'는 기초자산의 배당 크기로 본 추정이고, 운용사가 매달 공시하는 과세표준이 정답이에요. 투자 권유가 아니에요.",
      "Returns, payouts and fund sizes come from habitfactory's ETF pages; tax labels follow issuer notices and news. 'Mostly tax-free' / 'Partly taxed' are estimates from the underlying's dividends — the issuer's monthly taxable base is the real answer. Not investment advice.")),
    h("p", { class: "nzs-note krs-src" }, T("출처: ", "Sources: "), ...Object.keys(d.sources).flatMap((k, i) => [i ? " · " : "", srcLink(k)])));
}
