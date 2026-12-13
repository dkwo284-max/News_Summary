// 🔑 뉴질랜드 집 사기 가이드 — 뉴질랜드 탭 '🔑 집 사기' 칩 (data/home-buying.json, 손으로 확인해 갱신 · 화면은 AI 없음)
//  ① 한눈에(살 때·매년·팔 때 세금, 구매 자격)  ② 단계별 체크리스트(서류·비용·주의, 체크는 이 기기에 저장)
//  ①-2 출입국 계산기(buyres.ts: OIO 동의 없이 살 수 있는 날)  ③ 처음에 필요한 현금 계산 막대  ④ 매년 드는 돈 막대  ⑤ 양도세(bright-line) 0원 되는 날 타임라인  ⑥ 한국과 비교
type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];
type Src = [string, string][];
import { residencyCard, type Residency, type ResInput } from "./buyres";
type PType = "apt" | "town" | "house";
type Route = "pre" | "post";
interface RouteInfo { t: string; when: string; dur: string; what: string; seq: string[]; docs: string[]; offer_note?: string }
interface Step { id: string; t: string; when: string; dur: string; what: string; docs: string[]; cost: [string, number, number][]; warn?: string; tips?: string[]; kr?: string[]; src: Src; seq?: string[]; routes?: Record<Route, RouteInfo> }
export interface BuyGuide {
  checked: string; note: string;
  glance: { ic: string; t: string; v: string; d: string }[];
  steps: Step[];
  tax: { bright_line_years: number; bl_note: string; intent_note: string; kr_note: string; rental_note: string; src: Src };
  yearly: { rates_avg: number; rates_avg_value: number; rates_year: string; rates_note: string; rates_src: Src; maint_pct: number; maint_note: string;
    types?: Record<PType, { label: string; bc: number; bc_range: [number, number]; ins: number; ins_label: string; maint_pct: number; ins_note: string; bc_note: string; maint_note: string }>;
    types_src?: Src; water_note?: string };
  compare: [string, string, string][];
  costs_src: Src;
  residency?: Residency;
}

const safe = (u: string) => (/^https?:\/\//i.test(u) ? u : "#");
const ext = (h: H, url: string, text: string) => h("a", { href: safe(url), target: "_blank", rel: "noopener noreferrer" }, text);
const srcLine = (h: H, src: Src, lead = "출처: ") => h("p", { class: "board-note" }, lead, ...src.flatMap(([u, t], i) => [i ? " · " : "", ext(h, u, t)]));
const nzd = (n: number) => `$${Math.round(n).toLocaleString("en-NZ")}`;
const KEY = "daily-brief:buyhome";
type Saved = { done: Record<string, boolean>; doc: Record<string, boolean>; price?: number; dep?: number; ks?: number; rate?: number; ins?: number; bc?: number; start?: string; main?: boolean; res?: ResInput; mode?: "cash" | "loan"; td?: number; ptype?: PType; oio?: Route };
const load = (): Saved => { try { return { done: {}, doc: {}, ...JSON.parse(localStorage.getItem(KEY) || "{}") }; } catch { return { done: {}, doc: {} }; } };
const save = (s: Saved) => { try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* 무시 */ } };

