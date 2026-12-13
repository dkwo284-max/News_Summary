// 🛂 출입국 계산기 — 뉴질랜드에 들어왔다 나갔다 해도 'OIO 동의 없이 집 살 수 있는 날'을 계산 (buyhome.ts에서 사용)
//  평소 거주(주거용 땅) = 거주비자 + 직전 12개월 뉴질랜드에서 '살았음' + 그 12개월 중 183일 초과 체류(세금 거주자)
//  체류일: 입국일·출국일도 하루로 셈(IRD 183일 규칙). '이사'로 표시한 출국은 그 기간이 12개월 창에 걸리면 '살았음' 실패.
//  입력은 이 기기(localStorage)에만 저장 — 저장소에는 개인 날짜를 넣지 않는다.
type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
type Src = [string, string][];
export interface Residency { rule: string; count_note: string; consent_note: string; visa_note: string; long_days: number; src: Src }
export interface Trip { out: string; back?: string; move?: boolean }
export interface ResInput { visa?: string; entry?: string; target?: string; trips: Trip[]; pre?: string }

const DAY = 86400000;
/** 'YYYY-MM-DD' → UTC 일 번호 */
export const dn = (s: string) => { const [y, m, d] = s.split("-").map(Number); return Math.round(Date.UTC(y, m - 1, d) / DAY); };
export const ds = (n: number) => new Date(n * DAY).toISOString().slice(0, 10);
/** 같은 날짜의 1년 전(2/29 → 2/28) */
export const yearBefore = (n: number) => { const d = new Date(n * DAY); const y = d.getUTCFullYear() - 1, m = d.getUTCMonth(), day = d.getUTCDate(); const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate(); return Math.round(Date.UTC(y, m, Math.min(day, last)) / DAY); };
export const yearAfter = (n: number) => { const d = new Date(n * DAY); const y = d.getUTCFullYear() + 1, m = d.getUTCMonth(), day = d.getUTCDate(); const last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate(); return Math.round(Date.UTC(y, m, Math.min(day, last)) / DAY); };
const OPEN = 1e9;

export interface Model {
  entry: number;
  /** 해외에 있던 날 구간 [a, b] (출국 다음날 ~ 귀국 전날) */
  away: { a: number; b: number; move: boolean; days: number }[];
}
export function model(inp: ResInput): Model | null {
  if (!inp.entry) return null;
  const away = inp.trips.filter((t) => t.out).map((t) => {
    const a = dn(t.out) + 1, b = t.back ? dn(t.back) - 1 : OPEN;
    return { a, b, move: !!t.move, days: b >= a ? (b === OPEN ? OPEN : b - a + 1) : 0 };
  }).filter((x) => x.b >= x.a).sort((x, y) => x.a - y.a);
  return { entry: dn(inp.entry), away };
}
/** [from, to) 구간에서 뉴질랜드에 있던 날 수 */
export function presentDays(m: Model, from: number, to: number): number {
  const s = Math.max(from, m.entry);
  if (to <= s) return 0;
  let n = to - s;
  for (const x of m.away) { const a = Math.max(x.a, s), b = Math.min(x.b, to - 1); if (b >= a) n -= b - a + 1; }
  return Math.max(0, n);
}
export interface Check { visa: boolean; lived: boolean; present: number; ok: boolean; why: string[]; longTrip: boolean }
export function check(m: Model, visa: number | null, d: number, longDays = 90): Check {
  const w0 = yearBefore(d), why: string[] = [];
  const present = presentDays(m, w0, d);
  const v = visa != null && visa <= d;
  const inWin = m.away.filter((x) => x.a < d && x.b >= w0);
  const moved = inWin.some((x) => x.move);
  // 사려는 날 하루 해외에 있는 건 요건이 아님(직전 12개월만 봄)
  const lived = m.entry <= w0 && !moved;
  const longTrip = inWin.some((x) => !x.move && Math.min(x.b, d - 1) - Math.max(x.a, w0) + 1 >= longDays);
  if (!v) why.push(visa == null ? "거주비자 날짜 없음" : "거주비자 전");
  if (m.entry > w0) why.push("처음 들어온 지 12개월 안 됨");
  if (moved) why.push("12개월 안에 '이사' 기간 있음");
  if (present <= 183) why.push(`체류 ${present}일 (183일 초과 필요)`);
  return { visa: v, lived, present, ok: v && lived && present > 183, why, longTrip };
}
/** from 이후 처음으로 조건을 채우는 날 (최대 8년 탐색) */
export function earliest(m: Model, visa: number | null, from: number, longDays = 90): number | null {
  if (visa == null) return null;
  for (let d = Math.max(from, m.entry); d < from + 366 * 8; d++) if (check(m, visa, d, longDays).ok) return d;
  return null;
}

/** from 이후 pred를 처음 만족하는 날 (최대 8년) */
export function firstDay(from: number, pred: (d: number) => boolean): number | null {
  for (let d = from; d < from + 366 * 8; d++) if (pred(d)) return d;
  return null;
}

