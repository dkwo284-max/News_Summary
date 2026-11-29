// 🧭 영주권 경로 비교: SMC 점수제(6점) · 그린리스트 1단계(Straight to Residence) · 2단계(Work to Residence)
// data/pathways.json (매일 아침 INZ 공식 페이지·대기 시간 표에서 만든 값, AI 없음) + data/processing-history.json(추이)
type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

interface Proc { name: string; p50: string; p90: string; pct: number; d50: number | null; d90: number | null; as_of: string }
interface Check { id: string; src: string; ko: string; ok: boolean | null; quote: string; url: string; stale?: boolean }
type Entry =
  | { kind: "proc"; date: string; key: string; name: string; before: { p50: string; p90: string }; after: { p50: string; p90: string }; delta90: number | null }
  | { kind: "gap"; date: string; before: { d50: number; d90: number }; after: { d50: number; d90: number } }
  | { kind: "check"; date: string; id: string; ko: string; ok: boolean; url: string }
  | { kind: "roles"; date: string; added: string[]; removed: string[]; ict: string[] };
export interface Pathways {
  updated: string; checked_at: string; since: string;
  proc: Partial<Record<"smc" | "gl_str" | "wtr", Proc>>; gap: { d50: number; d90: number } | null;
  checks: Check[]; roles: string[]; roles_status: "ok" | "fail"; roles_ok_at?: string; ict_roles: string[]; watch_roles: string[];
  today: Entry[]; log: Entry[]; links: Record<string, string>;
}
type Hist = Record<string, { date: string; p50: string; p90: string }[]>;

const SVG = "http://www.w3.org/2000/svg";
const safe = (u: string) => (/^https:\/\//i.test(u) ? u : "#");
const ext = { target: "_blank", rel: "noopener noreferrer" };
const ymd = (s: string) => (s ? s.split("-").map((x) => String(Number(x))).join(".") : "");
const md = (s: string) => { const d = new Date(s); return Number.isNaN(d.getTime()) ? "" : `${d.getMonth() + 1}/${d.getDate()}`; };
const DAYS: Record<string, number> = { 일: 1, 주: 7, 개월: 30.4, 년: 365 };
export const toDays = (t: string): number | null => { const m = /^\s*(\d+(?:\.\d+)?)\s*(일|주|개월|년)\s*$/.exec(t || ""); return m ? Number(m[1]) * DAYS[m[2]] : null; };
const weeks = (d: number) => (Math.abs(d) >= 56 ? `${(Math.abs(d) / 30.4).toFixed(1).replace(/\.0$/, "")}개월` : `${Math.round(Math.abs(d) / 7)}주`);
const ROUTES: { key: "smc" | "gl_str" | "wtr"; title: string; badge: string; who: string; steps: string[]; link: string }[] = [
  { key: "smc", title: "SMC 점수제 (6점)", badge: "바로 거주비자", link: "smc",
    who: "숙련도 1~3단계 직무 + SMC 임금 기준이면 직종 무관. NZ 석사(학사 보유, NZ에서 30주+ 풀타임)는 6점.",
    steps: ["잡오퍼 (인증 고용주)", "EOI · 무료 · 즉시 판정", "4개월 안에 본 신청", "결정"] },
  { key: "gl_str", title: "그린리스트 1단계", badge: "바로 거주비자", link: "str",
    who: "내 직무가 그린리스트 1단계(Tier 1) 직종이고 그 직종의 자격·면허·경력 요건을 갖춘 경우.",
    steps: ["잡오퍼 (1단계 직종)", "바로 본 신청 (EOI 없음)", "결정"] },
  { key: "wtr", title: "그린리스트 2단계", badge: "2년 근무 후", link: "wtr",
    who: "내 직무가 그린리스트 2단계(Tier 2) 직종. 취업비자로 일한 뒤 거주비자.",
    steps: ["잡오퍼 (2단계 직종)", "취업비자로 2년 근무", "본 신청", "결정"] },
];

function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>, ...kids: (Node | string)[]): SVGElementTagNameMap[K] {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  el.append(...kids);
  return el;
}

