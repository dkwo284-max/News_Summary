// 화면 공통 도구: 선 아이콘(직접 그린 것) · 시간 표시 · 짧은 알림 · 공유 · 읽음 표시.
// 읽음 표시는 이 기기에만 저장하고 서버로 보내지 않는다. AI 없음.
export type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

/** 영어 화면(i18n.js)인가 — 탭 이름처럼 자리가 좁은 글은 사전 번역 대신 짧은 영어를 따로 쓴다 */
export const EN = typeof window !== "undefined" && !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;

export const safeUrl = (u: string): string => (/^https?:\/\//i.test(u) ? u : "#");

// ── 아이콘 ──
const ICON = {
  pin: "M9 3h6l-1 6 4 4H6l4-4zM12 13v8",
  save: "M6 3h12v18l-6-4.5L6 21z",
  share: "M12 15V3m0 0L7.5 7.5M12 3l4.5 4.5M5 12v8h14v-8",
  down: "m6 9 6 6 6-6",
  close: "M6 6l12 12M18 6 6 18",
  find: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM15.5 15.5l5 5",
} as const;
export function icon(name: keyof typeof ICON): SVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "ic");
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", ICON[name]);
  svg.append(p);
  return svg;
}

// ── 날짜·시간 ──
/** "12월 24일 목" (영어 화면: "Thu 24 Dec") */
export function fmtDay(date: string): string {
  const d = new Date(date.slice(0, 10) + "T12:00:00Z");
  if (Number.isNaN(d.getTime())) return date;
  if (EN) return d.toLocaleDateString("en-NZ", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).replace(",", "");
  return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${"일월화수목금토"[d.getUTCDay()]}`;
}
/** "12/24" */
export const md = (date: string): string => `${+date.slice(5, 7)}/${+date.slice(8, 10)}`;
export function relTime(iso?: string | null): string {
  if (!iso) return "";
  const diff = (Date.now() - new Date(iso).getTime()) / 60000;
  if (!Number.isFinite(diff) || diff < 0) return "";
  if (diff < 60) return `${Math.max(1, Math.round(diff))}분 전`;
  if (diff < 60 * 36) return `${Math.round(diff / 60)}시간 전`;
  return `${Math.round(diff / 1440)}일 전`;
}
/** 오늘 날짜(오클랜드) YYYY-MM-DD — 브리핑·일정이 모두 오클랜드 날짜 기준 */
export const nzToday = (): string => new Date().toLocaleDateString("sv-SE", { timeZone: "Pacific/Auckland" });
export const daysBetween = (a: string, b: string): number => Math.round((Date.parse(b.slice(0, 10)) - Date.parse(a.slice(0, 10))) / 864e5);

/** 출처 이름: 예전 자료에 주소(https://www.…)로 들어 있던 이름도 짧게 */
export function sourceName(name: string): string {
  const s = name.replace(/^https?:\/\//i, "").replace(/^(www|m)\./i, "").replace(/\/+$/, "");
  return s || name;
}

// ── 짧은 알림 ──
let toastEl: HTMLElement | null = null, toastT = 0;
export function toast(msg: string): void {
  toastEl?.remove();
  toastEl = document.createElement("div");
  toastEl.className = "code-toast";
  toastEl.setAttribute("role", "status");
  toastEl.textContent = msg;
  document.body.append(toastEl);
  clearTimeout(toastT);
  toastT = window.setTimeout(() => { toastEl?.remove(); toastEl = null; }, 2600);
}

// ── 공유: 기기의 공유 창 → 없으면 제목과 링크를 복사 ──
export async function shareLink(title: string, url: string): Promise<void> {
  if (navigator.share) {
    try {
      await navigator.share({ title, text: title, url });
      return;
    } catch (e) {
      if ((e as Error).name === "AbortError") return;   // 사용자가 공유 창을 닫음
    }
  }
  try {
    await navigator.clipboard.writeText(`${title}\n${url}`);
    toast("제목과 링크를 복사했어요");
  } catch {
    toast("이 기기에서는 공유할 수 없어요");
  }
}

// ── 읽음 표시 (최근 800건까지) ──
const READ_KEY = "daily-brief:read", READ_MAX = 800;
let read: Set<string> | null = null;
const loadRead = (): Set<string> => {
  if (!read) {
    try {
      const v = JSON.parse(localStorage.getItem(READ_KEY) || "[]") as unknown;
      read = new Set(Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
    } catch { read = new Set(); }
  }
  return read;
};
export const isRead = (id: string): boolean => !!id && loadRead().has(id);
export function setRead(id: string, on: boolean): void {
  if (!id) return;
  const s = loadRead();
  s.delete(id);   // 다시 읽으면 맨 뒤로(오래된 것부터 지움)
  if (on) s.add(id);
  try { localStorage.setItem(READ_KEY, JSON.stringify([...s].slice(-READ_MAX))); } catch { /* 저장 못 해도 이번 화면에는 표시 */ }
}
