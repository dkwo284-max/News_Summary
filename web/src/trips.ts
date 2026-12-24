// 🧭 이달의 여행지 — 달을 고르면 그달에 가기 좋은 뉴질랜드 여행지를 그림 카드 · 지도 · 1년 표로 보여 준다.
// - 글과 별점: data/trips.json (공식 안내를 읽고 사람이 적은 것 — 모양은 scripts/trips.py --check 가 검사)
// - 평균 기온 · 비 온 날: data/trips-climate.json (scripts/trips.py 가 1년에 한 번, 가까운 관측소 기록으로). 없어도 화면은 그대로 뜬다
// - 방학 · 연휴는 calendar.ts, 그림은 trip-art.ts, 지도 모양은 nz-map.ts. AI 없음. ❤ 저장은 이 기기에만
// - 주소: leisure.html#trip-7 (달) · #trip-7-milford (달과 곳)
import { loadCalendar, type CalEvent } from "./calendar";
import { COAST, EAST, LAKES, project, WEST } from "./nz-map";
import { seasonOf, tripScene } from "./trip-art";
import { daysBetween, EN, fmtDay, icon, nzToday, safeUrl, shareLink, type H } from "./ui";

type By = "car" | "fly" | "boat";
interface Leg { by: By; min: number }
interface Span { m: number[]; t: string }
interface Place {
  id: string; orig: string; name: string; short: string; area: string; island: "N" | "S"; ll: [number, number]; lab: "L" | "R"; ly?: number;
  scene: string; themes: string[]; sky?: boolean; go: Leg & { then?: Leg | { km: number }; t: string }; stay: 0 | 1 | 2 | 3; kids: 0 | 1 | 2; kids_t: string;
  m: string; one: string; why: Span[]; warn: Span[]; tip: string; links: { n: string; u: string }[]; src: { n: string; u: string }[]; maps: string; checked: string;
  notice?: { t: string; u: string }; rain_t?: string;
}
interface Month { s: string; t: string; d: string; todo: string[]; pic: string }
interface Fair { from: string; to: string; place: string; title: string; u: string; tentative?: boolean }
interface Trips { updated: string; note: string; months: Record<string, Month>; picks: Record<string, string[]>; events: Fair[]; places: Place[] }
/** rain = 비 온 날을 센 관측소(없으면 wet 도 없음), era = 기온이 관측이 아니라 ERA5 계산값인 곳. years = ERA5 평균의 범위(관측소는 저마다 stations 에) */
interface Avg { hi: number[]; lo: number[]; wet?: number[]; rain?: string; km?: number; era?: number }
interface Climate { years: [number, number]; stations: Record<string, { n: string; n_en: string; years: [number, number] }>; places: Record<string, Avg> }

// ── 말 ── (영어 화면이면 문장을 바로 영어로 쓴다. trips.json 의 xxx_en 은 i18n.js 가 바꿔 준다)
const T = (ko: string, en: string): string => (EN ? en : ko);
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const mon = (m: number): string => T(`${m}월`, MON[m - 1]);
const SEASON = EN ? ["Summer", "Autumn", "Winter", "Spring"] : ["여름", "가을", "겨울", "봄"];
const SYM = ["×", "△", "○", "★"];
const WORD = EN ? ["Off season", "Fair", "Good", "Best"] : ["쉬는 철", "보통", "좋음", "최고"];
const IC: Record<By, string> = { car: "🚗", fly: "✈️", boat: "⛴️" };
const THEME: [string, string][] = [["beach", T("🏖️ 바다", "🏖️ Beach")], ["walk", T("🥾 걷기", "🥾 Walks")], ["wildlife", T("🐬 동물", "🐬 Wildlife")], ["flower", T("🌸 꽃·단풍", "🌸 Flowers, leaves")],
  ["star", T("✨ 별·반딧불", "✨ Stars, glowworms")], ["snow", T("⛷️ 눈", "⛷️ Snow")], ["spa", T("♨️ 온천", "♨️ Hot pools")], ["cruise", T("🚢 배·기차", "🚢 Boats, trains")], ["city", T("🏙️ 도시", "🏙️ Towns")], ["food", T("🍷 먹거리", "🍷 Food, wine")]];
const dur = (n: number): string => {
  const a = Math.floor(n / 60), b = n % 60;
  return T([a && `${a}시간`, b && `${b}분`].filter(Boolean).join(" "), [a && `${a} h`, b && `${b} min`].filter(Boolean).join(" "));
};
const nights = (n: number): string => (n ? T(`${n}박`, `${n} night${n > 1 ? "s" : ""}`) : T("당일", "Day trip"));
const minutes = (p: Place): number => { const t = p.go.then; return p.go.min + (t ? ("km" in t ? (t.km / 80) * 60 : t.min) : 0); };
/** 가는 길을 짧게: "🚗 3시간" · "✈️🚗 약 6시간 10분" */
function way(p: Place): string {
  const g = p.go, t = g.then;
  if (!t) return `${IC[g.by]} ${dur(g.min)}`;
  return "km" in t ? `${IC[g.by]} ${dur(g.min)} + ${IC.car} ${t.km}km` : `${IC[g.by]}${IC[t.by]} ${T("약", "about")} ${dur(Math.round(minutes(p) / 10) * 10)}`;
}
const day = (s: string): Date => new Date(s + "T12:00:00Z");
const iso = (d: Date): string => d.toISOString().slice(0, 10);
const plus = (s: string, n: number): string => iso(new Date(day(s).getTime() + n * 864e5));
/** 날짜 구간: "2/18(목) ~ 2/21(일)" · 아주 길면 해까지 */
function span(a: string, b: string): string {
  const long = daysBetween(a, b) > 45;
  if (EN) {
    const f = (s: string, o: Intl.DateTimeFormatOptions) => day(s).toLocaleDateString("en-NZ", { timeZone: "UTC", day: "numeric", month: "short", ...o }).replace(",", "");
    const o: Intl.DateTimeFormatOptions = long ? { year: "numeric" } : { weekday: "short" };
    return a === b ? f(a, o) : `${f(a, o)} – ${f(b, o)}`;
  }
  const f = (s: string) => (long ? `${s.slice(0, 4)}년 ${+s.slice(5, 7)}월 ${+s.slice(8)}일` : `${+s.slice(5, 7)}/${+s.slice(8)}(${"일월화수목금토"[day(s).getUTCDay()]})`);
  return a === b ? f(a) : `${f(a)} ~ ${f(b)}`;
}
/** 점수가 want 인 달을 이어서: "11~2월" */
function months(p: Place, want: string): string {
  const on = [...p.m].map((c) => c === want);
  if (on.every(Boolean)) return T("1년 내내", "all year");
  const out: string[] = [];
  for (let i = 0; i < 12; i++) {
    if (!on[i] || on[(i + 11) % 12]) continue;
    let j = i;
    while (on[(j + 1) % 12]) j++;
    out.push(i === j ? mon(i + 1) : T(`${i + 1}~${(j % 12) + 1}월`, `${MON[i]}–${MON[j % 12]}`));
  }
  return out.join(" · ");
}
const score = (p: Place, m: number): number => +p.m[m - 1];
const reason = (p: Place, m: number): string => p.why.find((w) => w.m.includes(m))?.t ?? p.one;