/** 결정까지 걸리는 기간 막대: 진한 칸 = 절반 결정, 연한 칸 = 80% 결정 */
function bars(h: H, d: Pathways): HTMLElement {
  const rows = ROUTES.filter((r) => d.proc[r.key]?.d90 != null);
  const max = Math.max(150, ...rows.map((r) => d.proc[r.key]!.d90!)) * 1.08;
  const ticks = [0, 1, 2, 3, 4, 5, 6, 7, 8].filter((m) => m * 30.4 <= max);
  const list = h("div", { class: "pw-bars", role: "img", "aria-label": rows.map((r) => `${r.title}: 절반 ${d.proc[r.key]!.p50}, 80% ${d.proc[r.key]!.p90}`).join(" · ") });
  for (const r of rows) {
    const p = d.proc[r.key]!;
    const w50 = ((p.d50 ?? p.d90!) / max) * 100, w90 = (p.d90! / max) * 100;
    list.append(h("div", { class: `pw-bar-row k-${r.key}` },
      h("span", { class: "pw-bar-name" }, h("span", {}, r.title, r.key === "wtr" ? h("small", {}, " (2년 근무 뒤 신청부터)") : null), h("b", { class: "pw-val" }, `절반 ${p.p50} · 80% ${p.p90}`)),
      h("span", { class: "pw-track" },
        h("i", { class: "pw-p90", style: `width:${w90.toFixed(1)}%` }),
        h("i", { class: "pw-p50", style: `width:${w50.toFixed(1)}%` }))));
  }
  list.append(h("div", { class: "pw-axis", "aria-hidden": "true" }, ...ticks.map((m) => h("span", { style: `left:${((m * 30.4) / max) * 100}%` }, m ? `${m}개월` : "0"))));
  return list;
}

/** 처리 기간 추이: SMC·그린리스트 1단계의 80%(실선)·절반(점선) */
function trend(h: H, hist: Hist | null): HTMLElement | null {
  if (!hist) return null;
  const series = [{ key: "smc", label: "SMC", cls: "s-smc" }, { key: "gl_str", label: "그린리스트 1단계", cls: "s-str" }]
    .map((s) => ({ ...s, rows: (hist[s.key] ?? []).map((r) => ({ date: r.date, d50: toDays(r.p50), d90: toDays(r.p90) })).filter((r) => r.d90 != null) }))
    .filter((s) => s.rows.length >= 2);
  if (!series.length) return null;
  const dates = [...new Set(series.flatMap((s) => s.rows.map((r) => r.date)))].sort();
  const W = 320, Hh = 130, L = 34, R = 8, T = 8, B = 20;
  const all = series.flatMap((s) => s.rows.flatMap((r) => [r.d50, r.d90])).filter((v): v is number => v != null);
  const lo = Math.max(0, Math.floor((Math.min(...all) - 10) / 30.4)) * 30.4, hi = Math.ceil((Math.max(...all) + 10) / 30.4) * 30.4;
  const x = (dt: string) => L + (dates.length < 2 ? 0 : (dates.indexOf(dt) / (dates.length - 1)) * (W - L - R));
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo || 1)) * (Hh - T - B);
  const g = svg("svg", { viewBox: `0 0 ${W} ${Hh}`, class: "pw-trend", role: "img", "aria-label": `처리 기간 추이 ${ymd(dates[0])}~${ymd(dates[dates.length - 1])}` });
  for (let m = lo; m <= hi + 0.1; m += 30.4) {
    g.append(svg("line", { x1: L, x2: W - R, y1: y(m), y2: y(m), class: "pw-grid" }), svg("text", { x: L - 4, y: y(m) + 3, class: "pw-tick", "text-anchor": "end" }, `${Math.round(m / 30.4)}개월`));
  }
  [dates[0], dates[dates.length - 1]].forEach((dt, i) => g.append(svg("text", { x: x(dt), y: Hh - 5, class: "pw-tick", "text-anchor": i ? "end" : "start" }, ymd(dt).slice(5))));
  for (const s of series) {
    const line = (k: "d50" | "d90") => s.rows.filter((r) => r[k] != null).map((r) => `${x(r.date).toFixed(1)},${y(r[k]!).toFixed(1)}`).join(" ");
    g.append(svg("polyline", { points: line("d90"), class: `pw-line ${s.cls}` }), svg("polyline", { points: line("d50"), class: `pw-line half ${s.cls}` }));
    const last = s.rows[s.rows.length - 1];
    g.append(svg("circle", { cx: x(last.date), cy: y(last.d90!), r: 3, class: `pw-dot ${s.cls}` }));
  }
  return h("figure", { class: "pw-fig" }, g,
    h("figcaption", {}, h("span", { class: "pw-key s-smc" }, "SMC"), h("span", { class: "pw-key s-str" }, "그린리스트 1단계"),
      h("small", {}, ` 실선 80% 결정 · 점선 절반 결정 · ${dates.length}일 기록`)));
}

