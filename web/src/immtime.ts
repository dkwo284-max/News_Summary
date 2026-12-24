// 이민 탭의 시간 그림 두 가지 (AI 없음):
//  - 앞으로 시행되는 규정: 기사·INZ 공지에서 모은 시행일(rule-dates.json)을 오늘부터의 시간 축에 놓는다
//  - 오늘 신청하면 언제 결정될까: INZ 처리 기간(절반·80%)을 근무일(주말·전국 공휴일 제외)로 옮겨 날짜로 보여 준다
import { nationalHolidays } from "./calendar";
import type { ProcessingItem } from "./types";
import { EN, daysBetween, md, nzToday, safeUrl, sourceName, type H } from "./ui";

const DAY = 864e5;
const iso = (d: Date): string => d.toISOString().slice(0, 10);
const utc = (s: string): Date => new Date(s.slice(0, 10) + "T00:00:00Z");

/** 시간 축의 달 눈금: 많아도 max 개 안팎이 되게 두 달·석 달에 하나씩 */
function monthAxis(h: H, from: string, to: string, max: number): HTMLElement {
  const a = utc(from).getTime(), z = utc(to).getTime();
  const step = [1, 2, 3, 6, 12].find((n) => (z - a) / DAY / 30.4 / n <= max) ?? 12;
  const marks: HTMLElement[] = [];
  for (let d = new Date(Date.UTC(utc(from).getUTCFullYear(), utc(from).getUTCMonth() + 1, 1)); d.getTime() < z; d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + step, 1))) {
    const x = ((d.getTime() - a) / (z - a)) * 100;
    if (x > 97) break;
    marks.push(h("small", { style: `left:${x.toFixed(1)}%` }, `${d.getUTCMonth() + 1}월`));
  }
  return h("div", { class: "mx", "aria-hidden": "true" }, ...marks);
}

// ── 앞으로 시행되는 규정 ──
export interface RuleDate { date: string; prec: "day" | "month"; topic: string; title: string; level: number; official: boolean; note: string; sources: { name: string; url: string }[] }
const LEVEL = EN ? ["For information", "Medium impact", "High impact"] : ["참고", "영향 보통", "영향 큼"];
export function ruleTimeline(h: H, all: RuleDate[]): HTMLElement | null {
  const today = nzToday();
  const items = all.filter((r) => (r.prec === "month" ? r.date.slice(0, 7) >= today.slice(0, 7) : r.date >= today)).sort((x, y) => x.date.localeCompare(y.date));
  if (!items.length) return null;
  // 축 끝: 마지막 시행일이 든 달의 다음 달 말 (짧아도 반년)
  const last = utc(items[items.length - 1].date);
  const end = iso(new Date(Math.max(Date.UTC(last.getUTCFullYear(), last.getUTCMonth() + 2, 0), utc(today).getTime() + 184 * DAY)));
  const span = daysBetween(today, end);
  const rows = items.map((r) => {
    const n = daysBetween(today, r.date), x = Math.max(0, Math.min(100, (n / span) * 100)), flip = x > 55;
    const when = r.prec === "month" ? (EN ? `in ${utc(r.date + "-01").toLocaleDateString("en-NZ", { month: "short", timeZone: "UTC" })}` : `${+r.date.slice(5, 7)}월 중`) : md(r.date);
    const btn = h("button", { type: "button", class: `rl${flip ? " flip" : ""}`, "aria-expanded": "false", style: `--x:${x.toFixed(1)}%` },
      h("i", { class: `k${r.level}`, "aria-hidden": "true" }),
      h("span", {}, h("b", {}, when), " ", h("span", {}, r.title), " ", h("small", {}, r.prec === "month" ? "" : n > 0 ? `D-${n}` : "오늘"), h("span", { class: "sr-only" }, ` ${LEVEL[r.level]}`)));
    const more = h("div", { class: "rl-more" }, h("p", {}, r.note),
      h("p", { class: "rl-src" }, h("span", {}, r.official ? "🏛 공식 발표" : "📰 언론·자문사 보도"), ...r.sources.flatMap((s) => [" · ", h("a", { href: safeUrl(s.url), target: "_blank", rel: "noopener noreferrer" }, h("span", {}, sourceName(s.name)), " ↗")])));
    more.hidden = true;
    btn.addEventListener("click", () => { more.hidden = !more.hidden; btn.setAttribute("aria-expanded", String(!more.hidden)); });
    return h("li", {}, btn, more);
  });
  return h("section", { class: "home-card rt", "aria-labelledby": "rt-title" },
    h("h2", { id: "rt-title" }, h("span", {}, "앞으로 시행되는 규정"), " ", h("small", {}, "기사·INZ 공지에서 모음")),
    h("div", { class: "rls" }, h("div", { class: "tdy", "aria-hidden": "true" }, "오늘"), h("ol", {}, ...rows), monthAxis(h, today, end, 9)),
    h("p", { class: "lg" }, ...[2, 1, 0].map((k) => h("span", {}, h("i", { class: `dot k${k}`, "aria-hidden": "true" }), h("span", {}, LEVEL[k]))), h("span", {}, "줄을 누르면 내용과 출처")));
}