/** '직전 12개월 체류일'이 날짜에 따라 어떻게 바뀌는지 — 183일 선과 만나는 날이 보이게 */
/** 구매 상태: 0 불가 · 1 OIO 승인으로 가능 · 2 OIO 없이 가능 */
type St = 0 | 1 | 2;
const ST_LABEL = ["구매 불가", "OIO 승인으로 구매 가능", "OIO 없이 구매 가능"] as const;
function rollChart(h: H, m: Model, targetN: number, endN: number, okN: number | null, livedOn: number | null, endLabel: string,
  st: (d: number) => St, pre: { a: number; b: number } | null): HTMLElement {
  const x0 = Math.max(m.entry, yearBefore(targetN)), xe = Math.min(Math.max(endN, targetN + 1), x0 + 366 * 4);
  // 끝 날짜 뒤로 조금 더 그려서 'OIO 없이 가능' 구간이 보이게 (축 날짜는 끝 날짜에만)
  const x1 = xe + Math.max(20, Math.round((xe - x0) * 0.14));
  const W = 360, SH = 14, H0 = 150 + SH + 8, L = 34, R = 10, T = 12, B = 24 + SH + 8, iw = W - L - R, ih = H0 - T - B;
  // 상태 띠: 날마다 판정해서 같은 상태끼리 묶음
  const runs: { a: number; b: number; s: St }[] = [];
  for (let d = x0; d <= x1; d++) {
    const s = st(d), r = runs[runs.length - 1];
    if (r && r.s === s) r.b = d; else runs.push({ a: d, b: d, s });
  }
  const step = Math.max(1, Math.floor((x1 - x0) / 300));
  const pts: [number, number][] = [];
  for (let d = x0; d <= x1; d += step) pts.push([d, presentDays(m, yearBefore(d), d)]);
  if (pts[pts.length - 1][0] !== x1) pts.push([x1, presentDays(m, yearBefore(x1), x1)]);
  const X = (d: number) => L + ((d - x0) / Math.max(1, x1 - x0)) * iw, Y = (v: number) => T + ih - (v / 366) * ih;
  const path = pts.map(([d, v], i) => `${i ? "L" : "M"}${X(d).toFixed(1)},${Y(v).toFixed(1)}`).join("");
  const vline = (d: number, cls: string, label: string, anchor: string) =>
    `<line class="${cls}" x1="${X(d).toFixed(1)}" x2="${X(d).toFixed(1)}" y1="${T}" y2="${T + ih}"/><text class="${cls}" x="${X(d).toFixed(1)}" y="${T - 2}" text-anchor="${anchor}">${label}</text>`;
  const anc = (d: number) => (X(d) < L + 30 ? "start" : X(d) > W - R - 30 ? "end" : "middle");
  const sy = T + ih + 6, CLS = ["s0", "s1", "s2"], SHORT = ["불가", "OIO 승인으로 가능", "OIO 없이 가능"];
  const strip = runs.map((r) => {
    const xa = X(r.a), xb = X(Math.min(r.b + 1, x1)), w = Math.max(1, xb - xa - 1);
    const lab = w > SHORT[r.s].length * 9 + 6 ? `<text class="st-t ${CLS[r.s]}" x="${(xa + w / 2).toFixed(1)}" y="${sy + SH - 4}" text-anchor="middle">${SHORT[r.s]}</text>` : "";
    return `<rect class="st ${CLS[r.s]}" x="${xa.toFixed(1)}" y="${sy}" width="${w.toFixed(1)}" height="${SH}" rx="3"><title>${ST_LABEL[r.s]} ${fmtK(r.a)}~${fmtK(r.b)}</title></rect>${lab}`;
  }).join("");
  const pa = pre ? Math.max(pre.a, x0) : 0, pb = pre ? Math.min(pre.b + 1, x1, okN != null && okN > pre.a ? okN : Infinity) : 0;
  const band = pre && pb > pa
    ? `<rect class="oioband" x="${X(pa).toFixed(1)}" y="${T}" width="${(X(pb) - X(pa)).toFixed(1)}" height="${ih}"/>` +
      (X(pb) - X(pa) > 70 ? `<text class="oioband-t" x="${((X(pa) + X(pb)) / 2).toFixed(1)}" y="${T + 12}" text-anchor="middle">📝 OIO 승인 기간</text>` : "")
    : "";
  const box = h("div", { class: `br-roll${band ? " dim" : ""}` });
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H0}" role="img" aria-label="날짜별 구매 가능 상태와 직전 12개월 체류일 그래프. ${runs.map((r) => `${fmtK(r.a)}~${fmtK(r.b)} ${ST_LABEL[r.s]}`).join(", ")}">
    <line class="g" x1="${L}" x2="${W - R}" y1="${Y(0)}" y2="${Y(0)}"/><line class="g" x1="${L}" x2="${W - R}" y1="${Y(365)}" y2="${Y(365)}"/>
    ${band}
    ${livedOn != null && livedOn > targetN ? `<rect class="nolive" x="${X(targetN).toFixed(1)}" y="${T}" width="${(X(Math.min(livedOn, x1)) - X(targetN)).toFixed(1)}" height="${ih}"/><text class="nolive-t" x="${((X(targetN) + X(Math.min(livedOn, x1))) / 2).toFixed(1)}" y="${T + ih - 4}" text-anchor="middle">12개월 거주 전</text>` : ""}
    <line class="thr" x1="${L}" x2="${W - R}" y1="${Y(183)}" y2="${Y(183)}"/>
    <text class="ax" x="${L - 4}" y="${Y(0) + 4}" text-anchor="end">0</text><text class="ax" x="${L - 4}" y="${Y(365) + 4}" text-anchor="end">365</text>
    <text class="thr-t" x="${L - 4}" y="${Y(183) + 4}" text-anchor="end">183</text>
    ${vline(targetN, "tg", "사려는 날", anc(targetN))}
    ${okN != null && okN !== targetN && okN <= x1 ? vline(okN, "okl", pre ? "✓ OIO 없이" : "✓ 가능", anc(okN)) : ""}
    <path class="ln" d="${path}"/>
    ${strip}
    <text class="ax" x="${L}" y="${H0 - 6}">${fmtK(x0)}</text><text class="ax" x="${X(xe).toFixed(1)}" y="${H0 - 6}" text-anchor="${X(xe) > W - R - 50 ? "end" : "middle"}">${fmtK(xe)}${endLabel}</text>
    <line class="cross" x1="0" x2="0" y1="${T}" y2="${T + ih}" style="display:none"/><circle class="dot" r="4" cx="0" cy="0" style="display:none"/>
    <rect class="hit" x="${L}" y="${T}" width="${iw}" height="${ih}"/></svg><div class="br-tip" hidden></div>`;
  const svg = box.querySelector("svg")!, tip = box.querySelector(".br-tip") as HTMLElement;
  const cross = svg.querySelector(".cross") as SVGLineElement, dot = svg.querySelector(".dot") as SVGCircleElement;
  const move = (ev: PointerEvent) => {
    const r = svg.getBoundingClientRect(), sx = ((ev.clientX - r.left) / r.width) * W;
    const d = Math.round(x0 + ((Math.min(Math.max(sx, L), W - R) - L) / iw) * (x1 - x0)), v = presentDays(m, yearBefore(d), d);
    for (const el of [cross]) { el.setAttribute("x1", String(X(d))); el.setAttribute("x2", String(X(d))); el.style.display = ""; }
    dot.setAttribute("cx", String(X(d))); dot.setAttribute("cy", String(Y(v))); dot.style.display = "";
    tip.hidden = false;
    tip.textContent = `${fmtK(d)} · ${ST_LABEL[st(d)]} · 직전 12개월 ${v}일${v > 183 ? "" : ` (${184 - v}일 부족)`}`;
    const px = (X(d) / W) * r.width;
    tip.style.left = `${Math.min(Math.max(px, 70), r.width - 70)}px`;
  };
  svg.addEventListener("pointermove", move);
  svg.addEventListener("pointerdown", move);
  svg.addEventListener("pointerleave", () => { tip.hidden = true; cross.style.display = "none"; dot.style.display = "none"; });
  return box;
}

const iso = (n: number) => ds(n);
const fmtK = (n: number) => { const s = ds(n); return `${s.slice(0, 4)}.${Number(s.slice(5, 7))}.${Number(s.slice(8))}`; };

export function residencyCard(h: H, r: Residency, inp: ResInput, saveInp: (x: ResInput) => void): HTMLElement {
  const card = h("section", { class: "home-card", "aria-labelledby": "bh-r" });
  const ext = (url: string, text: string) => h("a", { href: /^https?:\/\//.test(url) ? url : "#", target: "_blank", rel: "noopener noreferrer" }, text);
  const commit = () => { saveInp(inp); draw(); };
  const dateIn = (id: string, val: string | undefined, onSet: (v: string | undefined) => void) => {
    const el = h("input", { id, type: "date", value: val ?? "" }) as HTMLInputElement;
    el.addEventListener("change", () => { onSet(el.value || undefined); commit(); });
    return el;
  };
  const fld = (id: string, label: string, input: HTMLElement) => h("label", { class: "bh-field", for: id }, h("span", {}, label), input);

  function draw() {
    const now = new Date(), todayN = dn(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`);
    const m = model(inp), visaN = inp.visa ? dn(inp.visa) : null;
    const targetN = inp.target ? dn(inp.target) : todayN;

    // 입력: 거주비자 · 처음 입국 · 사려는 날 · 출국 기록
    const form = h("div", { class: "bh-form" },
      fld("br-visa", "거주비자(Resident·PRV) 받은 날", dateIn("br-visa", inp.visa, (v) => (inp.visa = v))),
      fld("br-entry", "처음 뉴질랜드에 살러 온 날", dateIn("br-entry", inp.entry, (v) => (inp.entry = v))),
      fld("br-target", "집 사려는 날(계약일)", dateIn("br-target", inp.target, (v) => (inp.target = v))));
    const trips = h("ol", { class: "br-trips" }, ...inp.trips.map((t, i) => {
      const mv = h("input", { type: "checkbox", id: `br-mv-${i}` }) as HTMLInputElement;
      mv.checked = !!t.move;
      mv.addEventListener("change", () => { t.move = mv.checked; commit(); });
      const del = h("button", { type: "button", class: "br-del", "aria-label": `${i + 1}번째 출국 기록 지우기` }, "✕");
      del.addEventListener("click", () => { inp.trips.splice(i, 1); commit(); });
      return h("li", {},
        fld(`br-out-${i}`, "출국", dateIn(`br-out-${i}`, t.out, (v) => (t.out = v ?? ""))),
        fld(`br-back-${i}`, "재입국 (비우면 아직 밖)", dateIn(`br-back-${i}`, t.back, (v) => (t.back = v))),
        h("p", { class: "bh-check" }, mv, h("label", { for: `br-mv-${i}` }, " 한국으로 이사(거주지 옮김)")), del);
    }));
    const add = h("button", { type: "button", class: "br-btn" }, "+ 출국 기록 추가");
    add.addEventListener("click", () => { inp.trips.push({ out: "" }); saveInp(inp); draw(); });
    const ex = h("button", { type: "button", class: "br-btn ghost" }, "예시 넣기: 1년 살다 한국 갔다 다시 온 경우");
    ex.addEventListener("click", () => {
      Object.assign(inp, { visa: "2025-03-01", entry: "2025-03-01", target: "2027-02-01", trips: [{ out: "2025-12-20", back: "2026-01-10" }, { out: "2026-03-01", back: "2027-01-10", move: true }] });
      commit();
    });
    const clr = h("button", { type: "button", class: "br-btn ghost" }, "지우기");
    clr.addEventListener("click", () => { Object.assign(inp, { visa: undefined, entry: undefined, target: undefined, trips: [], pre: undefined }); commit(); });

    const head = [h("h2", { id: "bh-r" }, "🛂 OIO 없이 언제 살 수 있나 — 출입국 계산기"), h("p", { class: "muted" }, r.rule)];
    const inputs = [form, h("h4", {}, "✈️ 뉴질랜드 밖에 있던 기간"), trips, h("p", { class: "br-btns" }, add, ex, clr),
      h("p", { class: "board-note" }, "입력한 날짜는 이 기기에만 저장돼요.")];

    /** 📝 OIO 사전 승인 유효기간: 승인일부터 1년 (LINZ 안내) */
    const preBox = (eFree: number | null): HTMLElement => {
      const box = h("div", { class: "br-pre" }, h("h4", {}, "📝 OIO 사전 승인 유효기간"),
        h("div", { class: "bh-form" }, fld("br-pre", "사전 승인 받은 날", dateIn("br-pre", inp.pre, (v) => (inp.pre = v)))));
      if (!inp.pre) { box.append(h("p", { class: "muted" }, "승인서를 받으면 날짜를 넣어 보세요 — 만료일과 남은 날을 보여 드려요. LINZ 안내: 사전 승인은 1년 유효, 특정 집에 묶이지 않아요.")); return box; }
      const p0 = dn(inp.pre), exp = yearAfter(p0), last = exp - 1, left = last - todayN, span = exp - p0;
      const pc = (n: number) => `${Math.max(0, Math.min(100, ((n - p0) / span) * 100)).toFixed(2)}%`;
      const state = todayN < p0 ? `승인일 전 — ${p0 - todayN}일 뒤부터 유효` : left >= 0 ? `유효 — ${left}일 남음` : `만료됨 (${-left}일 지남) — 다시 신청해야 해요`;
      const edge = (n: number) => ((n - p0) / span < .1 ? " start" : (n - p0) / span > .9 ? " end" : "");
      box.append(
        h("div", { class: "br-pre-kpi" },
          h("div", {}, h("small", {}, "만료일(마지막 날)"), h("strong", {}, fmtK(last))),
          h("div", { class: left >= 0 && todayN >= p0 ? "ok" : "no" }, h("small", {}, "상태"), h("strong", {}, state))),
        h("div", { class: "br-pre-bar", role: "img", "aria-label": `사전 승인 ${fmtK(p0)}부터 ${fmtK(last)}까지, ${state}` },
          h("i", { style: `width:${pc(Math.min(Math.max(todayN, p0), exp))}` }),
          todayN >= p0 && todayN <= exp ? h("b", { class: `br-mk${edge(todayN)}`, style: `left:${pc(todayN)}` }, "오늘") : null,
          eFree != null && eFree > p0 && eFree < exp ? h("b", { class: `br-mk ok${edge(eFree)}`, style: `left:${pc(eFree)}` }, "✓ OIO 불필요") : null),
        h("div", { class: "bh-tl-lab" }, h("span", {}, fmtK(p0)), h("span", {}, "1년"), h("span", {}, fmtK(last))),
        h("ul", { class: "bh-notes" },
          h("li", {}, "1년 안에 집을 사야 해요. 만료 기준이 계약일인지 정산일인지는 승인서 조건을 따르고, 승인서에 적힌 만료일이 있으면 그 날짜가 우선이에요."),
          eFree != null ? h("li", {}, eFree < exp
            ? `${fmtK(eFree)}부터는 OIO 동의 없이도 살 수 있는 날이에요(만료 ${exp - eFree}일 전). 그 뒤 계약이면 사전 승인이 필요 없을 수 있으니 변호사와 확인하세요.`
            : `OIO 없이 살 수 있는 날(${fmtK(eFree)})은 만료 ${eFree - last}일 뒤예요 — 그 사이에 사려면 유효기간 안에 계약해야 해요.`) : "",
          visaN != null && p0 < visaN ? h("li", {}, "⚠️ 승인일이 거주비자 받은 날보다 빨라요 — 날짜를 확인하세요.") : ""));
      return box;
    };

    if (!m) {
      card.replaceChildren(...head, ...inputs, preBox(null), flow(null), srcs());
      return;
    }
    // 입력 점검: 잘못 넣은 날짜는 조용히 무시하지 말고 알려 준다
    const bad: string[] = [];
    inp.trips.forEach((t, i) => {
      const k = `${i + 1}번째 기록`;
      if (!t.out && t.back) bad.push(`${k}: 출국일이 비어 있어 계산에서 빠졌어요`);
      if (t.out && t.back && dn(t.back) < dn(t.out)) bad.push(`${k}: 재입국(${t.back})이 출국(${t.out})보다 빨라요`);
      if (t.out && dn(t.out) < m.entry) bad.push(`${k}: 출국일이 처음 입국일보다 빨라요`);
      if (t.out && !t.back) bad.push(`${k}: 재입국일이 비어 있어 '아직 해외'로 계산해요`);
    });
    const sorted = m.away.slice().sort((x, y) => x.a - y.a);
    for (let i = 1; i < sorted.length; i++) if (sorted[i].a <= sorted[i - 1].b) bad.push("출국 기록 기간이 서로 겹쳐요 — 날짜를 확인하세요");
    if (visaN == null) bad.push("거주비자 받은 날을 넣어야 가능일을 계산해요");

    const c = check(m, visaN, targetN, r.long_days);
    const e = earliest(m, visaN, targetN, r.long_days);
    // 사려는 날과 상관없이: 마지막 재입국(없으면 처음 입국) 이후 가장 빠른 날
    const lastRet = Math.max(m.entry, ...m.away.filter((x) => x.b !== OPEN).map((x) => x.b + 1));
    const eAfter = earliest(m, visaN, lastRet, r.long_days);
    /** d가 가능일이 된 이유 — 그날 처음 풀린 조건 */
    const explain = (d: number): string[] => {
      const out: string[] = [], prev = check(m, visaN, d - 1, r.long_days);
      if (visaN === d) out.push(`거주비자 시작일(${fmtK(d)})`);
      if (!prev.lived) {
        if (yearAfter(m.entry) === d || yearBefore(d) === m.entry) out.push(`처음 입국 ${fmtK(m.entry)} + 12개월`);
        const mv = m.away.filter((x) => x.move && x.b !== OPEN && yearBefore(d) === x.b + 1);
        if (mv.length) out.push(`재입국 ${fmtK(mv[0].b + 1)} + 12개월 — '이사' 기간이 12개월 창에서 완전히 빠지는 날`);
      }
      if (prev.present <= 183) out.push("직전 12개월 체류가 184일이 되는 날");
      return out.length ? out : ["모든 조건이 처음 함께 채워지는 날"];
    };
    const path: "ok" | "oio" | "novisa" = c.ok ? "ok" : c.visa ? "oio" : "novisa";
    // OIO 사전 승인 구간: 승인일(거주비자 전이면 비자일)부터 만료 전날까지
    const pre = inp.pre && visaN != null ? { a: Math.max(dn(inp.pre), visaN), b: yearAfter(dn(inp.pre)) - 1 } : null;
    const preOk = (d: number) => pre != null && d >= pre.a && d <= pre.b;
    const st = (d: number): St => (check(m, visaN, d, r.long_days).ok ? 2 : preOk(d) ? 1 : 0);
    const preFrom = pre && pre.b >= pre.a ? pre.a : null;
    // OIO 없이 가능해지기 전까지만 '승인으로 가능' 구간 (같은 날 이후는 승인 불필요)
    const preTo = pre ? (eAfter != null ? Math.min(pre.b, eAfter - 1) : pre.b) : null;

    // 결과 한 줄
    const big = c.ok
      ? `✅ ${fmtK(targetN)}에는 OIO 동의 없이 살 수 있어요 (직전 12개월 체류 ${c.present}일)`
      : preOk(targetN)
        ? `📝 ${fmtK(targetN)}에는 OIO 사전 승인으로 살 수 있어요 (승인 만료 ${fmtK(pre!.b)})${e != null ? ` — OIO 없이는 ${fmtK(e)}부터` : ""}`
      : e != null
        ? `${fmtK(targetN)}에는 아직 — OIO 동의 없이는 ${fmtK(e)}부터 (${e - targetN}일 뒤)`
        : `${fmtK(targetN)}에는 아직 — 지금 입력으로는 8년 안에 조건을 채우는 날이 없어요`;
    const preMiss = pre && !c.ok && !preOk(targetN)
      ? targetN < pre.a ? `사전 승인은 ${fmtK(pre.a)}부터라 사려는 날에는 아직 못 써요.` : `사전 승인이 ${fmtK(pre.b)}에 만료돼 사려는 날에는 못 써요.`
      : "";

    // 타임라인: 처음 입국 ~ max(목표, 가능일, 마지막 귀국)+60일
    const lastBack = Math.max(0, ...m.away.filter((x) => x.b !== OPEN).map((x) => x.b + 1));
    const t0 = m.entry, t1 = Math.max(targetN, e ?? 0, lastBack, todayN) + 60, span = t1 - t0;
    const pct = (n: number) => `${Math.max(0, Math.min(100, ((n - t0) / span) * 100)).toFixed(2)}%`;
    const w0 = yearBefore(targetN);
    const segs = m.away.map((x) => {
      const b = Math.min(x.b, t1);
      return h("i", { class: `br-away${x.move ? " move" : ""}`, style: `left:${pct(x.a)};width:calc(${pct(b + 1)} - ${pct(x.a)})`, title: `${x.move ? "이사" : "해외"} ${iso(x.a)} ~ ${x.b === OPEN ? "…" : iso(x.b)}` });
    });
    const mark = (n: number, cls: string, label: string) => h("b", { class: `br-mk ${cls}${(n - t0) / span < .1 ? " start" : (n - t0) / span > .9 ? " end" : ""}`, style: `left:${pct(n)}` }, label);
    const tl = h("div", { class: "br-tl", role: "img", "aria-label": `처음 입국 ${iso(t0)}부터 타임라인. ${big}` },
      h("span", { class: "br-win", style: `left:${pct(w0)};width:calc(${pct(targetN)} - ${pct(w0)})`, title: `직전 12개월 ${iso(w0)} ~ ${iso(targetN - 1)}` }),
      h("i", { class: "br-base" }), ...segs,
      pre && pre.b >= t0 && pre.a <= t1 ? h("i", { class: "br-oio", style: `left:${pct(pre.a)};width:calc(${pct(Math.min(pre.b, t1) + 1)} - ${pct(pre.a)})`, title: `OIO 사전 승인 ${iso(pre.a)} ~ ${iso(pre.b)}` }) : null,
      visaN != null && visaN >= t0 && visaN <= t1 ? mark(visaN, "visa", "비자") : null,
      mark(targetN, "tgt", "사려는 날"),
      e != null && e !== targetN ? mark(e, "ok", "✓ 가능") : null);
    const legend = h("p", { class: "bh-legend" },
      h("span", {}, h("i", { class: "bh-key br-k-nz" }), " 뉴질랜드 "), h("span", {}, h("i", { class: "bh-key br-k-away" }), " 여행·출장 "),
      h("span", {}, h("i", { class: "bh-key br-k-move" }), " 이사(거주지 옮김) "), h("span", {}, h("i", { class: "bh-key br-k-win" }), " 사려는 날 직전 12개월"),
      pre ? h("span", {}, h("i", { class: "bh-key br-k-oio" }), " OIO 사전 승인 기간") : "");

    // 183일 게이지
    const gauge = h("div", { class: "br-gauge", role: "img", "aria-label": `직전 12개월 체류 ${c.present}일, 기준 183일 초과` },
      h("i", { class: c.present > 183 ? "ok" : "", style: `width:${(Math.min(365, c.present) / 365 * 100).toFixed(1)}%` }), h("b", { style: `left:${(183 / 365 * 100).toFixed(1)}%` }));
    const checks = h("ul", { class: "br-checks" },
      h("li", { class: c.visa ? "ok" : "no" }, c.visa ? "✓" : "✗", " 거주비자", h("small", { class: "muted" }, visaN != null ? ` ${fmtK(visaN)}~` : " 날짜 입력")),
      h("li", { class: c.lived ? "ok" : "no" }, c.lived ? "✓" : "✗", " 직전 12개월 뉴질랜드에서 살았음", h("small", { class: "muted" }, ` ${fmtK(w0)} ~ ${fmtK(targetN - 1)}`)),
      h("li", { class: c.present > 183 ? "ok" : "no" }, c.present > 183 ? "✓" : "✗", ` 183일 넘게 체류 — ${c.present}일`, gauge));

    // OIO 동의 경로라면: 동의 조건(매 12개월 183일 초과) 미리 점검 — 사려는 날을 동의일로 가정
    let consent: HTMLElement | string = "";
    if (path === "oio") {
      const until = e ?? targetN + 366 * 3;
      const rows: HTMLElement[] = [];
      for (let s = targetN, k = 1; s < until && k <= 4; s = yearAfter(s), k++) {
        const end = yearAfter(s), p = presentDays(m, s, end), future = end > lastBack;
        rows.push(h("li", { class: p > 183 ? "ok" : "no" }, p > 183 ? "✓" : "✗", ` ${k}년차 ${fmtK(s)}~${fmtK(end - 1)}: ${p}일`,
          future ? h("small", { class: "muted" }, " (입력 안 한 앞으로의 출국은 없다고 가정)") : null));
      }
      consent = h("div", { class: "br-consent" }, h("h4", {}, "📝 OIO 동의로 사면 — 동의 조건 미리 보기"),
        h("p", { class: "muted" }, `${fmtK(targetN)}에 동의받았다고 가정, ${e != null ? `평소 거주가 되는 ${fmtK(e)}까지` : "평소 거주가 될 때까지"} 매 12개월 183일 넘게 있어야 해요.`),
        h("ul", { class: "br-checks" }, ...rows));
    }
    const warn: (HTMLElement | string)[] = [];
    if (c.longTrip) warn.push(h("p", { class: "bh-warn" }, `⚠️ 직전 12개월에 ${r.long_days}일 넘는 해외 체류가 있어요. 거주지를 옮긴 게 아니어도 '살았다'로 볼지 판단이 갈릴 수 있어요 — 보수적으로 보려면 '이사'로 체크해 보세요. (${r.long_days}일은 이 계산기의 주의 기준이지 법 조항이 아니에요)`));
    if (m.away.some((x) => x.move || x.days >= r.long_days)) warn.push(h("p", { class: "bh-warn" }, "⚠️ ", r.visa_note));

    // 숫자 타일: 지금 며칠, 183일까지 며칠 부족, 12개월 거주까지 며칠, 가능일까지 며칠
    const livedOn = c.lived ? targetN : firstDay(targetN, (d) => check(m, visaN, d, r.long_days).lived);
    const presOn = c.present > 183 ? targetN : firstDay(targetN, (d) => presentDays(m, yearBefore(d), d) > 183);
    const lack = Math.max(0, 184 - c.present);
    const tile = (label: string, val: string, sub: string, ok: boolean) =>
      h("div", { class: ok ? "ok" : "no" }, h("small", {}, label), h("strong", {}, val), h("small", { class: "muted" }, sub));
    const kpis = h("div", { class: "bh-kpis br-kpis" },
      tile("직전 12개월 거주", `${c.present}일`, `${fmtK(w0)}~${fmtK(targetN - 1)}`, c.present > 183),
      tile("183일 넘기려면", lack ? `${lack}일 부족` : "✓ 충족", lack && presOn != null ? `계속 머물면 ${presOn - targetN}일 뒤 (${fmtK(presOn)})` : "사려는 날 기준", !lack),
      tile("12개월 거주", c.lived ? "✓ 충족" : livedOn != null ? `${livedOn - targetN}일 더` : "—", c.lived ? "이사로 표시한 기간 없음" : livedOn != null ? `${fmtK(livedOn)}부터` : "", c.lived),
      tile("OIO 없이 사려면", c.ok ? "✓ 지금 가능" : e != null ? `${e - targetN}일 더` : "—", c.ok ? "" : e != null ? `${fmtK(e)}부터 · 앞으로 출국 없다고 가정` : visaN == null ? "거주비자 날짜를 넣어 주세요" : "", c.ok));
    // 이 날짜가 나온 이유(가장 늦게 풀리는 조건)
    const reasons: string[] = !c.ok && e != null ? explain(e) : [];
    const reasonEl = reasons.length ? h("p", { class: "br-reason" }, "📌 이 날짜가 나온 이유: ", h("strong", {}, reasons.join(" · ")),
      h("span", { class: "muted" }, " — 그날 계약해도 직전 12개월(그 전날까지)이 조건을 채워요. 비행 지연·날짜 착오에 대비해 며칠 여유를 두세요.")) : "";
    const why = lack && presOn != null && presOn - targetN > lack
      ? h("p", { class: "board-note" }, `왜 ${lack}일이 아니라 ${presOn - targetN}일? 하루 더 머물 때마다 12개월 창의 가장 오래된 날도 하나씩 빠져요. 빠지는 날이 뉴질랜드에 있던 날이면 체류일이 늘지 않아요 — 아래 그래프에서 선이 183을 넘는 날이 기준이에요.`)
      : "";
    const both = !c.ok && livedOn != null && presOn != null && livedOn > presOn
      ? h("p", { class: "board-note" }, `183일은 ${fmtK(presOn)}에 넘지만, 이사 기간 때문에 '12개월 거주'는 ${fmtK(livedOn)}부터예요 — 둘 다 채우는 날이 기준(음영이 끝나고 선이 183 위에 있는 날).`)
      : "";
    // 그래프 끝 = 직전 12개월이 전부 뉴질랜드 체류(365일)가 되는 날 (없으면 가능일)
    const full = firstDay(Math.max(targetN, e ?? targetN), (d) => presentDays(m, yearBefore(d), d) >= d - yearBefore(d));
    const endN = Math.max(e ?? targetN, presOn ?? targetN, livedOn ?? targetN, full ?? 0);
    const chart = rollChart(h, m, targetN, endN, e, livedOn, full != null && full === endN ? " (365일)" : "", st, pre);
    const stLegend = h("p", { class: "bh-legend br-st-leg" },
      h("span", {}, h("i", { class: "bh-key br-k-s0" }), " 구매 불가 "),
      pre ? h("span", {}, h("i", { class: "bh-key br-k-s1" }), " OIO 승인으로 구매 가능 ") : "",
      h("span", {}, h("i", { class: "bh-key br-k-s2" }), " OIO 없이 구매 가능 "),
      pre ? h("span", { class: "muted" }, " · 점선 = 직전 12개월 체류일(OIO 없이 사는 조건)") : "");

    const headline = h("div", { class: "br-head" },
      preFrom != null && preTo != null && preTo >= preFrom
        ? h("div", { class: "br-head-pre" }, h("small", {}, "📝 OIO 사전 승인으로 구매 가능"),
          h("strong", {}, `${fmtK(preFrom)} ~ ${fmtK(preTo)}`),
          h("small", { class: "muted" }, preTo < pre!.b ? `${fmtK(preTo + 1)}부터는 승인 없이도 가능 (승인 만료 ${fmtK(pre!.b)})` : `승인 만료일까지${eAfter != null ? ` — 그 뒤 OIO 없이 가능한 날은 ${fmtK(eAfter)}` : ""}`))
        : "",
      h("small", {}, `🗓 OIO 없이 살 수 있는 날 — 마지막 재입국(${fmtK(lastRet)}) 이후 가장 빠른 날`),
      h("strong", {}, eAfter != null ? fmtK(eAfter) : visaN == null ? "거주비자 날짜 필요" : "8년 안에 없음"),
      eAfter != null ? h("small", { class: "muted" }, explain(eAfter).join(" · ")) : "");
    card.replaceChildren(...head, ...inputs,
      bad.length ? h("ul", { class: "bh-warn br-bad" }, ...bad.map((b) => h("li", {}, "⚠️ ", b))) : "",
      headline,
      preBox(eAfter),
      h("p", { class: `bh-big${!c.ok && preOk(targetN) ? " pre" : ""}` }, big),
      preMiss ? h("p", { class: "bh-warn" }, "⚠️ ", preMiss) : "",
      reasonEl, kpis, why,
      h("h4", {}, pre ? "📈 날짜별 구매 가능 — 아래 띠: 불가 · OIO 승인으로 가능 · OIO 없이 가능" : "📈 날짜별 '직전 12개월 체류일' — 183 선 위 + 음영 밖이면 충족"), chart, stLegend, both,
      h("h4", {}, "🗓 출입국 타임라인"),
      tl, legend, checks, ...warn, consent,
      flow(path),
      h("ul", { class: "bh-notes" }, h("li", {}, r.count_note), h("li", {}, r.consent_note)),
      srcs());
  }

  /** 판단 흐름: 지금 결과가 지나는 길을 강조 */
  function flow(path: "ok" | "oio" | "novisa" | null): HTMLElement {
    const on = (k: string) => (path === k ? " on" : "");
    return h("ol", { class: "br-flow", "aria-label": "구매 자격 판단 흐름" },
      h("li", { class: `q${path ? " on" : ""}` }, "거주비자(Resident·PRV)가 있나요?",
        h("span", { class: `br-no${on("novisa")}` }, "아니오 → 기존 주택 구매 불가 (호주·싱가포르 국적 등 예외, 투자자 비자는 $500만+ 별도 경로)")),
      h("li", { class: `q${path === "ok" || path === "oio" ? " on" : ""}` }, "직전 12개월 뉴질랜드에서 살았고 183일 넘게 있었나요?",
        h("span", { class: `br-yes${on("ok")}` }, "예 → ✅ OIO 동의 없이 구매")),
      h("li", { class: `a${on("oio")}` }, "아니오 → 📝 OIO '살 집 1채' 동의 — 기본: 집 찾기 전 사전 승인(1년 유효, 경매 가능) / 또는 집 찾은 뒤 조건부 계약으로 신청 → 조건 지키며 살기 → 평소 거주가 되면 조건 끝"));
  }
  const srcs = () => h("p", { class: "board-note" }, "출처: ", ...r.src.flatMap(([u, t], i) => [i ? " · " : "", ext(u, t)]));

  draw();
  return card;
}