function entryText(e: Entry): [string, string] {
  if (e.kind === "proc") return ["처리 기간", `${e.name}: 절반 ${e.before.p50} → ${e.after.p50}, 80% ${e.before.p90} → ${e.after.p90}${e.delta90 ? ` (${e.delta90 > 0 ? "+" : "−"}${weeks(e.delta90)})` : ""}`];
  if (e.kind === "gap") return ["경로 차이", `SMC − 그린리스트 1단계 (80% 기준) ${weeks(e.before.d90)} → ${weeks(e.after.d90)}${e.after.d90 < 0 ? " (SMC가 더 빠름)" : ""}`];
  if (e.kind === "check") return ["규정 문장", `${e.ok ? "원문 다시 확인됨" : "원문에서 사라짐 — 규정이 바뀌었을 수 있어요"}: ${e.ko}`];
  return ["그린리스트 직종", [e.added.length ? `추가 ${e.added.length}개${e.added.length <= 4 ? ` (${e.added.join(", ")})` : ""}` : "", e.removed.length ? `삭제 ${e.removed.length}개${e.removed.length <= 4 ? ` (${e.removed.join(", ")})` : ""}` : ""].filter(Boolean).join(" · ")
    + (e.ict.length ? ` · IT·관심 직종: ${e.ict.join(", ")}` : "")];
}

