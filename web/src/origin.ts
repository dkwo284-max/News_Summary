// 거리 기준 위치(앱 전체 공통): 데일리 브리프 일정 카드·주말 나들이가 같은 기준을 쓴다. 이 기기에만 저장.
export interface Origin { name: string; ll: [number, number] }
export const WAITEMATA: Origin = { name: "와이테마타역", ll: [-36.8443, 174.7676] };
const KEY = "daily-brief:origin";
export function getOrigin(): Origin {
  try {
    const o = JSON.parse(localStorage.getItem(KEY) || "null") as Origin | null;
    if (o && typeof o.name === "string" && Array.isArray(o.ll) && o.ll.length === 2 && o.ll.every((x) => typeof x === "number")) return o;
  } catch { /* 무시 */ }
  return WAITEMATA;
}
export function setOrigin(o: Origin): void {
  try { if (o.name === WAITEMATA.name) localStorage.removeItem(KEY); else localStorage.setItem(KEY, JSON.stringify(o)); } catch { /* 무시 */ }
}
export function kmBetween(a: [number, number], b: [number, number]): number {
  const R = 6371, rad = Math.PI / 180, dLa = (b[0] - a[0]) * rad, dLo = (b[1] - a[1]) * rad;
  const x = Math.sin(dLa / 2) ** 2 + Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin(dLo / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(x));
}
