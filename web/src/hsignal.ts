// 집값 흐름 신호: 지역마다 '오르는 흐름 · 지켜보기 · 내릴 위험' 가운데 하나와, 같은 신호가 나왔던 때 1년 뒤에 실제로 어떻게 됐는지
// 자료: housing-signal.json (규칙과 시험 방법은 scripts/housing_signal.py 머리말) — 뉴질랜드(housing.ts)와 한국(seoul.ts) 집값 화면이 같이 씀
// 위험 표시라서 지도의 상승 빨강·하락 파랑과 색이 다름 → 늘 모양(▲■▼)과 글자를 함께 씀
import { sign, type H } from "./regionmap";
import { fold, isEN, mAdd, mFull, src, store, T, trendLine, vsNow } from "./pricemap";

type S = "u" | "m" | "d";
/** [건수, 1% 넘게 오름 %, 1% 넘게 내림 %, 평균 변화 %] */
type Tally = [number, number, number, number];
type Pack = Record<"b" | S, Tally>;
/** c6: 반년 변화 %, v: 거래가 1년 전보다 몇 %, h: 그래프 첫 달부터 달마다 그달에 알 수 있던 신호 */
interface Area { s: S; c6: number; v: number | null; h: string }
interface Part {
  period: string; rate: { m: string; v: number; p: number }; areas: Record<string, Area>;
  test: { from: string; areas: number; all: Pack; eras: [string, Pack][]; ep?: { a: string; b: string; r: number | null }[]; /** 전국을 달마다 센 평소 */ epb?: Tally };
  log: { n: number; first: string | null; next: string | null; done: ({ at: string } & Pack)[] };
}
export interface HSignal { rule: { r: number; v: number; up: number; dn: number; move: number }; rates: string; nz?: Part; kr?: Part }
/** 고를 지역: [묶음 이름, 지역들] · ix: 지금 = 100 지수, first: 그 첫 달 */
export interface SignalOpt { c: "nz" | "kr"; groups: [string, { k: string; t: string }[]][]; ix: (k: string) => (number | null)[] | undefined; first: string; pick: string; from: { label: string; url: string }[]; onPick?: (k: string) => void }