// ── 자료 ──
const getJson = <X>(path: string): Promise<X | null> => fetch(path, { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<X>) : null)).catch(() => null);
let cache: Promise<{ d: Trips; c: Climate | null }> | null = null;
const load = () => (cache ??= Promise.all([getJson<Trips>("data/trips.json"), getJson<Climate>("data/trips-climate.json")]).then(([d, c]) => {
  if (!d) { cache = null; throw new Error("trips.json"); }
  return { d, c };
}));
const KEY = "daily-brief:trips";
const loadSaved = (): Set<string> => { try { return new Set(JSON.parse(localStorage.getItem(KEY) || "[]") as string[]); } catch { return new Set(); } };

// ── 계산으로 아는 것: 낮 길이 · 달 없는 밤 ──
/** 그달 15일에 해가 떠 있는 시간(시간) */
export function daylight(lat: number, m: number): number {
  const rad = Math.PI / 180, n = daysBetween("2026-12-31", `2027-${String(m).padStart(2, "0")}-15`);
  const dec = 23.44 * rad * Math.sin((2 * Math.PI * (284 + n)) / 365), f = lat * rad;
  const c = (Math.sin(-0.833 * rad) - Math.sin(f) * Math.sin(dec)) / (Math.cos(f) * Math.cos(dec));
  return (2 * Math.acos(Math.max(-1, Math.min(1, c)))) / rad / 15;
}
/** 그달의 그믐(새 달) 날짜 — 평균 주기로 센 값이라 실제와 하루쯤 다를 수 있다 */
export function newMoons(y: number, m: number): string[] {
  const syn = 29.530588853 * 864e5, ref = Date.UTC(2000, 0, 6, 18, 14), head = `${y}-${String(m).padStart(2, "0")}`;
  const out: string[] = [];
  for (let k = Math.floor((Date.UTC(y, m - 1, 1) - ref) / syn) - 1, i = 0; i < 4; i++, k++) {
    const s = new Date(ref + k * syn).toLocaleDateString("sv-SE", { timeZone: "Pacific/Auckland" });
    if (s.startsWith(head)) out.push(s);
  }
  return out;
}
/** 그달에 걸친 방학과 연휴(주말과 공휴일이 이어져 3일 이상) */
export function breaks(ev: CalEvent[], y: number, m: number): { kind: "school" | "long"; from: string; to: string; names: string[] }[] {
  const first = `${y}-${String(m).padStart(2, "0")}-01`, last = iso(new Date(Date.UTC(y, m, 0, 12)));
  const out: ReturnType<typeof breaks> = ev.filter((e) => e.kind === "school" && e.end && e.date <= last && e.end >= first).map((e) => ({ kind: "school", from: e.date, to: e.end!, names: [] }));
  const hol = new Map(ev.filter((e) => e.kind === "holiday").map((e) => [e.date, e.title]));
  let run: string[] = [];
  for (let s = plus(first, -6); s <= plus(last, 7); s = plus(s, 1)) {
    const wd = day(s).getUTCDay();
    if (wd === 0 || wd === 6 || hol.has(s)) { run.push(s); continue; }
    const names = [...new Set(run.filter((x) => hol.has(x)).map((x) => hol.get(x)!))];
    if (run.length >= 3 && names.length && run[0] <= last && run[run.length - 1] >= first) out.push({ kind: "long", from: run[0], to: run[run.length - 1], names });
    run = [];
  }
  return out;
}

const art = (h: H, p: Place, m: number, cls = "tv-pic"): HTMLElement => h("span", { class: cls }, tripScene(p.scene, m));
const mark = (h: H, s: number, word = true): HTMLElement => h("span", { class: `tv-mk r${s}` }, h("i", { "aria-hidden": "true" }, SYM[s]), word ? WORD[s] : h("span", { class: "sr-only" }, WORD[s]));
/** "13~24°C · 비 8일" (평균 날씨 파일이 있을 때만. 가까운 관측소가 없는 곳은 기온만) */
function weather(c: Climate | null, p: Place, m: number): string {
  const w = c?.places[p.id];
  if (!w) return "";
  const lo = Math.round(w.lo[m - 1]), hi = Math.round(w.hi[m - 1]);
  return T(`${lo}~${hi}°C`, `${lo}–${hi}°C`) + (w.wet ? T(` · 비 ${w.wet[m - 1]}일`, ` · ${w.wet[m - 1]} wet days`) : "");
}
/** 1년 흐름 그림 아래의 설명: 무엇을 그렸고 어디에서 잰 값인지 */
function basis(c: Climate, p: Place, w: Avg): string {
  const st = w.rain ? c.stations[w.rain] : null, era = c.years, far = w.km ? T(`(${w.km}km)`, ` (${w.km} km away)`) : "";
  const at = st ? T(`${st.n} 관측소${far}의 ${st.years[0]}~${st.years[1]}년 기록`, `${st.n_en} weather station${far}, ${st.years[0]}–${st.years[1]}`) : "";
  const calc = T(`기온은 이곳 높이에 맞춰 계산한 ${era[0]}~${era[1]}년 평균(Open-Meteo·ERA5)이라 낮 기온이 실제보다 1~2°C 낮은 편이에요.`,
    `Temperatures are modelled for this altitude, ${era[0]}–${era[1]} (Open-Meteo, ERA5); real daytime highs tend to be 1–2°C warmer.`);
  return T("막대는 하루 평균 최저~최고 기온(°C)", "Bars: average daily low to high (°C).") + (w.wet ? T(", 파란 숫자는 한 달에 비가 1mm 이상 온 날이에요. ", " Blue numbers: days a month with 1 mm of rain or more. ") : T("이에요. ", " "))
    + (st && w.era == null ? T(`${at}이에요(NOAA).`, `Measured at ${at} (NOAA).`)
      : st ? `${calc} ${T(`비는 ${at}이에요(NOAA).`, `Rain was measured at ${at} (NOAA).`)}`
        : `${calc} ${T("가까운 관측소가 없어서 비 온 날은 적지 않았어요.", "No weather station is close by, so wet days are left out.")}`)
    + (p.rain_t ? ` ${p.rain_t}` : "");
}

