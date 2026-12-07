// 주말 나들이 생활 기능: 학교 방학(붐빔·방학 프로그램) · 주말 예약 챙기기 · 다녀온 곳 기록(별점) — 모두 이 기기에만 저장, AI 없음
export interface CalEvent { date: string; end?: string; title: string; kind: string; family?: boolean; free?: boolean; note?: string; url?: string; place?: string; tentative?: boolean }
export interface Visit { d: string; s: number }   // 다녀온 날(YYYY-MM-DD) · 별점 1~5

const VISIT_KEY = "daily-brief:leisure-visits";

export function loadVisits(): Record<string, Visit> {
  try {
    const v = JSON.parse(localStorage.getItem(VISIT_KEY) || "{}") as Record<string, Visit>;
    return v && typeof v === "object" ? v : {};
  } catch { return {}; }
}
export function saveVisit(id: string, v: Visit | null): Record<string, Visit> {
  const all = loadVisits();
  if (v) all[id] = v; else delete all[id];
  try { localStorage.setItem(VISIT_KEY, JSON.stringify(all)); } catch { /* 저장 불가 — 화면에서만 */ }
  return all;
}

export const nzDate = (d = new Date()): string => d.toLocaleDateString("sv-SE", { timeZone: "Pacific/Auckland" });
export const nzDow = (d = new Date()): number => ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(new Intl.DateTimeFormat("en-US", { timeZone: "Pacific/Auckland", weekday: "short" }).format(d));
const addDays = (iso: string, n: number): string => new Date(Date.parse(iso) + n * 864e5).toISOString().slice(0, 10);
const md = (iso: string): string => `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}`;

/** 오늘 또는 앞으로 7일 안에 걸친 학교 방학 (calendar.json 의 kind "school") */
export function schoolHoliday(events: CalEvent[], today = nzDate()): { ev: CalEvent; now: boolean; label: string } | null {
  const soon = addDays(today, 7);
  const ev = events.filter((e) => e.kind === "school").find((e) => e.date <= soon && (e.end || e.date) >= today);
  if (!ev) return null;
  const now = ev.date <= today;
  return { ev, now, label: now ? `🏫 지금 학교 방학 중 (~${md(ev.end || ev.date)})` : `🏫 ${md(ev.date)}부터 학교 방학 (~${md(ev.end || ev.date)})` };
}

/** 방학 기간과 겹치고 앞으로 14일 안에 열리는 가족 행사(방학 프로그램) */
export function holidayPrograms(events: CalEvent[], hol: CalEvent, today = nzDate()): CalEvent[] {
  const until = addDays(today, 14), hEnd = hol.end || hol.date;
  return events.filter((e) => e.kind !== "school" && e.family !== false && e.date <= until && (e.end || e.date) >= today && e.date <= hEnd && (e.end || e.date) >= hol.date).slice(0, 4);
}

/** 예약 챙기기: 목·금·토에 이번 주말 갈 만한 곳(즐겨찾기·주말 코스·좋았던 곳) 중 예약이 필요한 곳 */
export function bookingDue<T extends { id: string; details?: { booking?: string } }>(cands: T[], dow = nzDow()): { due: boolean; list: T[] } {
  const due = dow === 4 || dow === 5 || dow === 6;
  const seen = new Set<string>();
  const list = cands.filter((f) => (f.details?.booking === "required" || f.details?.booking === "recommended") && !seen.has(f.id) && seen.add(f.id));
  return { due, list };
}

/** '오늘 뭐 하지' 점수 보정과 이유: 안 가 본 곳 먼저, 별로였던 곳은 뒤로 */
export function visitAdjust(v: Visit | undefined): { score: number; why: string } {
  if (!v) return { score: -2, why: "🆕 안 가 본 곳" };
  if (v.s <= 2) return { score: 20, why: `지난번 별로였음(★${v.s})` };
  if (v.s >= 4) return { score: 1, why: `지난번 ★${v.s}` };
  return { score: 4, why: `${md(v.d)}에 다녀옴` };
}

export const STAR_OPTS: [string, string][] = [["", "📒 다녀온 곳 기록…"], ["5", "★★★★★ 또 갈래요"], ["4", "★★★★ 좋았어요"], ["3", "★★★ 보통"], ["2", "★★ 별로"], ["1", "★ 다신 안 가요"], ["x", "기록 지우기"]];