let cache: Promise<BuyGuide | null> | null = null;
export const loadBuyGuide = () => (cache ??= fetch("./data/home-buying.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<BuyGuide>) : null)).catch(() => null));

const numInput = (h: H, id: string, val: number | undefined, ph: string, onChange: (v: number | undefined) => void) => {
  const el = h("input", { id, type: "text", inputmode: "decimal", placeholder: ph, autocomplete: "off" }) as HTMLInputElement;
  const fmt = (v: number | undefined) => (v == null ? "" : v >= 1000 ? Math.round(v).toLocaleString("en-NZ") : String(v));
  el.value = fmt(val);
  el.addEventListener("change", () => { const t = el.value.replace(/[^\d.]/g, ""); const v = t ? Number(t) : undefined; el.value = fmt(v); onChange(v != null && isFinite(v) ? v : undefined); });
  return el;
};
const field = (h: H, id: string, label: string, input: HTMLElement, hint?: string) =>
  h("label", { class: "bh-field", for: id }, h("span", {}, label), input, hint ? h("small", { class: "muted" }, hint) : null);

/** 가로 막대 목록 (하나의 측정값: 같은 색, 값은 글자로 옆에) */
function bars(h: H, rows: { label: string; v: number; note?: string; dim?: boolean }[], unit = (v: number) => nzd(v)): HTMLElement {
  const max = Math.max(1, ...rows.map((r) => r.v));
  return h("ul", { class: "bh-bars" }, ...rows.map((r) => h("li", { title: `${r.label} ${unit(r.v)}${r.note ? ` — ${r.note}` : ""}` },
    h("span", { class: "bh-bl" }, r.label), h("span", { class: "bh-track", "aria-hidden": "true" }, h("i", { class: r.dim ? "dim" : "", style: `width:${Math.max(1, (r.v / max) * 100)}%` })),
    h("span", { class: "bh-bv" }, unit(r.v)))));
}

export function buyGuideView(h: H, g: BuyGuide): HTMLElement {
  const st = load();
  const root = h("div", { class: "bh-view" });
  const set = (p: Partial<Saved>) => { Object.assign(st, p); save(st); draw(); };

  // ① 한눈에
  const glance = h("section", { class: "home-card", "aria-labelledby": "bh-g" }, h("h2", { id: "bh-g" }, "🔑 뉴질랜드 집 사기 — 세금 한눈에"),
    h("div", { class: "bh-glance" }, ...g.glance.map((x) => h("div", { class: "bh-tile" }, h("small", {}, `${x.ic} ${x.t}`), h("strong", {}, x.v), h("p", {}, x.d)))));

  // ② 단계별 체크리스트
  /** OIO 경로(기본 사전 승인)에 맞춘 단계 목록: 사전 승인은 자격 확인 바로 뒤, 집 찾은 뒤 신청은 오퍼 바로 뒤 */
  const steps = (): Step[] => {
    const route: Route = st.oio ?? "pre", oio = g.steps.find((x) => x.id === "oio");
    const rest = g.steps.filter((x) => x.id !== "oio").map((x) =>
      x.id === "offer" && route === "post" && oio?.routes?.post.offer_note ? { ...x, warn: [oio.routes.post.offer_note, x.warn].filter(Boolean).join(" ") } : x);
    if (!oio) return rest;
    const ri = oio.routes?.[route], merged: Step = ri ? { ...oio, t: ri.t, when: ri.when, dur: ri.dur, what: ri.what, seq: ri.seq, docs: ri.docs } : oio;
    const at = rest.findIndex((x) => x.id === (route === "pre" ? "elig" : "offer"));
    rest.splice(at < 0 ? 1 : at + 1, 0, merged);
    return rest;
  };
  let open: string | null = steps().find((s) => !st.done[s.id])?.id ?? null;
  const stepsCard = h("section", { class: "home-card", "aria-labelledby": "bh-s" });
  // ③ 현금 계산 · ④ 매년 · ⑤ 양도세 — 입력이 바뀌면 다시 그린다
  const calcCard = h("section", { class: "home-card", "aria-labelledby": "bh-c" });
  const yearCard = h("section", { class: "home-card", "aria-labelledby": "bh-y" });
  const blCard = h("section", { class: "home-card", "aria-labelledby": "bh-b" });

  const costRange = (s: Step) => s.cost.reduce((a, c) => [a[0] + c[1], a[1] + c[2]], [0, 0]);
  const allCosts = g.steps.flatMap((s) => s.cost);

  function drawSteps() {
    const S = steps(), route: Route = st.oio ?? "pre";
    const doneN = S.filter((s) => st.done[s.id]).length;
    const rseg = h("div", { class: "bh-seg", role: "group", "aria-label": "OIO 동의 경로" }, ...(["pre", "post"] as const).map((k) => {
      const b = h("button", { type: "button", "aria-pressed": String(route === k) }, k === "pre" ? "📝 사전 승인 (기본)" : "🏠 집 찾은 뒤 신청");
      b.addEventListener("click", () => { st.oio = k; save(st); open = "oio"; drawSteps(); });
      return b;
    }));
    stepsCard.replaceChildren(
      h("h2", { id: "bh-s" }, "🧭 단계별 체크리스트 — 순서대로 따라가기"),
      h("div", { class: "bh-route" }, h("small", { class: "muted" }, "OIO 동의가 필요하면 경로 선택 (필요 없으면 그 단계는 건너뛰기)"), rseg),
      h("p", {}, h("strong", {}, `${doneN}/${S.length} 단계 완료`), h("span", { class: "muted" }, " · 단계를 눌러 서류·비용·주의할 점 보기 · 체크는 이 기기에만 저장돼요")),
      h("div", { class: "bh-prog", role: "img", "aria-label": `${S.length}단계 중 ${doneN}단계 완료` }, ...S.map((s) => h("i", { class: st.done[s.id] ? "on" : s.id === open ? "cur" : "", title: s.t }))),
      h("ol", { class: "bh-steps" }, ...S.map((s, i) => {
        const [lo, hi] = costRange(s), docN = s.docs.filter((_, j) => st.doc[`${s.id}:${j}`]).length;
        const head = h("button", { type: "button", class: `bh-sh${st.done[s.id] ? " done" : ""}`, "aria-expanded": String(open === s.id) },
          h("span", { class: "bh-num" }, st.done[s.id] ? "✓" : String(i + 1)),
          h("span", { class: "bh-st" }, h("strong", {}, s.t), h("small", { class: "muted" }, `${s.when} · ${s.dur}${s.docs.length ? ` · 서류 ${docN}/${s.docs.length}` : ""}${hi ? ` · ${lo === hi ? nzd(lo) : `${nzd(lo)}~${nzd(hi)}`}` : ""}`)));
        head.addEventListener("click", () => { open = open === s.id ? null : s.id; drawSteps(); });
        const li = h("li", { class: open === s.id ? "open" : "" }, head);
        if (open === s.id) {
          const doneCb = h("input", { type: "checkbox", id: `bh-done-${s.id}` }) as HTMLInputElement;
          doneCb.checked = !!st.done[s.id];
          doneCb.addEventListener("change", () => { st.done[s.id] = doneCb.checked; save(st); if (doneCb.checked) open = steps().find((x) => !st.done[x.id])?.id ?? null; drawSteps(); });
          li.append(h("div", { class: "bh-body" },
            h("p", {}, s.what),
            s.seq?.length ? h("div", {}, h("h4", {}, "🔢 순서"), h("ol", { class: "bh-seq" }, ...s.seq.map((t) => h("li", {}, t)))) : null,
            s.docs.length ? h("div", {}, h("h4", {}, "📄 필요한 서류"), h("ul", { class: "tz-check" }, ...s.docs.map((d, j) => {
              const k = `${s.id}:${j}`, cb = h("input", { type: "checkbox", id: `bh-${k}` }) as HTMLInputElement;
              cb.checked = !!st.doc[k];
              cb.addEventListener("change", () => { st.doc[k] = cb.checked; save(st); drawSteps(); });
              return h("li", { class: st.doc[k] ? "tz-done" : "" }, cb, h("label", { for: `bh-${k}` }, d));
            }))) : null,
            s.cost.length ? h("div", {}, h("h4", {}, "💸 비용 (대략)"), h("ul", { class: "bh-costs" }, ...s.cost.map(([n, a, b]) => h("li", {}, n, h("b", {}, b ? (a === b ? nzd(a) : `${nzd(a)}~${nzd(b)}`) : "무료"))))) : null,
            s.tips?.length ? h("div", {}, h("h4", {}, "💡 도움 되는 제도"), h("ul", {}, ...s.tips.map((t) => h("li", {}, t)))) : null,
            s.kr?.length ? h("div", {}, h("h4", {}, "🇰🇷 한국 쪽 신고 (해당되는 경우)"), h("ul", {}, ...s.kr.map((t) => h("li", {}, t)))) : null,
            s.warn ? h("p", { class: "bh-warn" }, "⚠️ ", s.warn) : null,
            h("p", { class: "bh-donechk" }, doneCb, h("label", { for: `bh-done-${s.id}` }, " 이 단계 끝냈어요")),
            srcLine(h, s.src)));
        }
        return li;
      })));
  }

  function draw() {
    const DEF_PRICE = 2_000_000;
    const mode = st.mode ?? "cash", isCash = mode === "cash";
    const price = st.price ?? DEF_PRICE, depPct = st.dep ?? 20, ks = st.ks ?? 0, rate = st.rate ?? 5, td = st.td ?? 4, years = 30;
    // 대출 시나리오(비교용으로 항상 계산)
    const lDep = price * depPct / 100, lLoan = Math.max(0, price - lDep);
    const r = rate / 100 / 12, n = years * 12, lMonthly = lLoan && r ? (lLoan * r) / (1 - Math.pow(1 + r, -n)) : lLoan / n;
    const costsFor = (cash: boolean) => allCosts.filter((c) => !(cash && /대출|은행/.test(c[0])));
    const feeOf = (cash: boolean) => { const cs = costsFor(cash), lo = cs.reduce((a, c) => a + c[1], 0), hi = cs.reduce((a, c) => a + c[2], 0); return { lo, hi, mid: (lo + hi) / 2 }; };
    const fCash = feeOf(true), fLoan = feeOf(false), fee = isCash ? fCash : fLoan;
    const dep = isCash ? price : lDep, loan = isCash ? 0 : lLoan, monthly = isCash ? 0 : lMonthly, mid = fee.mid;
    const total = dep + mid, cashOwn = Math.max(0, dep - ks) + mid;
    const fhl = !isCash && depPct < 20 ? (depPct >= 5 ? "보증금 20% 미만: 은행 예외 한도나 First Home Loan(5%) 대상인지 확인" : "보증금 5% 미만은 일반적으로 어려워요") : "";

    // ③ 처음에 필요한 현금 — 전액 현금 / 대출 전환
    const seg = h("div", { class: "bh-seg", role: "group", "aria-label": "구매 방식" }, ...(["cash", "loan"] as const).map((k) => {
      const b = h("button", { type: "button", "aria-pressed": String(mode === k) }, k === "cash" ? "💵 전액 현금" : "🏦 대출 받기");
      b.addEventListener("click", () => set({ mode: k }));
      return b;
    }));
    const inPrice = numInput(h, "bh-price", price, "2,000,000", (v) => set({ price: v }));
    const inDep = numInput(h, "bh-dep", depPct, "20", (v) => set({ dep: v }));
    const inKs = numInput(h, "bh-ks", st.ks, "0", (v) => set({ ks: v }));
    const inRate = numInput(h, "bh-rate", rate, "5", (v) => set({ rate: v }));
    const inTd = numInput(h, "bh-td", td, "4", (v) => set({ td: v }));
    const segs = [{ k: "KiwiSaver", v: Math.min(ks, dep), c: "ks" }, { k: isCash ? "내 돈 매매대금" : "내 돈 보증금", v: Math.max(0, dep - ks), c: "dep" }, { k: "부대비용", v: mid, c: "fee" }].filter((x) => x.v > 0);
    const kpi = (label: string, val: string, sub: string) => h("div", {}, h("small", {}, label), h("strong", {}, val), h("small", { class: "muted" }, sub));

    // 현금 vs 대출 비교 (같은 매매가)
    const y = g.yearly, rates = y.rates_avg * price / y.rates_avg_value;
    // 주택 유형(기본 아파트)별 관리단비·보험·유지보수 — 직접 입력하면 그 값
    const ptype: PType = st.ptype ?? "apt", TY = y.types?.[ptype];
    const typeCost = (k: PType, own: boolean) => {
      const t = y.types?.[k], mp = t?.maint_pct ?? y.maint_pct;
      return { rates, maint: price * mp / 100, mp, ins: own && st.ins != null ? st.ins : t?.ins ?? 0, bc: own && st.bc != null ? st.bc : t?.bc ?? 0 };
    };
    const cur = typeCost(ptype, true);
    const base = cur.rates + cur.maint + cur.ins + cur.bc;
    const lInt1 = lLoan * rate / 100, lTotInt = Math.max(0, lMonthly * n - lLoan);
    const extraCash = price - lDep + (fCash.mid - fLoan.mid); // 현금 매수 때 더 묶이는 돈
    const cmpRows: [string, string, string][] = [
      ["처음 필요한 현금", nzd(price + fCash.mid), nzd(lDep + fLoan.mid)],
      ["대출", "$0", nzd(lLoan)],
      [`월 상환 (${years}년 원리금)`, "$0", nzd(lMonthly)],
      ["첫해 대출 이자", "$0", nzd(lInt1)],
      ["매년 드는 돈 (첫해)", nzd(base), nzd(base + lInt1)],
      [`${years}년 총 이자`, "$0", nzd(lTotInt)],
      [`더 묶이는 돈의 예금 이자 (${td}% 예시, 세전)`, `연 ${nzd(extraCash * td / 100)}`, "—"],
    ];
    const cmp = h("table", { class: "bh-table bh-cmp" },
      h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", { class: isCash ? "on" : "" }, "💵 전액 현금"), h("th", { class: isCash ? "" : "on" }, `🏦 대출 (보증금 ${depPct}%, ${rate}%)`))),
      h("tbody", {}, ...cmpRows.map(([a, c1, c2]) => h("tr", {}, h("th", {}, a), h("td", { class: isCash ? "on" : "" }, c1), h("td", { class: isCash ? "" : "on" }, c2)))));
    const cashTips = h("ul", { class: "bh-notes" },
      h("li", {}, "대출 조건(finance) 없이 오퍼할 수 있어 협상·경쟁에서 유리해요. 대신 실사(LIM·건물 검사)는 꼭 조건으로 넣거나 계약 전에 끝내세요."),
      h("li", {}, "변호사가 자금세탁방지(AML) 확인으로 자금 출처를 자세히 물어요 — 한국에서 보낸 송금 내역·예금·매각 대금 등 돈이 만들어진 경로를 준비."),
      h("li", {}, "큰돈을 한국에서 보낼 때는 환율 시점과 한국 쪽 해외송금·해외부동산 신고(체크리스트 '구매 후' 단계)를 함께 확인."),
      h("li", {}, "은행 감정평가는 필수가 아니지만 가격 확인용으로 받아 볼 만해요. 주택 보험도 은행 요구가 없어도 정산일부터 들어 두세요."),
      h("li", {}, "부대비용에서 대출 등록·은행 수수료는 빠져요."));

    calcCard.replaceChildren(
      h("h2", { id: "bh-c" }, "💰 처음에 필요한 현금"),
      seg,
      h("div", { class: "bh-form" }, field(h, "bh-price", "매매가 (NZ$)", inPrice, "예시 $2,000,000"),
        ...(isCash ? [field(h, "bh-ks", "KiwiSaver 인출 (NZ$)", inKs, "첫 집이면"), field(h, "bh-td", "예금 금리 % (비교용)", inTd, "예시 — 현금을 예금에 둘 때")]
          : [field(h, "bh-dep", "보증금 %", inDep, "보통 20"), field(h, "bh-ks", "KiwiSaver 인출 (NZ$)", inKs, "첫 집이면"), field(h, "bh-rate", "대출 금리 %", inRate, "예시 — 실제 금리로")])),
      h("div", { class: "bh-stack", role: "img", "aria-label": segs.map((x) => `${x.k} ${nzd(x.v)}`).join(", ") },
        ...segs.map((x) => h("i", { class: `bh-${x.c}`, style: `flex:${x.v}`, title: `${x.k} ${nzd(x.v)}` }))),
      h("p", { class: "bh-legend" }, ...segs.flatMap((x) => [h("span", {}, h("i", { class: `bh-key bh-${x.c}` }), ` ${x.k} ${nzd(x.v)} `)])),
      h("div", { class: "bh-kpis" },
        kpi("필요한 현금 합계", nzd(total), `부대비용 ${nzd(fee.lo)}~${nzd(fee.hi)} 가운데값`),
        kpi("그중 내 통장에서", nzd(cashOwn), "KiwiSaver 제외"),
        ...(isCash
          ? [kpi("대출", "$0", "월 상환 없음"), kpi("매년 드는 돈", nzd(base), `${TY?.label ?? ""} 기준 rates·관리단비·보험·유지보수`)]
          : [kpi("대출", nzd(loan), `가계 소득 ${nzd(loan / 6)} 이상이면 DTI 6배 안`), kpi(`월 상환 (${years}년 원리금)`, nzd(monthly), `주당 ${nzd(monthly * 12 / 52)}`)])),
      fhl ? h("p", { class: "bh-warn" }, "⚠️ ", fhl) : "",
      isCash ? h("div", {}, h("h4", {}, "💵 전액 현금으로 살 때"), cashTips) : "",
      h("h4", {}, "⚖️ 같은 집, 전액 현금 vs 대출"), cmp,
      h("p", { class: "board-note" }, "대출 쪽은 위 보증금·금리(대출 모드에서 바꿀 수 있음)로 계산한 원리금 균등 상환 대략치예요. 예금 이자는 세금 전이고, 집값 상승·환율은 넣지 않았어요."),
      srcLine(h, g.costs_src, "부대비용(변호사·LIM·건물 검사·감정평가·은행·이사) 범위: "));

    // ④ 매년 드는 돈 — 아파트 / 타운하우스 / 단독주택
    const interest = loan * rate / 100;
    const tseg = h("div", { class: "bh-seg", role: "group", "aria-label": "주택 유형" }, ...(["apt", "town", "house"] as const).map((k) => {
      const b = h("button", { type: "button", "aria-pressed": String(ptype === k) }, y.types?.[k]?.label ?? k);
      b.addEventListener("click", () => set({ ptype: k, ins: undefined, bc: undefined }));
      return b;
    }));
    const inIns = numInput(h, "bh-ins", st.ins, TY ? `${nzd(TY.ins)} (평균)` : "견적 받아 입력", (v) => set({ ins: v }));
    const inBc = numInput(h, "bh-bc", st.bc, TY ? (TY.bc ? `${nzd(TY.bc)} (어림값)` : "0 (없음)") : "", (v) => set({ bc: v }));
    const rows = [
      { label: "대출 이자(첫해)", v: interest },
      { label: `rates (${y.rates_year})`, v: cur.rates, note: y.rates_note },
      { label: "관리단비", v: cur.bc, dim: st.bc == null, note: TY?.bc_note },
      { label: TY?.ins_label ?? "주택 보험", v: cur.ins, dim: st.ins == null, note: TY?.ins_note },
      { label: `유지보수 ${cur.mp}%`, v: cur.maint, note: TY?.maint_note ?? y.maint_note, dim: true },
    ].filter((x) => x.v > 0);
    const sum = rows.reduce((a, x) => a + x.v, 0);
    // 같은 매매가로 세 유형 나란히 (기본값 기준)
    const tkeys = (["apt", "town", "house"] as const).filter((k) => y.types?.[k]);
    const tc = Object.fromEntries(tkeys.map((k) => [k, typeCost(k, k === ptype)])) as Record<PType, ReturnType<typeof typeCost>>;
    const trow = (label: string, f: (x: ReturnType<typeof typeCost>) => number) =>
      h("tr", {}, h("th", {}, label), ...tkeys.map((k) => h("td", { class: k === ptype ? "on" : "" }, nzd(f(tc[k])))));
    const ttable = tkeys.length ? h("table", { class: "bh-table bh-cmp" },
      h("thead", {}, h("tr", {}, h("th", {}, ""), ...tkeys.map((k) => h("th", { class: k === ptype ? "on" : "" }, y.types![k].label)))),
      h("tbody", {}, trow("rates", (x) => x.rates), trow("관리단비", (x) => x.bc), trow("보험", (x) => x.ins), trow("유지보수", (x) => x.maint),
        trow("합계/년", (x) => x.rates + x.bc + x.ins + x.maint), trow("월", (x) => (x.rates + x.bc + x.ins + x.maint) / 12))) : "";
    yearCard.replaceChildren(
      h("h2", { id: "bh-y" }, "📅 매년 드는 돈 — 세금은 rates 하나"),
      tseg,
      h("div", { class: "bh-form" }, field(h, "bh-bc", "관리단비 (NZ$/년)", inBc, TY && TY.bc_range[1] ? `보통 ${nzd(TY.bc_range[0])}~${nzd(TY.bc_range[1])}` : "단독주택은 보통 없음"),
        field(h, "bh-ins", `${TY?.ins_label ?? "주택 보험"} (NZ$/년)`, inIns, "견적 받으면 바꿔 넣기")),
      bars(h, rows),
      h("p", {}, h("strong", {}, `합계 약 ${nzd(sum)}/년`), h("span", { class: "muted" }, ` · 월 ${nzd(sum / 12)} · 주 ${nzd(sum / 52)}`)),
      TY ? h("ul", { class: "bh-notes" }, h("li", {}, TY.bc_note), h("li", {}, TY.ins_note), h("li", {}, TY.maint_note), y.water_note ? h("li", {}, y.water_note) : "") : "",
      ttable ? h("h4", {}, `🏠 같은 ${nzd(price)} 집, 유형별 매년 비용 (대출 이자 제외)`) : "", ttable,
      h("div", { class: "bh-none" }, h("small", { class: "muted" }, "뉴질랜드에 없는 세금 "), ...["취득세", "인지세", "중앙정부 재산세", "종부세", "일반 양도세"].map((t) => h("s", {}, t))),
      h("p", { class: "board-note" }, `rates(보유세 역할)는 유형과 상관없이 감정가(CV)에 따라 매겨져서, 오클랜드 평균 주택(${nzd(y.rates_avg_value)}) ${nzd(y.rates_avg)}/년을 집값에 비례해 늘리고 줄인 대략치예요. 관리단비·보험·유지보수 기본값은 평균·어림값이라 매물마다 달라요. ${y.rates_note}`),
      srcLine(h, [...y.rates_src, ...(y.types_src ?? [])]));

    // ⑤ 양도세(bright-line) 0원 되는 날
    const startStr = st.start ?? new Date().toISOString().slice(0, 10);
    const inStart = h("input", { id: "bh-start", type: "date", value: startStr }) as HTMLInputElement;
    inStart.addEventListener("change", () => set({ start: inStart.value || undefined }));
    const mainCb = h("input", { id: "bh-main", type: "checkbox" }) as HTMLInputElement;
    mainCb.checked = st.main ?? true;
    mainCb.addEventListener("change", () => set({ main: mainCb.checked }));
    const s0 = new Date(`${startStr}T00:00:00`), yrs = g.tax.bright_line_years;
    const end = new Date(s0); end.setFullYear(end.getFullYear() + yrs);
    const today = new Date(), span = end.getTime() - s0.getTime();
    const pct = Math.max(0, Math.min(100, ((today.getTime() - s0.getTime()) / span) * 100));
    const left = Math.ceil((end.getTime() - today.getTime()) / 86400000);
    const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const isMain = mainCb.checked;
    blCard.replaceChildren(
      h("h2", { id: "bh-b" }, "📉 팔 때 세금(bright-line) — 언제부터 0원?"),
      h("div", { class: "bh-form" }, field(h, "bh-start", "소유권 이전일(보통 정산일)", inStart), h("p", { class: "bh-check" }, mainCb, h("label", { for: "bh-main" }, " 내가 살 집(본인 거주)"))),
      h("div", { class: "bh-tl", role: "img", "aria-label": `${iso(s0)}부터 ${iso(end)}까지 과세 기간` },
        h("i", { class: `bh-tl-bar${isMain ? " main" : ""}` }), today >= s0 ? h("b", { class: `bh-tl-now${pct < 8 ? " start" : pct > 92 ? " end" : ""}`, style: `left:${pct}%` }, "오늘") : null),
      h("div", { class: "bh-tl-lab" }, h("span", {}, iso(s0)), h("span", {}, `${yrs}년`), h("span", {}, iso(end))),
      h("p", { class: "bh-big" }, left > 0
        ? (isMain ? `본인이 살던 집이면 보통 처음부터 과세 제외 — 투자용이라면 ${iso(end)} 이후 매도 계약부터 0원 (${left}일 남음)` : `${iso(end)} 이후 매도 계약부터 bright-line 세금 0원 (${left}일 남음)`)
        : `2년이 지났어요 — bright-line 세금 0원`),
      h("ul", { class: "bh-notes" }, h("li", {}, g.tax.bl_note), h("li", {}, g.tax.intent_note), h("li", {}, g.tax.rental_note), h("li", {}, "🇰🇷 ", g.tax.kr_note)),
      srcLine(h, g.tax.src));
  }

  const compare = h("section", { class: "home-card", "aria-labelledby": "bh-k" }, h("h2", { id: "bh-k" }, "🇰🇷↔🇳🇿 집 세금 비교"),
    h("table", { class: "bh-table" }, h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "🇰🇷 한국"), h("th", {}, "🇳🇿 뉴질랜드"))),
      h("tbody", {}, ...g.compare.map(([a, b, c]) => h("tr", {}, h("th", {}, a), h("td", {}, b), h("td", {}, c))))),
    h("p", { class: "board-note" }, "한국 쪽은 큰 틀만 적었어요(세율·감면은 조건마다 다름)."));

  drawSteps();
  draw();
  const resInp: ResInput = { trips: [], ...st.res };
  const resCard = g.residency ? residencyCard(h, g.residency, resInp, (x) => { st.res = x; save(st); }) : "";
  root.append(glance, resCard, stepsCard, calcCard, yearCard, blCard, compare,
    h("p", { class: "board-note" }, `확인 ${g.checked} · 법률·세무·금융 자문이 아니에요. 계약 전 변호사, 대출은 은행·어드바이저, 세금은 IRD·세무사에게 확인하세요. 비용은 업체마다 다른 대략 범위예요.`));
  return root;
}