// ── 홈 · 레저 탭의 작은 카드 ──
export async function tripCard(h: H, cls = "home-card"): Promise<HTMLElement> {
  const { d, c } = await load();
  const t = nzToday(), now = +t.slice(5, 7), next = (now % 12) + 1, by = new Map(d.places.map((p) => [p.id, p]));
  let m = +t.slice(8) > 20 ? next : now;   // 하순이면 다음 달을 먼저: 여행은 미리 잡으니까
  const title = h("h2", { id: "tv-home" }), lead = h("p", { class: "tv-lead" }), posts = h("div", { class: "tv-posts" });
  const more = h("a", { class: "link-btn", href: "leisure.html#trip" }, T("지도와 1년 표로 보기 ›", "See the map and the year ›"));
  const btn = (k: number, label: string) => {
    const b = h("button", { type: "button", class: "chip tv-sm" }, `${label} · ${mon(k)}`);
    b.addEventListener("click", () => { m = k; draw(); });
    return b;
  };
  const bs = [btn(now, T("이번 달", "This month")), btn(next, T("다음 달", "Next month"))];
  function draw(): void {
    const x = d.months[m];
    title.replaceChildren(T(`🧭 ${m}월엔 어디로 갈까`, `🧭 Where to go in ${mon(m)}`));
    lead.replaceChildren(x.t);
    bs.forEach((b, i) => b.setAttribute("aria-pressed", String([now, next][i] === m)));
    posts.replaceChildren(...d.picks[m].slice(0, 3).map((id) => {
      const p = by.get(id)!;
      return h("a", { class: "tv-post", href: `leisure.html#trip-${m}-${id}` }, art(h, p, m), h("b", {}, p.short), h("small", {}, way(p)), c ? h("small", {}, weather(c, p, m)) : null);
    }));
    more.setAttribute("href", `leisure.html#trip-${m}`);
  }
  draw();
  return h("section", { class: `${cls} tv-home`, "aria-labelledby": "tv-home" }, title, lead, h("div", { class: "tv-two" }, ...bs), posts, more);
}

// ── 전체 화면 ──
const X0 = -70, Y0 = -14, VW = 470, VH = 546;   // 지도에서 보이는 네모(땅 좌표)
const SVG = "http://www.w3.org/2000/svg";
const HASH = /^#trip(?:-(\d{1,2}))?(?:-([a-z][a-z-]*))?$/;
/** 한 줄로 선 이름표를 간격 gap 이상으로 벌린다(순서는 그대로, lo~hi 안에서) */
export function spread(want: number[], gap: number, lo: number, hi: number): number[] {
  const y = want.map((v) => Math.min(hi, Math.max(lo, v))), n = y.length;
  const g = n > 1 ? Math.min(gap, (hi - lo) / (n - 1)) : 0;
  for (let k = 0; k < 400; k++) {
    let moved = false;
    for (let i = 0; i + 1 < n; i++) {
      const d = g - (y[i + 1] - y[i]);
      if (d > 0.05) { y[i] -= d / 2; y[i + 1] += d / 2; moved = true; }
    }
    for (let i = 0; i < n; i++) y[i] = Math.min(hi - (n - 1 - i) * g, Math.max(lo + i * g, y[i]));
    if (!moved) break;
  }
  return y;
}