export function pathwaysCard(h: H, d: Pathways, hist: Hist | null): HTMLElement {
  const bad = d.checks.filter((c) => c.ok === false);
  const status = bad.length ? ["warn", `원문 확인 필요 ${bad.length}건`] : d.today.length ? ["warn", `오늘 바뀐 것 ${d.today.length}건`] : ["ok", "원문과 일치"];
  const s = d.proc.smc, g = d.proc.gl_str;

  const verdict = d.gap ? h("p", { class: "pw-verdict" }, "지금 기준 ",
    h("b", {}, d.gap.d90 > 0 ? `그린리스트 1단계가 절반 기준 약 ${weeks(d.gap.d50)}, 80% 기준 약 ${weeks(d.gap.d90)} 빨라요.` : d.gap.d90 < 0 ? `SMC가 약 ${weeks(d.gap.d90)} 빨라요.` : "두 경로 처리 기간이 같아요."),
    " EOI는 즉시 판정이라 SMC 6점이 있으면 어떤 숙련 직무로 취업하든 1단계와 거의 같은 위치예요. 2단계는 2년 근무가 먼저라 SMC 6점보다 훨씬 늦어요.") : null;

  const flow = h("div", { class: "pw-routes" }, ...ROUTES.map((r) => h("article", { class: `pw-route k-${r.key}` },
    h("div", { class: "pw-route-head" }, h("b", {}, r.title), h("span", { class: `pw-badge${r.key === "wtr" ? " slow" : ""}` }, r.badge),
      d.proc[r.key] ? h("span", { class: "pw-route-time" }, `결정 절반 ${d.proc[r.key]!.p50}`) : null),
    h("ol", { class: "pw-steps" }, ...r.steps.map((st) => h("li", {}, st))),
    h("p", { class: "pw-who" }, r.who, " ", d.links[r.link] ? h("a", { href: safe(d.links[r.link]), ...ext }, "원문 ↗") : null))));

  const chk = h("ul", { class: "pw-checks" }, ...d.checks.map((c) => {
    const li = h("li", { class: c.ok ? "ok" : c.ok === false ? "bad" : "unk" }, h("span", { class: "pw-mark", "aria-label": c.ok ? "원문 확인됨" : "확인 필요" }, c.ok ? "✓" : "⚠"),
      h("span", {}, c.ko, c.ok === false ? h("small", { class: "pw-flag" }, " 오늘 원문에서 못 찾았어요 — 규정이 바뀌었을 수 있어요") : null, c.stale ? h("small", { class: "pw-flag" }, " (오늘 못 읽어 어제 기준)") : null));
    if (c.quote) li.append(h("details", {}, h("summary", {}, "원문"), h("q", { lang: "en" }, c.quote), " ", h("a", { href: safe(c.url), ...ext }, "INZ ↗")));
    return li;
  }));

  const roles = h("div", { class: "pw-roles" },
    h("p", { class: "pw-sub" }, `그린리스트 IT 직종 ${d.ict_roles.length}개 (전체 ${d.roles.length}개 중)`, d.roles_status !== "ok" ? h("small", { class: "pw-flag" }, ` 오늘 목록을 못 읽어 ${d.roles_ok_at ? md(d.roles_ok_at) : "이전"} 기준`) : null),
    h("div", { class: "pw-chips" }, ...d.ict_roles.map((r) => h("span", { class: "pw-chip", lang: "en" }, r))),
    h("p", { class: "pw-note" }, d.watch_roles.length ? `관심 직무 중 목록에 있는 것: ${d.watch_roles.join(", ")}` : "ICT Business Analyst · Systems Analyst · Data Analyst · Data Scientist 는 목록에 없어요 → 이런 직무는 SMC로. 들어오면 알림으로 알려 드려요.",
      " 단계(1·2)와 직종별 요건은 ", h("a", { href: safe(d.links.greenlist), ...ext }, "INZ 그린리스트 검색 ↗"), "에서 확인하세요."));

  const LIMIT = 6;
  let n = LIMIT;
  const logBox = h("div", { class: "pw-log" });
  const drawLog = () => {
    if (!d.log.length) { logBox.replaceChildren(h("p", { class: "pw-note" }, `${ymd(d.since)}부터 매일 비교 중이에요. 아직 바뀐 것이 없어요. 처리 기간·경로 차이·규정 문장·그린리스트 직종이 바뀌면 이전 → 이후로 여기에 쌓이고 '오늘의 이민 알림'에도 떠요.`)); return; }
    const ol = h("ol", { class: "pw-entries" }, ...d.log.slice(0, n).map((e) => { const [k, t] = entryText(e); return h("li", { class: `pw-e ${e.kind}` }, h("b", {}, ymd(e.date)), h("span", { class: "pw-ek" }, k), h("span", {}, t)); }));
    const nodes: Node[] = [ol];
    if (d.log.length > n) { const b = h("button", { type: "button", class: "pw-more" }, `더 보기 (${d.log.length - n}건)`); b.onclick = () => { n += 10; drawLog(); }; nodes.push(b); }
    logBox.replaceChildren(...nodes);
  };
  drawLog();

  return h("section", { class: "pw", id: "pathways", "aria-labelledby": "pw-title" },
    h("div", { class: "pw-head" }, h("h2", { id: "pw-title" }, "🧭 영주권 경로 비교"), h("span", { class: `pw-status ${status[0]}` }, status[1]),
      h("span", { class: "pw-meta" }, `INZ 공식 · ${md(d.checked_at)} 확인`)),
    verdict,
    h("h3", {}, "결정까지 걸리는 기간"), bars(h, d),
    s && g ? null : h("p", { class: "pw-note" }, "일부 경로의 처리 기간을 오늘 읽지 못했어요."),
    trend(h, hist),
    h("h3", {}, "경로별 흐름"), flow,
    h("details", { class: "pw-more-box", ...(bad.length ? { open: "" } : {}) }, h("summary", {}, `매일 확인하는 규정 문장 ${d.checks.length}개 ${bad.length ? `· ⚠ ${bad.length}` : "· 모두 ✓"}`), chk),
    h("details", { class: "pw-more-box" }, h("summary", {}, "그린리스트 IT 직종"), roles),
    h("h3", {}, `🗂 변경 이력 ${d.log.length ? `${d.log.length}건` : ""}`), logBox,
    h("p", { class: "pw-note" }, "처리 기간은 INZ 대기 시간 표(절반·80%가 결정된 기간), 규정은 INZ 원문 문장을 매일 아침 비교해요(AI 없음). 요약은 이해를 돕기 위한 것이고 신청 전에는 원문을 확인하세요. ",
      h("a", { href: safe(d.links.wait), ...ext }, "대기 시간 표 ↗")));
}