// ── 오늘 신청하면 언제 결정될까 ──
const SHORT: Record<string, string> = EN
  ? { pswv: "Post-study", aewv: "Work (AEWV)", smc: "Skilled (SMC)", gl_str: "Green List", wtr: "Work to Res.", pr: "Permanent", citizenship: "Citizenship" }
  : { pswv: "졸업 후 PSWV", aewv: "취업비자 AEWV", smc: "숙련 이민 SMC", gl_str: "그린리스트 즉시", wtr: "취업 후 영주권", pr: "영구영주권", citizenship: "시민권" };
/** "5.5주"·"4개월"·"10일" 뒤의 날짜. 주·일은 근무일(하루 5일씩, 공휴일 제외), 개월은 달력 그대로 */
export function decisionDate(from: string, dur: string, off: Set<string>): string | null {
  const m = /([\d.]+)\s*(일|주|개월)/.exec(dur || "");
  if (!m) return null;
  const d = utc(from), n = parseFloat(m[1]);
  if (m[2] === "개월") {
    const day = d.getUTCDate();
    d.setUTCDate(1);
    d.setUTCMonth(d.getUTCMonth() + Math.floor(n));
    d.setUTCDate(Math.min(day, new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate()));   // 1월 31일 + 1개월 = 2월 말
    d.setUTCDate(d.getUTCDate() + Math.round((n % 1) * 30));
    return iso(d);
  }
  let left = Math.ceil(m[2] === "주" ? n * 5 : n);
  while (left > 0) {
    d.setUTCDate(d.getUTCDate() + 1);
    if (d.getUTCDay() % 6 && !off.has(iso(d))) left--;
  }
  return iso(d);
}
export function decisionCard(h: H, items: ProcessingItem[]): HTMLElement | null {
  const today = nzToday(), y = +today.slice(0, 4);
  const off = nationalHolidays(y, y + 1);
  const rows = items.map((p) => ({ p, a: p.p50 ? decisionDate(today, p.p50, off) : null, z: decisionDate(today, p.p90, off) }))
    .filter((r): r is { p: ProcessingItem; a: string | null; z: string } => !!r.z).sort((r, s) => r.z.localeCompare(s.z));
  if (!rows.length) return null;
  const end = iso(new Date(utc(rows[rows.length - 1].z).getTime() + 12 * DAY)), span = daysBetween(today, end);
  const x = (d: string) => ((daysBetween(today, d) / span) * 100).toFixed(1);
  const other = [...new Set(rows.filter((r) => r.p.pct && r.p.pct !== 80).map((r) => EN ? `${SHORT[r.p.key] ?? r.p.name} ${r.p.pct}%` : `${SHORT[r.p.key] ?? r.p.name}은 ${r.p.pct}%`))];
  return h("section", { class: "home-card dd", "aria-labelledby": "dd-title" },
    h("h2", { id: "dd-title" }, h("span", {}, "오늘 신청하면 언제 결정될까"), " ", h("small", {}, "대략")),
    h("ul", {}, ...rows.map(({ p, a, z }) => h("li", { class: "dr", title: `${p.name} · ${p.p50 ? `절반 ${p.p50}, ` : ""}${p.pct ?? 80}% ${p.p90}${p.status === "stale" ? ` (${md(p.as_of)} 기준)` : ""}` },
      h("b", {}, SHORT[p.key] ?? p.name),
      h("span", { class: "ax", "aria-hidden": "true" }, h("i", { style: `width:${x(z)}%` }), a ? h("u", { style: `left:${x(a)}%` }) : null),
      h("small", {}, a ? h("span", {}, `${md(a)} ~ `) : h("span", {}, "~ "), h("b", {}, md(z)))))),
    h("div", { class: "dr ft", "aria-hidden": "true" }, h("b", {}), h("span", { class: "ax n" }, monthAxis(h, today, end, 4)), h("small", {})),
    h("p", { class: "nt" }, h("i", { class: "dot now", "aria-hidden": "true" }), h("span", {}, "신청 절반이 끝나는 때"), " · ", h("span", {}, `${EN ? "bar end" : "막대 끝"} = 80%${other.length ? ` (${other.join(", ")})` : ""}`), " · ", h("span", {}, "공휴일을 뺀 어림값이라 실제와 다를 수 있어요")));
}