export async function tripsView(h: H): Promise<HTMLElement> {
  const [{ d, c }, cal] = await Promise.all([load(), loadCalendar().catch(() => [] as CalEvent[])]);
  const today = nzToday(), Y = +today.slice(0, 4), M = +today.slice(5, 7);
  const yearOf = (k: number) => (k >= M ? Y : Y + 1);   // 고른 달 = 앞으로 올 그달
  const by = new Map(d.places.map((p) => [p.id, p]));
  const saved = loadSaved();
  const F = { ground: false, stay: -1, kids: false, saved: false, theme: "" };
  const match = (p: Place) => (!F.ground || p.go.by !== "fly") && (F.stay < 0 || (F.stay === 2 ? p.stay >= 2 : p.stay === F.stay)) && (!F.kids || p.kids === 2) && (!F.saved || saved.has(p.id)) && (!F.theme || p.themes.includes(F.theme));
  let m = M, tab: "map" | "year" = "map", sel = "", more = false, open = "";

  const btn = (cls: string, on: () => void, ...kids: (Node | string | null)[]) => {
    const b = h("button", { type: "button", class: cls }, ...kids);
    b.addEventListener("click", on);
    return b;
  };
  const link = (u: string, label: string, cls = "") => h("a", { href: safeUrl(u), target: "_blank", rel: "noopener noreferrer", class: cls }, label);

  // 1) 달 고르기 + 그달 소개
  const monBtns = Array.from({ length: 12 }, (_, i) => ((M - 1 + i) % 12) + 1).map((k) => {
    const b = btn("tv-mon", () => setMonth(k), h("b", {}, mon(k)), h("small", {}, k === M ? T("지금", "Now") : SEASON[seasonOf(k)]));
    b.dataset.k = String(k);
    b.dataset.s = String(seasonOf(k));
    b.setAttribute("aria-label", T(`${yearOf(k)}년 ${k}월, ${SEASON[seasonOf(k)]}`, `${mon(k)} ${yearOf(k)}, ${SEASON[seasonOf(k)]}`));
    return b;
  });
  const head = h("div", { class: "tv-head" });
  const top = h("section", { class: "hood-card tv-top" }, h("div", { class: "tv-mons", role: "group", "aria-label": T("달 고르기", "Choose a month") }, ...monBtns), head);
  function drawHead(): void {
    for (const b of monBtns) b.setAttribute("aria-pressed", String(+b.dataset.k! === m));
    const x = d.months[m], y = yearOf(m), pic = by.get(x.pic)!;
    const list = breaks(cal, y, m).filter((b) => b.to >= today);
    head.replaceChildren(
      h("div", { class: "tv-hero" }, tripScene(pic.scene, m), btn("tv-cap", () => openPlace(pic.id), `📍 ${pic.name}`)),
      h("div", { class: "tv-htext" },
        h("p", { class: "tv-kick" }, T(`${y}년 ${m}월 · ${x.s}`, `${mon(m)} ${y} · ${x.s}`)),
        h("h2", {}, x.t), h("p", { class: "tv-desc" }, x.d),
        list.length ? h("ul", { class: "tv-brk" }, ...list.map((b) => h("li", {}, h("b", {}, b.kind === "school" ? T("🎒 방학", "🎒 School holidays") : T(`🗓️ 연휴 ${daysBetween(b.from, b.to) + 1}일`, `🗓️ ${daysBetween(b.from, b.to) + 1}-day weekend`)), ` ${span(b.from, b.to)}`,
          ...b.names.flatMap((s, i) => [i ? " · " : " ", h("small", {}, s)])))) : null,
        x.todo.length ? h("ul", { class: "tv-todo" }, ...x.todo.map((s) => h("li", {}, s))) : null));
  }

  // 2) 이달의 추천
  const picks = h("section", { class: "hood-card" });
  function drawPicks(): void {
    const list = d.picks[m].map((id) => by.get(id)!);
    picks.replaceChildren(h("h2", {}, T(`⭐ ${m}월에 특히 좋은 ${list.length}곳`, `⭐ Top ${list.length} for ${mon(m)}`)),
      h("div", { class: "tv-picks" }, ...list.map((p) => btn("tv-pick", () => openPlace(p.id), art(h, p, m),
        h("span", { class: "tv-ptext" }, h("b", {}, p.name, saved.has(p.id) ? " ❤️" : null), h("span", {}, reason(p, m)), h("small", {}, `${way(p)} · ${nights(p.stay)}`), c ? h("small", {}, weather(c, p, m)) : null)))));
  }

  // 3) 거르기 + 지도 · 목록 · 1년 표
  const chips: { b: HTMLElement; on: () => boolean }[] = [];
  const chip = (label: string, on: () => boolean, flip: () => void) => {
    const b = btn("chip tv-sm", () => { flip(); more = false; drawBody(); }, label);
    chips.push({ b, on });
    return b;
  };
  const stayChip = (n: number, label: string) => chip(label, () => F.stay === n, () => { F.stay = F.stay === n ? -1 : n; });
  const filters = h("div", { class: "tv-filters" },
    h("div", { class: "tv-scroll", role: "group", "aria-label": T("조건", "Filters") },
      chip(T("🚗 비행기 없이", "🚗 No flight"), () => F.ground, () => { F.ground = !F.ground; }),
      stayChip(0, T("당일", "Day trip")), stayChip(1, T("1박", "1 night")), stayChip(2, T("2박 이상", "2+ nights")),
      chip(T("👶 아이와 좋은 곳", "👶 Good with kids"), () => F.kids, () => { F.kids = !F.kids; }),
      chip(T("❤️ 저장한 곳", "❤️ Saved"), () => F.saved, () => { F.saved = !F.saved; })),
    h("div", { class: "tv-scroll", role: "group", "aria-label": T("볼거리", "Themes") }, ...THEME.map(([k, label]) => chip(label, () => F.theme === k, () => { F.theme = F.theme === k ? "" : k; }))));
  const tabs = ([["map", T("🗺️ 지도와 목록", "🗺️ Map and list")], ["year", T("📅 1년 표", "📅 Year at a glance")]] as const).map(([k, label]) => {
    const b = btn("chip", () => { tab = k; drawBody(); }, label);
    b.dataset.tab = k;
    return b;
  });
  const legend = h("p", { class: "tv-legend" }, ...[3, 2, 1, 0].map((s) => mark(h, s)));
  const count = h("p", { class: "tv-count", role: "status" });
  const stage = h("div", { class: "tv-map", "aria-hidden": "true" }), peek = h("div", { class: "tv-peek", "aria-live": "polite" }), list = h("div", { class: "tv-list" });
  const mapBox = h("div", { class: "tv-cols" }, h("div", { class: "tv-mapcol" }, stage, peek), list);
  const yearBox = h("div", { class: "tv-years" });
  const body = h("section", { class: "hood-card tv-body" }, h("div", { class: "tv-two" }, ...tabs), filters, legend, count, mapBox, yearBox);

  function drawBody(): void {
    for (const x of chips) x.b.setAttribute("aria-pressed", String(x.on()));
    for (const b of tabs) b.setAttribute("aria-pressed", String(b.dataset.tab === tab));
    const n = d.places.filter(match).length, all = n === d.places.length;
    count.replaceChildren(all ? T(`전국 ${n}곳의 ${m}월 평가예요.`, `How ${n} places rate in ${mon(m)}.`) : n ? T(`조건에 맞는 ${n}곳만 보여요.`, `Showing the ${n} that match.`) : T("조건에 맞는 곳이 없어요. 조건을 하나 풀어 보세요.", "Nothing matches. Try removing a filter."));
    mapBox.hidden = tab !== "map";
    yearBox.hidden = tab !== "year";
    if (tab === "map") { drawMap(); drawList(); } else drawYear();
  }

  // 지도: 이름표는 바다 위에 두고 선으로 잇는다. 달이 바뀌어도 자리는 그대로라 색만 움직인다
  function drawMap(): void {
    const W = stage.clientWidth;
    if (!W) return;
    const k = W / VW, gx = (x: number) => (x - X0) * k, gy = (y: number) => (y - Y0) * k;
    stage.style.height = `${Math.round(VH * k)}px`;
    stage.dataset.s = String(seasonOf(m));
    const svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", `${X0} ${Y0} ${VW} ${VH}`);
    svg.innerHTML = `<path class="land" d="${COAST}"/><path class="lake" d="${LAKES}"/>`;
    const pins = d.places.map((p) => { const [x, y] = project(p.ll); return { p, x, y }; }), near = 9.5 / k;
    for (let n = 0; n < 30; n++) for (const a of pins) for (const b of pins) {   // 점이 겹치면 살짝 벌린다(통가리로·루아페후, 오클랜드 앞바다)
      const dx = b.x - a.x, dy = b.y - a.y, r = Math.hypot(dx, dy);
      if (a === b || r >= near || !r) continue;
      const f = (near - r) / r / 2.2;
      a.x -= dx * f; a.y -= dy * f; b.x += dx * f; b.y += dy * f;
    }
    const lanes = new Map<string, typeof pins>();
    const tight = W < 300;   // 아주 좁은 화면: 최고인 곳(과 고른 곳)만 이름을 달고 나머지는 점으로
    for (const o of pins) {
      if (tight && score(o.p, m) < 3 && o.p.id !== sel) continue;
      const lane = o.p.island + o.p.lab + (o.p.island === "N" && o.p.lab === "R" && o.y > 130 ? "2" : "");
      lanes.set(lane, [...(lanes.get(lane) ?? []), o]);
    }
    const RANGE: Record<string, [number, number]> = { NL: [2, 246], NR: tight ? [37, 150] : [1, 117], NR2: [186, 290], SL: [273, 520], SR: [308, 520] };
    const labels: HTMLElement[] = [], look = (p: Place) => `r${score(p, m)}${match(p) ? "" : " off"}${p.id === sel ? " on" : ""}`;
    const dot = (o: (typeof pins)[number], line = "") => {
      const g = document.createElementNS(SVG, "g");
      g.setAttribute("class", look(o.p));
      g.innerHTML = `${line}<circle cx="${o.x.toFixed(1)}" cy="${o.y.toFixed(1)}" r="${((score(o.p, m) === 3 ? 4.6 : 3.4) / k).toFixed(1)}"/>`;
      svg.append(g);
    };
    if (tight) for (const o of pins) dot(o);
    for (const [lane, xs] of lanes) {
      const at = (o: { p: Place; y: number }) => (o.p.ly != null ? (-34.2 - o.p.ly) * 40 : o.y);
      xs.sort((a, b) => at(a) - at(b));
      const ys = spread(xs.map(at), 19 / k, ...RANGE[lane]);
      xs.forEach((o, i) => {
        const { p, x, y } = o, R = p.lab === "R", ly = ys[i];
        const rows = [Math.floor((ly - 11) / 10), Math.floor(ly / 10), Math.ceil((ly + 11) / 10)].map((r) => Math.min(WEST.length - 1, Math.max(0, r)));
        const edge = R ? Math.max(x + 9, ...rows.map((r) => EAST[r] + 9)) : Math.min(x - 9, ...rows.map((r) => WEST[r] - 9));
        dot(o, `<path d="M${x.toFixed(1)} ${y.toFixed(1)}L${edge.toFixed(1)} ${ly.toFixed(1)}"/>`);
        const b = h("button", { type: "button", tabindex: "-1", class: `tv-lab ${look(p)}`, "data-id": p.id }, h("i", {}, SYM[score(p, m)]), p.short);
        b.style.top = `${gy(ly)}px`;
        if (R) b.style.left = `${gx(edge)}px`; else b.style.right = `${W - gx(edge)}px`;
        labels.push(b);
      });
    }
    stage.replaceChildren(svg, ...labels);
    for (const b of labels) {   // 글자가 길어 지도 밖으로 나가면 안으로 당긴다
      const over = Math.max(0, 2 - b.offsetLeft, b.offsetLeft + b.offsetWidth + 2 - W);
      if (over) b.style.translate = `${b.offsetLeft < 2 ? over : -over}px 0`;
    }
    drawPeek();
  }
  stage.addEventListener("click", (e) => {   // 손가락으로 대충 눌러도 가장 가까운 이름표나 점을 고른다
    const box = stage.getBoundingClientRect(), k = box.width / VW, px = e.clientX - box.left, py = e.clientY - box.top;
    let best = "", dist = 46;
    const hit = (e.target as HTMLElement).closest<HTMLElement>(".tv-lab");
    for (const p of d.places.filter(match)) {
      const q = stage.querySelector(`.tv-lab[data-id="${p.id}"]`)?.getBoundingClientRect(), [x, y] = project(p.ll);
      const lab = q ? Math.hypot(Math.max(q.left - e.clientX, 0, e.clientX - q.right), Math.max(q.top - e.clientY, 0, e.clientY - q.bottom)) : 1e9;
      const r = Math.min(lab, Math.hypot((x - X0) * k - px, (y - Y0) * k - py));
      if (r < dist) { dist = r; best = p.id; }
    }
    const id = hit?.dataset.id ?? best;
    if (id) { sel = id; drawMap(); }
  });
  function drawPeek(): void {
    const p = by.get(sel) ?? by.get(d.picks[m][0])!, s = score(p, m);
    peek.replaceChildren(art(h, p, m), h("div", {}, h("p", {}, mark(h, s), h("b", {}, p.name)), h("p", { class: "tv-ptxt" }, s === 3 ? reason(p, m) : p.one), h("small", {}, `${way(p)} · ${nights(p.stay)}${s < 3 && p.m.includes("3") ? ` · ${T("제철", "Best")} ${months(p, "3")}` : ""}`)),
      btn("chip tv-sm", () => openPlace(p.id), T("자세히", "Details")));
  }

  function drawList(): void {
    const order = d.picks[m], rank = (p: Place) => { const i = order.indexOf(p.id); return i < 0 ? 9 : i; };
    const rows = d.places.filter(match).sort((a, b) => score(b, m) - score(a, m) || rank(a) - rank(b) || minutes(a) - minutes(b));
    const show = more ? rows : rows.slice(0, 8);
    const out: HTMLElement[] = [];
    show.forEach((p, i) => {
      const s = score(p, m);
      if (!i || score(show[i - 1], m) !== s) out.push(h("h3", {}, mark(h, s), h("small", {}, T(`${rows.filter((q) => score(q, m) === s).length}곳`, `${rows.filter((q) => score(q, m) === s).length} places`))));
      out.push(btn("tv-row", () => openPlace(p.id), h("span", {}, h("b", {}, p.name, saved.has(p.id) ? " ❤️" : null), h("small", {}, s === 3 ? reason(p, m) : p.one)), h("small", { class: "tv-rmeta" }, way(p), h("br"), nights(p.stay))));
    });
    if (rows.length > show.length) out.push(btn("chip tv-more", () => { more = true; drawList(); }, T(`나머지 ${rows.length - show.length}곳 더 보기`, `Show ${rows.length - show.length} more`)));
    list.replaceChildren(...out);
  }

  // 1년 표: 줄 = 곳(북쪽부터), 칸 = 이달부터 12달
  const cols = monBtns.map((b) => +b.dataset.k!);
  function drawYear(): void {
    yearBox.replaceChildren(h("p", { class: "board-note" }, T("한 칸을 누르면 그 달의 설명이 열려요.", "Tap a cell to read about that month.")), ...(["N", "S"] as const).map((isl) => {
      const rows = d.places.filter((p) => p.island === isl && match(p)).sort((a, b) => b.ll[0] - a.ll[0]);
      if (!rows.length) return h("div");
      const tb = h("table", { class: "tv-year" }, h("caption", {}, isl === "N" ? T("북섬", "North Island") : T("남섬", "South Island")),
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, h("span", { class: "sr-only" }, T("여행지", "Place"))), ...cols.map((k) => h("th", { scope: "col", class: k === m ? "on" : "" }, EN ? MON[k - 1] : String(k), EN ? null : h("span", { class: "tv-wol" }, "월"))))),
        h("tbody", {}, ...rows.map((p) => h("tr", { "data-id": p.id }, h("th", { scope: "row" }, btn("tv-yname", () => openPlace(p.id), p.name)),
          ...cols.map((k) => h("td", { "data-k": String(k), class: `r${score(p, k)}${k === m ? " on" : ""}`, title: `${mon(k)} · ${WORD[score(p, k)]}` }, h("span", { "aria-hidden": "true" }, SYM[score(p, k)]), h("span", { class: "sr-only" }, WORD[score(p, k)])))))));
      tb.addEventListener("click", (e) => {
        const td = (e.target as HTMLElement).closest<HTMLElement>("td[data-k]"), tr = td?.closest<HTMLElement>("tr");
        if (td && tr) { setMonth(+td.dataset.k!); openPlace(tr.dataset.id!); }
      });
      return tb;
    }));
  }

  // 4) 날짜에 맞춰 갈 행사
  const fairs = h("section", { class: "hood-card" });
  const fairRow = (e: Fair, withPlace = true) => h("li", {}, h("span", { class: "tv-when" }, span(e.from, e.to)), h("span", {}, link(e.u, e.title), e.tentative ? h("small", { class: "tv-tent" }, T(" 날짜 바뀔 수 있음", " dates may change")) : null,
    withPlace && by.has(e.place) ? h("small", {}, " · ", btn("tv-in", () => openPlace(e.place), by.get(e.place)!.short)) : null));
  function drawFairs(): void {
    const y = yearOf(m), first = `${y}-${String(m).padStart(2, "0")}-01`, last = iso(new Date(Date.UTC(y, m, 0, 12)));
    const live = d.events.filter((e) => e.to >= today), here = live.filter((e) => e.from <= last && e.to >= first), next = live.filter((e) => e.from > last).sort((a, b) => a.from.localeCompare(b.from)).slice(0, 3);
    fairs.hidden = !live.length;
    fairs.replaceChildren(h("h2", {}, T(`🎪 ${m}월에 맞춰 갈 행사·철`, `🎪 Events and seasons in ${mon(m)}`)),
      here.length ? h("ul", { class: "tv-fairs" }, ...here.map((e) => fairRow(e))) : h("p", { class: "muted" }, T("이달에 날짜가 확인된 큰 행사는 없어요.", "No confirmed big events this month.")),
      ...(next.length ? [h("h3", {}, T("그다음", "Coming up")), h("ul", { class: "tv-fairs" }, ...next.map((e) => fairRow(e)))] : []));
  }

  // 5) 한 곳 자세히 (휴대폰은 아래에서 올라오는 창, 뒤로 가기로 닫힘)
  const dlg = h("dialog", { class: "tv-sheet", "aria-labelledby": "tv-st" });
  const url = (id = "") => `#trip-${m}${id ? `-${id}` : ""}`;
  let base: string | null = null;   // 창을 열기 직전의 주소. 여기로 돌아온 것인지, 새 주소로 간 것인지 가린다
  function openPlace(id: string, push = true): void {
    const p = by.get(id);
    if (!p) return;
    open = id;
    drawSheet(p);
    if (dlg.open) { history.replaceState(history.state, "", url(id)); return; }
    dlg.showModal();
    if (push) { base = location.hash; history.pushState({ tv: 1 }, "", url(id)); }
    dlg.querySelector<HTMLElement>(".tv-sbody")!.scrollTop = 0;
  }
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  dlg.addEventListener("close", () => { open = ""; if ((history.state as { tv?: number } | null)?.tv) history.back(); });
  window.addEventListener("popstate", () => {
    if ((history.state as { tv?: number } | null)?.tv) {   // 앞으로 가기로 창에 다시 옴
      const id = HASH.exec(location.hash)?.[2];
      if (!dlg.open && id && root.isConnected) { base ??= url(); openPlace(id, false); }
      return;
    }
    if (dlg.open) dlg.close();
    if (location.hash === base) history.replaceState(null, "", url());   // 창 안에서 달을 바꿨으면 주소도 그 달로
    base = null;
  });
  window.addEventListener("hashchange", () => { if (root.isConnected && !dlg.open) route(); });

  function drawSheet(p: Place): void {
    const s = score(p, m), y = yearOf(m), first = `${y}-${String(m).padStart(2, "0")}-01`;
    const why = p.why.filter((w) => w.m.includes(m)), warn = p.warn.filter((w) => w.m.includes(m)).sort((a, b) => a.m.length - b.m.length);
    const best = p.m.includes("3") ? months(p, "3") : "";
    const say = [T("이달엔 쉬어 가요.", "Not this month."), T("갈 수는 있지만 제철은 아니에요.", "You can go, but it is not the season."), T("가기 좋은 때예요.", "A good time to go."), ""][s];
    const heart = btn("tv-rd", () => {
      saved.has(p.id) ? saved.delete(p.id) : saved.add(p.id);
      try { localStorage.setItem(KEY, JSON.stringify([...saved])); } catch { /* 저장을 막아 둔 기기 */ }
      paint();
      drawPicks();
      drawBody();
    });
    const paint = () => { const on = saved.has(p.id); heart.textContent = on ? "❤️" : "🤍"; heart.setAttribute("aria-pressed", String(on)); heart.setAttribute("aria-label", on ? T("저장 취소", "Remove from saved") : T("이 기기에 저장", "Save on this device")); };
    paint();
    const share = btn("tv-rd", () => void shareLink(T(`${p.name} — ${m}월 여행지`, `${p.name} in ${mon(m)}`), location.href), icon("share"));
    share.setAttribute("aria-label", T("공유", "Share"));
    const shut = btn("tv-rd", () => dlg.close(), icon("close"));
    shut.setAttribute("aria-label", T("닫기", "Close"));
    const fact = (t: string, ...v: (Node | string | null)[]) => h("div", {}, h("dt", {}, t), h("dd", {}, ...v));
    const fairsHere = d.events.filter((e) => e.place === p.id && e.to >= today);
    let moons = p.sky ? newMoons(y, m).filter((n) => plus(n, 4) >= today) : [];
    if (p.sky && !moons.length) moons = m === 12 ? newMoons(y + 1, 1) : newMoons(y, m + 1);   // 이달 그믐이 지났으면 다음 그믐
    const dark = moons.map((n) => span(plus(n, -4), plus(n, 4)));
    const light = Math.round(daylight(p.ll[0], m) * 4) / 4, fc = h("div");
    const keep = dlg.open ? dlg.querySelector(".tv-sbody")?.scrollTop ?? 0 : 0;
    dlg.replaceChildren(h("div", { class: "tv-sbody" },
      h("div", { class: "tv-stools" }, heart, share, shut),
      h("div", { class: "tv-sart" }, tripScene(p.scene, m)),
      h("div", { class: "tv-stext" },
        h("p", { class: "tv-kick" }, `${p.area} · ${p.orig}`),
        h("h2", { id: "tv-st", tabindex: "-1", autofocus: "" }, p.name),
        h("p", { class: "tv-desc" }, p.one),
        h("div", { class: `tv-verdict r${s}` }, h("p", {}, mark(h, s, false), h("b", {}, T(`${m}월은 ${WORD[s]}`, `${mon(m)}: ${WORD[s]}`)), best && s < 3 ? h("small", {}, T(`제철 ${best}`, `Best ${best}`)) : null),
          why.length ? h("ul", {}, ...why.map((w) => h("li", {}, w.t))) : h("p", {}, say)),
        p.notice ? h("div", { class: "tv-notice" }, h("b", {}, T("⚠️ 지금 확인할 것", "⚠️ Check now")), h("p", {}, p.notice.t, " ", link(p.notice.u, T("공지 보기", "See the notice")))) : null,
        warn.length ? h("div", { class: "tv-warn" }, h("b", {}, T("조심할 점", "Good to know")), h("ul", {}, ...warn.map((w) => h("li", {}, w.t)))) : null,
        yearStrip(p),
        h("dl", { class: "tv-facts" },
          fact(T("가는 법", "Getting there"), p.go.t),
          fact(T("며칠", "How long"), p.stay ? T(`${p.stay}박 이상이면 여유 있어요`, `${nights(p.stay)} or more is comfortable`) : T("당일로 다녀올 수 있어요", "Works as a day trip")),
          fact(T("아이와", "With children"), p.kids_t),
          fact(T("알아 두면", "Tip"), p.tip),
          fact(T("낮 길이", "Daylight"), T(`${m}월 중순 약 ${dur(light * 60)}`, `About ${dur(light * 60)} in mid-${mon(m)}`)),
          dark.length ? fact(T("달 없는 밤", "Dark nights"), T(`${dark.join(", ")}쯤이 별 보기 좋아요 (달 주기로 계산한 값)`, `Around ${dark.join(", ")} (calculated from the moon's cycle)`)) : null),
        fairsHere.length ? h("div", {}, h("h3", {}, T("🎪 여기 행사·철", "🎪 Events here")), h("ul", { class: "tv-fairs" }, ...fairsHere.map((e) => fairRow(e, false)))) : null,
        fc,
        h("div", { class: "hood-links" }, ...p.links.map((l) => link(l.u, `🔗 ${l.n}`)), link(`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(p.maps)}`, T("📍 구글 지도", "📍 Google Maps"))),
        h("p", { class: "board-note" }, T("근거: ", "Sources: "), ...p.src.flatMap((x, i) => [i ? " · " : "", link(x.u, x.n)]), T(` · 확인 ${p.checked}`, ` · checked ${p.checked}`)))));
    dlg.querySelector(".tv-sbody")!.scrollTop = keep;
    if (daysBetween(today, first) <= 7 && first.slice(0, 7) >= today.slice(0, 7)) void week(p).then((el) => { if (el && open === p.id) fc.replaceChildren(el); });
  }

  /** 12달 줄: 누르면 그 달로. 평균 날씨가 있으면 기온 막대와 비 온 날을 아래에 붙인다 */
  function yearStrip(p: Place): HTMLElement {
    const w = c?.places[p.id];
    const lo = w ? Math.min(...w.lo) : 0, hi = w ? Math.max(...w.hi) : 1, wet = Math.max(...(w?.wet ?? [1])), pct = (v: number) => ((v - lo) / (hi - lo)) * 100;
    const strip = h("div", { class: "tv-strip" }, ...cols.map((k) => {
      const s = score(p, k), i = k - 1;
      const b = btn(`tv-cell r${s}`, () => setMonth(k), h("b", {}, EN ? MON[i] : String(k)), h("i", { "aria-hidden": "true" }, SYM[s]));
      b.setAttribute("aria-pressed", String(k === m));
      b.setAttribute("aria-label", `${mon(k)} ${WORD[s]}${w ? `, ${weather(c, p, k)}` : ""}`);
      if (w) {
        const bar = h("span", { class: "tv-temp" }, h("em", {}, `${Math.round(w.hi[i])}`), h("s"), h("em", {}, `${Math.round(w.lo[i])}`));
        bar.style.setProperty("--a", `${100 - pct(w.hi[i])}%`);
        bar.style.setProperty("--b", `${pct(w.lo[i])}%`);
        b.append(bar);
        if (w.wet) {
          const rain = h("span", { class: "tv-rain" }, h("s"), h("em", {}, `${w.wet[i]}`));
          rain.style.setProperty("--w", `${Math.round((w.wet[i] / wet) * 22)}px`);
          b.append(rain);
        }
      }
      return b;
    }));
    return h("div", { class: "tv-stripbox" }, h("h3", {}, T("1년 흐름", "Through the year")), strip,
      h("p", { class: "board-note" }, w && c ? basis(c, p, w) : T("달을 누르면 그 달의 설명으로 바뀌어요.", "Tap a month to see how it compares.")));
  }

  // 앞으로 7일 예보 (이번 달을 볼 때만)
  const SKY: [number, string, string][] = [[0, "☀️", T("맑음", "Clear")], [2, "🌤️", T("구름 조금", "Partly cloudy")], [3, "☁️", T("흐림", "Cloudy")], [48, "🌫️", T("안개", "Fog")], [57, "🌦️", T("이슬비", "Drizzle")], [67, "🌧️", T("비", "Rain")], [77, "🌨️", T("눈", "Snow")], [82, "🌦️", T("소나기", "Showers")], [86, "🌨️", T("눈 소나기", "Snow showers")], [99, "⛈️", T("뇌우", "Thunderstorm")]];
  const seen = new Map<string, HTMLElement>();
  async function week(p: Place): Promise<HTMLElement | null> {
    if (seen.has(p.id)) return seen.get(p.id)!;
    type Daily = { time: string[]; weather_code: number[]; temperature_2m_max: number[]; temperature_2m_min: number[]; precipitation_probability_max: (number | null)[] };
    const r = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${p.ll[0]}&longitude=${p.ll[1]}&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone=Pacific%2FAuckland&forecast_days=7`)
      .then((x) => (x.ok ? (x.json() as Promise<{ daily: Daily }>) : null)).catch(() => null);
    const q = r?.daily;
    if (!q?.time?.length) return null;
    const el = h("div", {}, h("h3", {}, T("🌤️ 앞으로 7일", "🌤️ Next 7 days")), h("ul", { class: "tv-week" }, ...q.time.map((t, i) => {
      const w = SKY.find(([code]) => q.weather_code[i] <= code) ?? SKY[2];
      return h("li", {}, h("small", {}, i ? (EN ? fmtDay(t).split(" ")[0] : `${+t.slice(8)}(${"일월화수목금토"[day(t).getUTCDay()]})`) : T("오늘", "Today")), h("span", { role: "img", "aria-label": w[2], title: w[2] }, w[1]), h("b", {}, `${Math.round(q.temperature_2m_max[i])}°`), h("small", {}, `${Math.round(q.temperature_2m_min[i])}°`), h("small", { class: "tv-pp" }, `${Math.round(q.precipitation_probability_max[i] ?? 0)}%`));
    })), h("p", { class: "board-note" }, T("파란 숫자는 비 올 확률이에요. Open-Meteo 예보.", "Blue numbers are the chance of rain. Forecast by Open-Meteo.")));
    seen.set(p.id, el);
    return el;
  }

  const note = h("section", { class: "hood-card tv-note" }, h("h2", {}, T("이 화면의 근거", "About this page")), h("p", {}, d.note),
    h("p", {}, T(`글과 별점을 마지막으로 확인한 날: ${d.updated}. 지도 모양은 Natural Earth, 그림은 직접 그린 것이에요.`, `Texts and ratings last checked: ${d.updated}. Map outline: Natural Earth. All illustrations are original.`)));
  const root = h("div", { class: "tv" }, top, picks, body, fairs, note, dlg);

  function setMonth(k: number, write = true): void {
    if (k !== m) { m = k; more = false; sel = ""; }
    drawHead();
    drawPicks();
    drawBody();
    drawFairs();
    if (dlg.open && by.has(open)) drawSheet(by.get(open)!);
    if (write) history.replaceState(history.state, "", url(open));
  }
  /** 주소(#trip-7-milford)를 읽어 그 달·그 곳을 연다 */
  function route(): void {
    const x = HASH.exec(location.hash);
    if (!x) return;
    const k = +(x[1] ?? 0);
    setMonth(k >= 1 && k <= 12 ? k : m, false);
    if (x[2] && by.has(x[2])) { history.replaceState(null, "", url()); openPlace(x[2]); }
  }
  setMonth(m, false);
  let last = 0;
  new ResizeObserver(() => { if (stage.clientWidth && stage.clientWidth !== last) { last = stage.clientWidth; drawMap(); } }).observe(stage);
  const start = () => (root.isConnected ? route() : void requestAnimationFrame(start));
  start();
  return root;
}