let cache: Promise<HSignal | null> | null = null;
export const loadSignal = () => (cache ??= fetch("./data/housing-signal.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<HSignal>) : null)).catch(() => null));

const IC: Record<S, string> = { u: "▲", m: "■", d: "▼" };
const word = (s: S) => ({ u: T("오르는 흐름", "Rising"), m: T("지켜보기", "Wait and see"), d: T("내릴 위험", "Risk of a fall") })[s];
const badge = (h: H, s: S) => h("b", { class: `hg-tag ${s}` }, `${IC[s]} ${word(s)}`);
const pc = (v: number) => `${v}%`;

/** 다른 카드에 넣는 한 줄: '전국 · 오클랜드 ▼ 내릴 위험' (신호가 다르면 따로따로) */
export function signalLine(h: H, d: HSignal, c: "nz" | "kr", xs: { k: string; t: string }[], more?: Node): HTMLElement | null {
  const A = d[c]?.areas, by = new Map<S, string[]>();
  for (const x of xs) { const s = A?.[x.k]?.s; if (s) by.set(s, [...(by.get(s) ?? []), x.t]); }
  return by.size ? h("p", { class: "hz-p hg-line" }, T("📈 집값 흐름 신호: ", "📈 Price signal: "), ...[...by].flatMap(([s, t], i) => [i ? " · " : "", h("span", {}, `${t.join(" · ")} `, badge(h, s))]), more ? " " : null, more) : null;
}

export function signalCard(h: H, d: HSignal, o: SignalOpt): HTMLElement | null {
  const P = d[o.c], kr = o.c === "kr", key = `hsig:${o.c}`;
  if (!P) return null;
  const R = d.rule, all = P.test.all, open = new Set<string>();
  const groups = o.groups.map(([g, xs]) => [g, xs.filter((x) => P.areas[x.k])] as const).filter(([, xs]) => xs.length), names = new Map(groups.flatMap(([, xs]) => xs.map((x) => [x.k, x.t])));
  if (!names.size) return null;
  let pick = [store.get(key), o.pick, ...names.keys()].find((k): k is string => !!k && names.has(k))!;
  const small = [...names.keys()].filter((k) => k !== "nz" && k !== "rg:auckland");

  // ── 지금 신호와 까닭 ──
  const why = (a: Area): [string, string][] => {
    const { v, p } = P.rate, half = T("반년 새", "in 6 mo");
    return [[T("금리", "Rates"), T(`${half} ${p.toFixed(2)} → ${v.toFixed(2)}%`, `${p.toFixed(2)} → ${v.toFixed(2)}% ${half}`)],
      ...(kr ? [] : [[T("거래", "Sales"), a.v == null ? T("건수가 적어 보지 않음", "too few to compare") : T(`1년 전보다 ${sign(a.v, 0)}`, `${sign(a.v, 0)} on a year ago`)] as [string, string]]),
      [T("집값", "Prices"), T(`${half} ${sign(a.c6)}`, `${sign(a.c6)} ${half}`)]];
  };

  // ── 같은 신호 뒤 1년 ──
  const bar = (name: string, [, up, dn]: Tally) => {
    const seg = (p: number, c: string, w: string) => (p > 0 ? h("i", { class: c, style: `flex-basis:${p}%` }, p >= 24 ? `${w} ${p}%` : p >= 12 ? pc(p) : "") : null);
    return h("div", { class: "hg-b" }, h("span", {}, name), h("div", { class: "hg-bar", role: "img", "aria-label": T(`${name}: 내림 ${dn}%, 제자리 ${100 - up - dn}%, 오름 ${up}%`, `${name}: fell ${dn}%, flat ${100 - up - dn}%, rose ${up}%`) },
      seg(dn, "d", T("내림", "Fell")), seg(100 - up - dn, "m", T("제자리", "Flat")), seg(up, "u", T("오름", "Rose"))));
  };
  const say = (s: S): string => {
    const [, up, dn] = all[s], [, bu, bd] = all.b, x = Math.round((dn / bd) * 2) / 2;
    if (s === "d") return dn - bd >= 3
      ? T(`1년 뒤 내린 적이 평소의 약 ${x}배였어요. 그래도 ${up}%는 올랐어요. 사려는 사람에게는 서두를 까닭이 적었고, 팔려는 사람에게는 기다리는 위험이 컸던 때예요.`,
        `Prices were lower a year later about ${x === 2 ? "twice" : `${x} times`} as often as usual, though they still rose ${up}% of the time. Buyers had less reason to rush; sellers took more risk by waiting.`)
      : T(`1년 뒤 내린 비율이 평소와 비슷했어요(${dn}% · 평소 ${bd}%).`, `Prices fell about as often as usual (${dn}%, usually ${bd}%).`);
    if (s === "u") return up - bu >= 3
      ? T(`1년 뒤 오른 적이 평소보다 많았어요(${up}% · 평소 ${bu}%). 사려는 사람에게는 기다릴수록 비싸진 적이 많았고, 팔려는 사람에게는 급할 까닭이 적었던 때예요.`,
        `Prices rose more often than usual (${up}%, usually ${bu}%). Waiting tended to cost buyers more; sellers had less reason to hurry.`)
      : T(`1년 뒤 오른 비율이 평소와 비슷했어요(${up}% · 평소 ${bu}%).`, `Prices rose about as often as usual (${up}%, usually ${bu}%).`);
    const w = up - bu >= 3 ? T("평소보다 자주 올랐어요", "Prices rose more often than usual") : up - bu <= -3 ? T("평소보다 덜 올랐어요", "Prices rose less often than usual") : T("평소와 비슷했어요", "About the same as usual");
    return T(`1년 뒤 ${w}(${up}% · 평소 ${bu}%). 어느 쪽이라고 말하기 어려워, 금리와 거래가 어떻게 바뀌는지 더 볼 때예요.`, `${w} (${up}%, usually ${bu}%). No clear direction yet, so watch how rates and sales move.`);
  };

  // ── 그동안의 신호와 실제 집값 ──
  const chart = (k: string, a: Area): Node | string => {
    const ix = o.ix(k) ?? [], n = a.h.length, ms = Array.from({ length: n }, (_, i) => mAdd(o.first, i)), B: [number, number, string, string][] = [];
    for (let i = 0; i < n; i++) {
      const s = a.h[i] as S, l = B[B.length - 1];
      if (!IC[s]) continue;
      if (l && l[1] === i - 1 && l[2] === s) l[1] = i; else B.push([i, i, s, IC[s]]);
    }
    return trendLine(h, ms, ms.map((_, i) => ix[i] ?? null), { hh: 150, bands: B, label: T(`${names.get(k)} 집값과 그달의 신호`, `${names.get(k)}: prices and the signal at the time`),
      tip: (m, v) => { const s = a.h[ms.indexOf(m)] as S; return `${vsNow(v)}${IC[s] ? `\n${IC[s]} ${word(s)}` : ""}`; } }) ?? h("p", { class: "hp-meta" }, T("값이 드문 곳이라 그래프를 그리지 않아요.", "Too few index values to draw."));
  };
  const key3 = h("div", { class: "hp-lg hg-lg" }, ...(["u", "m", "d"] as S[]).map((s) => h("span", {}, h("i", { class: `hg-k ${s}`, "aria-hidden": "true" }, IC[s]), word(s))));

  const warn = () => (kr ? h("p", { class: "hg-warn" }, T(`한국은 ${P.test.from}년부터의 자료뿐이라 오르내림을 한 번만 겪었어요.${all.u[1] <= all.m[1] ? ` ‘오르는 흐름’ 뒤에 오른 비율(${all.u[1]}%)이 ‘지켜보기’ 뒤(${all.m[1]}%)보다 낮아서, 아직 믿을 만한 신호라고 말할 수 없어요.` : " 아직 믿을 만한 신호라고 말할 수 없어요."}`,
    `Korean data only goes back to ${P.test.from}, which covers a single rise and fall.${all.u[1] <= all.m[1] ? ` Prices rose less often after “rising” (${all.u[1]}%) than after “wait and see” (${all.m[1]}%), so this is not yet a proven signal.` : " This is not yet a proven signal."}`)) : "");

  // ── 시기별 성적 ──
  const table = () => {
    const cell = (v: number, b: number) => [h("td", {}, h("b", {}, pc(v))), h("td", { class: "muted" }, pc(b))];
    return h("table", { class: "hp-tb lead hg-tb" },
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, T("시기", "Period")), h("th", { scope: "col" }, T("▲ 뒤 오름", "▲ rose")), h("th", { scope: "col" }, T("평소", "Usual")), h("th", { scope: "col" }, T("▼ 뒤 내림", "▼ fell")), h("th", { scope: "col" }, T("평소", "Usual")))),
      h("tbody", {}, ...[...P.test.eras, [T("전체", "All"), all] as [string, Pack]].map(([n, e]) => h("tr", {}, h("th", { scope: "row" }, isEN() ? n.replace("~", "–") : n), ...cell(e.u[1], e.b[1]), ...cell(e.d[2], e.b[2])))));
  };
  const ep = P.test.ep ?? [], past = ep.filter((e) => e.r != null), big = past.filter((e) => e.r! > 10).length, fell = past.filter((e) => e.r! < -R.move).length;
  const eps = (): (Node | string)[] => {
    const mx = Math.max(...past.map((e) => Math.abs(e.r!)));
    return [h("ul", { class: "hg-ep" }, ...ep.map((e) => h("li", {}, h("span", {}, e.a === e.b ? mFull(e.a) : `${mFull(e.a)}~`), h("i", { "aria-hidden": "true" }, e.r == null ? "" : h("u", { class: e.r < -R.move ? "d" : e.r > R.move ? "u" : "m", style: `width:${(Math.abs(e.r) / mx) * 50}%;${e.r < 0 ? "right" : "left"}:50%` })),
      h("b", {}, e.r == null ? T("지금 켜짐", "On now") : sign(e.r))))), h("p", { class: "hp-meta" }, T("처음 켜진 달부터 1년 동안 전국 집값이 얼마나 바뀌었는지예요. 물가는 빼지 않았어요.", "How national prices moved in the year after the signal first came on, not adjusted for inflation."))];
  };

  // ── 지역별 · 방법 ──
  const count = (s: S) => small.filter((k) => P.areas[k].s === s);
  const byArea = (): (Node | string)[] => (["u", "m", "d"] as S[]).filter((s) => count(s).length).map((s) => h("div", { class: "hg-g" }, h("p", {}, badge(h, s), T(` ${count(s).length}곳`, ` ${count(s).length} area${count(s).length > 1 ? "s" : ""}`)),
    h("div", { class: "hg-as" }, ...count(s).sort((a, b) => P.areas[b].c6 - P.areas[a].c6).map((k) => { const b = h("button", { type: "button" }, names.get(k)!, h("small", {}, sign(P.areas[k].c6))); b.addEventListener("click", () => { choose(k); root.scrollIntoView({ behavior: "smooth", block: "start" }); }); return b; }))));
  const notes = (): (Node | string)[] => [h("ul", { class: "hz-notes" }, ...[
    kr ? T(`내릴 위험 = 3개월 금리가 반년 새 ${R.r}%p 이상 올랐고 집값이 반년 새 ${-R.dn}% 넘게 내린 때. 오르는 흐름 = 그런 때가 아니면서 집값이 반년 새 ${R.up}% 넘게 오른 때. 나머지는 지켜보기예요. 뉴질랜드와 달리 거래 건수 기록이 짧아 거래는 보지 않아요.`,
        `Risk of a fall: the 3-month interest rate is up ${R.r} points or more in six months and prices are down more than ${-R.dn}%. Rising: otherwise, prices are up more than ${R.up}% in six months. Everything else is wait and see. Unlike New Zealand, sales counts are left out because their record is short.`)
      : T(`내릴 위험 = 3개월 금리가 반년 새 ${R.r}%p 이상 올랐고, 그 지역 거래가 1년 전보다 ${-R.v}% 넘게 줄었거나 집값이 반년 새 ${-R.dn}% 넘게 내린 때. 오르는 흐름 = 그런 때가 아니면서 집값이 반년 새 ${R.up}% 넘게 오른 때. 나머지는 지켜보기예요.`,
        `Risk of a fall: the 3-month interest rate is up ${R.r} points or more in six months, and local sales are down more than ${-R.v}% on a year ago or prices are down more than ${-R.dn}% in six months. Rising: otherwise, prices are up more than ${R.up}% in six months. Everything else is wait and see.`),
    kr ? T("그달 신고가 거의 다 들어온 다음 달에 신호를 받았다고 보고 1년 뒤 값과 견줬어요. 그때 몰랐던 자료는 쓰지 않았어요.", "Each signal is dated a month after the data, once most deals are reported, then compared with prices a year later. Nothing unknown at the time is used.")
      : T("정부 지수는 석 달쯤 늦게 나와서, 석 달 뒤에 신호를 받았다고 보고 다시 1년 뒤 값과 견줬어요. 그때 몰랐던 자료는 쓰지 않았어요.", "The government index comes out about three months late, so each signal is dated three months after the data and compared with prices a year after that. Nothing unknown at the time is used."),
    T(`1년 뒤 ±${R.move}% 안은 제자리로 셌어요. 지역들은 함께 움직이는 편이라 ${all.b[0].toLocaleString()}번이 서로 다른 경험은 아니에요.`, `Within ±${R.move}% a year later counts as flat. Areas tend to move together, so the ${all.b[0].toLocaleString()} cases are not independent.`),
    kr ? null : T("처음에는 금리가 오르는지만 보려 했는데, 1980년부터 시험하니 17번 켜져 3번만 내려서 거래와 집값을 함께 보게 바꿨어요. 여러 규칙을 시험해 고른 것이라 앞으로는 이보다 덜 맞을 수 있어요.",
      "The first idea was to watch interest rates alone, but since 1980 that signal came on 17 times and prices fell only 3 times, so sales and prices were added. Because several rules were tried, future results may be weaker."),
  ].filter((x): x is string => !!x).map((x) => h("li", {}, x))), h("p", { class: "hp-meta" }, T("자료: ", "Source: "), ...src(h, [...o.from, { url: d.rates, label: T("OECD 은행 간 3개월 금리", "OECD 3-month interbank rate") }]))];
  const L = P.log;
  const log = () => h("p", { class: "hp-meta" }, L.first ? T(`📒 ${mFull(L.first)}부터 달마다 신호를 적어 두고, 1년 뒤 값이 나오면 스스로 채점해요.`, `📒 Each month’s signal is logged from ${mFull(L.first)} and scored once prices a year later are out.`) : "",
    L.next ? T(` ${L.done.length ? "다음" : "첫"} 채점은 ${mFull(L.next)}이에요.`, ` ${L.done.length ? "Next" : "First"} score: ${mFull(L.next)}.`) : "",
    ...L.done.flatMap((e) => [h("br", {}), `${mFull(e.at)}: `, [e.u[0] ? T(`▲ ${e.u[0]}곳 중 ${e.u[1]}% 오름`, `▲ ${e.u[1]}% of ${e.u[0]} areas rose`) : "", e.d[0] ? T(`▼ ${e.d[0]}곳 중 ${e.d[2]}% 내림`, `▼ ${e.d[2]}% of ${e.d[0]} areas fell`) : "", T(`평소처럼 센 전체 ${e.b[1]}% 오름`, `${e.b[1]}% of all areas rose`)].filter(Boolean).join(" · ")]));

  const root = h("section", { class: "costs hp-card hg", "aria-labelledby": `hg-${o.c}-t` }), top = h("div", { class: "hg-top" });
  const sel = h("select", { class: "hp-sel", "aria-label": T("지역 고르기", "Choose an area") }, ...groups.flatMap(([g, xs]) => { const os = xs.map((x) => h("option", { value: x.k }, x.t)); return g ? [h("optgroup", { label: g }, ...os)] : os; }));
  sel.addEventListener("change", () => choose(sel.value));
  function choose(k: string): void { pick = k; store.set(key, k); draw(); }
  function draw(): void {
    const a = P!.areas[pick], s = a.s, H3 = (t: string) => h("h3", { class: "hg-h" }, t);
    sel.value = pick;
    o.onPick?.(pick);
    top.replaceChildren(
      h("div", {}, h("div", { class: `hg-now ${s}`, role: "status" }, h("i", { "aria-hidden": "true" }, IC[s]), h("div", {}, h("b", {}, word(s)), ...why(a).map(([k, v]) => h("span", {}, h("em", {}, k), v)))), warn(),
        H3(T("지금과 비슷했던 때, 1년 뒤에는", "A year after times like this")), bar(T("이 신호일 때", "With this signal"), all[s]), bar(T("평소 (신호 없이 본 전체)", "Usual (all months)"), all.b),
        h("div", { class: "hg-same" }, ...(["u", "m", "d"] as S[]).map((x) => h("div", x === s ? {} : { "aria-hidden": "true" }, h("p", { class: "hg-say" }, say(x)), h("p", { class: "hp-meta" }, T(`${P!.test.from}년부터 ${P!.test.areas}곳을 달마다 센 ${all[x][0].toLocaleString()}번 · 1년 평균 ${sign(all[x][3])} (평소 ${sign(all.b[3])})`, `${all[x][0].toLocaleString()} area-months in ${P!.test.areas} areas since ${P!.test.from} · average ${sign(all[x][3])} over a year (usual ${sign(all.b[3])})`)))))),
      h("div", {}, H3(T(`${o.first.slice(0, 4)}년부터, 신호와 실제 집값`, `Signals and prices since ${o.first.slice(0, 4)}`)), chart(pick, a), key3));
  }
  draw();
  root.append(h("div", { class: "board-head" }, h("h2", { id: `hg-${o.c}-t` }, T("📈 집값 흐름 신호", "📈 House price signal")), h("span", { class: "board-meta" }, kr ? T("참고 수준 · ", "Rough guide · ") : "", T(`${mFull(P.period)} 자료`, `Data to ${mFull(P.period)}`))),
    h("div", { class: "hg-pick" }, h("span", { "aria-hidden": "true" }, "📍"), sel), top);
  if (P.test.eras.length) root.append(h("h3", { class: "hg-h" }, T("1년 뒤 실제로 맞은 비율", "How often it was right a year later")), table());
  if (past.length) root.append(h("p", { class: "hg-say" }, T(`전국 기준으로 ‘내릴 위험’은 ${P.test.from}년부터 ${past.length}번 켜졌고, 1년 뒤 내린 것은 ${fell}번이에요${P.test.epb ? `(평소에는 ${Math.round(100 / P.test.epb[2])}번에 1번꼴)` : ""}. ${big}번은 오히려 10% 넘게 올랐어요.`, `Nationally, “risk of a fall” has come on ${past.length} times since ${P.test.from}. Prices were lower a year later ${fell} times${P.test.epb ? ` (usually about 1 in ${Math.round(100 / P.test.epb[2])})` : ""}, and ${big} times they rose more than 10%.`)));
  if (past.length) root.append(fold(h, open, "ep", T("🕰 전국에서 ‘내릴 위험’이 켜졌던 때와 1년 뒤", "🕰 Past national “risk of a fall” signals"), eps));
  root.append(fold(h, open, "area", T(`📊 지역별로 보기 (▲ ${count("u").length} · ■ ${count("m").length} · ▼ ${count("d").length})`, `📊 By area (▲ ${count("u").length} · ■ ${count("m").length} · ▼ ${count("d").length})`), byArea),
    fold(h, open, "notes", T("ⓘ 규칙과 시험 방법", "ⓘ Rules and method"), notes), log(),
    h("p", { class: "board-note" }, T("집을 사고팔 때를 정해 주는 신호가 아니고, 투자 조언이 아니에요. 과거에 그랬다는 뜻일 뿐이에요.", "This does not tell you when to buy or sell and is not investment advice. It only shows what happened in the past.")));
  return root;
}
