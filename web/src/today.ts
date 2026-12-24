// 홈 첫 화면 부품: 오늘 핵심 3(이민 알림 포함) · 오늘 기사 한눈에(한 칸 = 기사 1건) · 접힌 카드 한 줄(값·추이) · 챙길 일 · 지난 방문 이후.
// 이미 만들어진 브리핑·데이터 파일만 읽는다 (AI 요청 없음). 방문 날짜·끝낸 일·펼친 카드는 이 기기에만 저장한다.
import { articleDetails, impactBadge, sourceRow, toolRow, type Region } from "./card";
import type { Row } from "./home-extra";
import { buildSeen, isOld, titleKeys } from "./news-tools";
import type { Alert, Brief, Item, SectionKey } from "./types";
import { EN, daysBetween, icon, md, nzToday, safeUrl, setRead, sourceName, type H } from "./ui";

const ext = { target: "_blank", rel: "noopener noreferrer" };
const regionOf = (key: SectionKey): Region => (key.startsWith("kr_") ? "kr" : "nz");
const levelOf = (it: Item): "high" | "medium" | "low" | "none" => (it.impact && it.impact.level !== "none" ? it.impact.level : "none");
const load = <T>(key: string, empty: T): T => { try { return (JSON.parse(localStorage.getItem(key) || "null") as T) ?? empty; } catch { return empty; } };
const save = (key: string, v: unknown): void => { try { localStorage.setItem(key, JSON.stringify(v)); } catch { /* 무시 */ } };
const linkOr = (h: H, url: string | undefined, text: string, onOpen?: () => void): HTMLElement => {
  if (!url || !/^https?:\/\//i.test(url)) return h("span", {}, text);
  const a = h("a", { href: safeUrl(url), ...ext }, text);
  if (onOpen) a.addEventListener("click", onOpen);
  return a;
};

// ── 오늘 핵심 3 ──
export interface Top { row: Row | null; alert: Alert | null }
const score = (it: Item): number => it.importance * 10 + ({ high: 18, medium: 6, low: 0, none: 0 } as const)[levelOf(it)];
/** 이민 알림(최대 2건)이 먼저, 나머지는 점수 순. 알림과 같은 기사는 한 번만 나온다. 남은 알림은 rest */
export function pickTop(all: Row[], alerts: Alert[], fresh: (it: Item) => boolean): { top: Top[]; rest: Alert[] } {
  const byUrl = new Map<string, Row>();
  for (const x of all) for (const s of x.it.sources) if (s.url && !byUrl.has(s.url)) byUrl.set(s.url, x);
  const top: Top[] = [], rest: Alert[] = [], used = new Set<string>();
  for (const a of alerts) {
    const row = byUrl.get(a.url) ?? null;
    if (row && used.has(row.it.id)) continue;
    if (top.length >= 2) { rest.push(a); continue; }
    if (row) used.add(row.it.id);
    top.push({ row, alert: a });
  }
  const pt = (x: Row) => score(x.it) + (fresh(x.it) ? 4 : 0);
  for (const x of all.filter((r) => !r.it.carried_from && !used.has(r.it.id)).sort((p, q) => pt(q) - pt(p))) {
    if (top.length >= 3) break;
    top.push({ row: x, alert: null });
  }
  return { top, rest };
}

const ALERT_KIND = { processing: "처리 기간", smc: "SMC 규정", inz: "INZ 규정", radar: "이민 소식" } as const;
/** 규정 변경 알림의 핵심 2~3개 (유리·불리 표시) */
export function alertPoints(h: H, a: Alert): HTMLElement | null {
  if (!a.points?.length) return null;
  return h("ul", { class: "alert-points" }, ...a.points.map((p) => {
    const m = p.match(/^(유리|불리|영향): (.*)$/);
    return m ? h("li", {}, h("span", { class: `alert-tag ${m[1] === "유리" ? "gain" : m[1] === "불리" ? "loss" : ""}` }, m[1]), " ", m[2]) : h("li", {}, p);
  }));
}

export function coreCard(h: H, o: { date: string; top: Top[]; rest: Alert[]; label: (key: SectionKey) => string; goTab: (id: string) => void }): HTMLElement {
  const item = ({ row, alert }: Top, i: number): HTMLElement => {
    const meta = h("div", { class: "nc-mt" });
    if (alert) meta.append(h("span", { class: "impact-badge high" }, "🚨 이민 알림"));
    const body = h("div", { class: "tp-b" }, meta);
    const li = h("li", { class: "tp" }, h("span", { class: "hm-rank", "aria-hidden": "true" }, String(i + 1)), body);
    const chev = h("span", { class: "nc-chev", "aria-hidden": "true" }, icon("down"));
    const btn = h("button", { type: "button", class: "nc-tb", "aria-expanded": "false" }, row ? row.it.title_ko : alert!.text);
    let list: HTMLElement | null = null;
    if (row) {
      const seen = () => setRead(row.it.id, true);
      const badge = alert ? null : impactBadge(h, row.it);
      if (badge) meta.append(badge);
      if (!alert) meta.append(h("span", { class: "sec-label" }, o.label(row.key)));
      const s = sourceRow(h, row.it, seen);
      meta.append(s.row);
      list = s.list;
    } else {
      meta.append(h("span", { class: "sec-label" }, ALERT_KIND[alert!.kind]));
      if (alert!.ai) meta.append(h("span", {}, "AI 요약"));
      if (/^https?:/.test(alert!.url)) meta.append(h("div", { class: "nc-srcs" }, h("a", { class: "nc-src", href: safeUrl(alert!.url), ...ext }, h("span", {}, "공식 페이지"), h("i", { "aria-hidden": "true" }, "›"))));
    }
    meta.append(chev);
    body.append(h("h3", { class: "nc-t" }, btn), ...(list ? [list] : []));
    let more: HTMLElement | null = null;
    btn.addEventListener("click", () => {
      const on = !li.classList.contains("open");
      if (on && !more) {
        const go = h("button", { type: "button", class: "link-btn" }, alert && !row ? "이민 탭에서 보기 ›" : "탭에서 보기 ›");
        go.addEventListener("click", () => o.goTab(row ? row.tab : "imm"));
        if (row) {
          const region = regionOf(row.key);
          const t = toolRow(h, row.it, { region, date: o.date, label: o.label(row.key), onOpen: () => setRead(row.it.id, true) });
          more = h("div", { class: "tp-more" }, articleDetails(h, row.it, region), t.row, t.after, go);
          setRead(row.it.id, true);
        } else more = h("div", { class: "tp-more" }, alertPoints(h, alert!), alert!.kind === "inz" ? h("a", { class: "alert-hist", href: "#inz-history" }, "누적 변경 이력 보기") : null, go);
        body.append(more);
      }
      if (more) more.hidden = !on;
      li.classList.toggle("open", on);
      btn.setAttribute("aria-expanded", String(on));
    });
    return li;
  };
  const card = h("section", { class: "home-card hm-primary", "aria-labelledby": "hm-top" }, h("h2", { id: "hm-top" }, "⭐ 오늘 핵심 3"), h("ol", { class: "hm-top" }, ...o.top.map(item)));
  if (o.rest.length) {
    const b = h("button", { type: "button", class: "tp-rest" }, h("span", {}, `🚨 이민 알림 ${o.rest.length}건 더`), " ›");
    b.addEventListener("click", () => o.goTab("imm"));
    card.append(b);
  }
  return card;
}

// ── 오늘 기사 한눈에: 한 칸 = 기사 1건, 색 = 내게 미치는 영향. 줄을 누르면 그 탭으로 ──
const LEVELS = ([["high", "영향 높음", "High impact"], ["medium", "보통", "Medium"], ["low", "낮음", "Low"], ["none", "없음·미분석", "None or not rated"]] as const).map(([k, ko, en]) => [k, EN ? en : ko] as const);
const MAP_ORDER = ["imm", "akl", "nz", "world", "kr"];
export function todayMap(h: H, all: Row[], tabs: { id: string; label: string; en?: string }[], goTab: (id: string) => void): HTMLElement | null {
  if (!all.length) return null;
  const name = (t: { label: string; en?: string }) => (EN && t.en) || t.label;
  const n = (rows: Row[], k: string) => rows.filter((x) => levelOf(x.it) === k).length;
  const rows = MAP_ORDER.map((id) => ({ t: tabs.find((x) => x.id === id), rows: all.filter((x) => x.tab === id) })).filter((x) => x.t && x.rows.length).map(({ t, rows: list }) => {
    const b = h("button", { type: "button", class: "wr", "aria-label": EN ? `Open ${name(t!)}: ${list.length} stories` : `${t!.label} ${list.length}건 보기` },
      h("b", {}, name(t!)), h("span", { class: "sq", "aria-hidden": "true" }, ...LEVELS.flatMap(([k]) => Array.from({ length: n(list, k) }, () => h("i", { class: k })))), h("small", {}, `${list.length}건`));
    b.addEventListener("click", () => goTab(t!.id));
    return b;
  });
  return h("section", { class: "home-card tm", "aria-labelledby": "hm-map" },
    h("h2", { id: "hm-map" }, h("span", {}, `오늘 ${all.length}건 한눈에`), " ", h("small", {}, "한 칸 = 기사 1건 · 누르면 그 탭으로")), ...rows,
    h("div", { class: "lg" }, ...LEVELS.map(([k, label]) => h("span", {}, h("i", { class: k, "aria-hidden": "true" }), h("span", {}, label), ` ${n(all, k)}`))));
}

// ── 접힌 카드 한 줄: 이름 | 값 | 변화 | 작은 추이. 누르면 그 자리에서 펼치고, 펼친 상태는 기억한다 ──
export interface Pv { v?: string; d?: string; g?: Node | null }
export interface FoldRow { el: HTMLElement; set: (p: Pv) => void; drop: () => void }
const FOLD_KEY = "daily-brief:open-cards";
export function foldRow(h: H, key: string, label: string, body: () => HTMLElement | null | Promise<HTMLElement | null>): FoldRow {
  const v = h("b", { class: "pv-v" }), d = h("small", { class: "pv-d" }), g = h("span", { class: "pv-g" });
  const btn = h("button", { type: "button", class: "pv", "aria-expanded": "false" }, h("span", { class: "pv-l" }, label), v, d, g, h("span", { class: "pv-x", "aria-hidden": "true" }, icon("down")));
  const box = h("div", { class: "pv-body" });
  box.hidden = true;
  const el = h("section", { class: "pv-row" }, h("h2", {}, btn), box);
  let drawn = false;
  const setOpen = async (on: boolean): Promise<void> => {
    el.classList.toggle("open", on);
    btn.setAttribute("aria-expanded", String(on));
    box.hidden = !on;
    if (!on || drawn) return;
    drawn = true;
    box.append(h("p", { class: "muted" }, "불러오는 중…"));
    const c = await Promise.resolve(body()).catch(() => null);
    if (!c) { box.replaceChildren(h("p", { class: "muted" }, "아직 보여 줄 내용이 없어요.")); return; }
    c.querySelector(":scope > h2")?.remove();   // 제목은 줄 이름이 대신한다
    box.replaceChildren(...(c.matches("section.home-card") ? [...c.childNodes] : [c]));
  };
  btn.addEventListener("click", () => {
    const on = !el.classList.contains("open"), keys = load<string[]>(FOLD_KEY, []).filter((x) => x !== key);
    save(FOLD_KEY, on ? [...keys, key] : keys);
    void setOpen(on);
  });
  if (load<string[]>(FOLD_KEY, []).includes(key)) void setOpen(true);
  return {
    el,
    set: (p) => { v.textContent = p.v ?? ""; d.textContent = p.d ?? ""; g.replaceChildren(...(p.g ? [p.g] : [])); },
    drop: () => el.remove(),
  };
}
/** 좋아짐·나빠짐 개수 막대 */
export const goodBad = (h: H, good: number, bad: number): HTMLElement | null => (good + bad ? h("span", { class: "gb" },
  good ? h("i", { style: `flex:${good}` }, h("span", {}, "좋아짐 "), String(good)) : null, bad ? h("i", { class: "bad", style: `flex:${bad}` }, h("span", {}, "나빠짐 "), String(bad)) : null) : null);
/** 한 달 추이의 처음과 끝 차이: "▼13.9 · 31일" */
export const seriesDelta = (s: [string, number][], digits: number, mul = 1, unit = ""): string => {
  const d = (s[s.length - 1][1] - s[0][1]) * mul, days = daysBetween(s[0][0], s[s.length - 1][0]) + 1, a = Math.abs(d).toFixed(digits);
  return `${+a === 0 ? "변동 없음" : `${d > 0 ? "▲" : "▼"}${a}${unit}`} · ${days}일`;
};

// ── ✅ 챙길 일: 최근 2주 기사의 할 일 가운데 날짜나 신청이 걸린 것만 (todos.json) ──
interface Todo { id: string; text: string; due?: string; topic: "visa" | "home" | "health" | "money" | "life"; level: string; seen: string; title: string; url: string; source: string }
const TOPIC = { visa: "🛂 비자", home: "🏠 집·동네", health: "🏥 건강", money: "💰 돈", life: "🧺 생활" } as const;
const DONE_KEY = "daily-brief:todo-done";
function dueLabel(due: string, today: string): { text: string; soon: boolean } {
  if (due.length === 7) return due === today.slice(0, 7) ? { text: "이번 달", soon: true } : { text: `${+due.slice(5, 7)}월`, soon: false };
  const n = daysBetween(today, due);
  return { text: n > 0 ? `D-${n}` : "오늘", soon: n <= 14 };
}
export async function todoCard(h: H): Promise<HTMLElement | null> {
  const r = await fetch("./data/todos.json", { cache: "no-cache" }).catch(() => null);
  if (!r?.ok) return null;
  const today = nzToday();
  const items = (((await r.json()) as { items?: Todo[] }).items ?? []).filter((t) => !t.due || t.due >= today.slice(0, t.due.length));
  if (!items.length) return null;
  const done = new Set(load<string[]>(DONE_KEY, []));
  const card = h("section", { class: "home-card td", "aria-labelledby": "hm-todo" });
  let all = false;
  const draw = (): void => {
    const open = items.filter((t) => !done.has(t.id)), fin = items.filter((t) => done.has(t.id));
    const row = (t: Todo): HTMLElement => {
      const box = h("input", { type: "checkbox", id: `td-${t.id}` });
      box.checked = done.has(t.id);
      box.addEventListener("change", () => {
        if (box.checked) done.add(t.id); else done.delete(t.id);
        save(DONE_KEY, [...done].slice(-200));
        draw();
      });
      const due = t.due ? dueLabel(t.due, today) : null;
      return h("li", {}, box, h("label", { for: `td-${t.id}` }, t.text), due ? h("span", { class: `td-due${due.soon ? " soon" : ""}` }, due.text) : null,
        h("small", {}, h("span", {}, TOPIC[t.topic] ?? TOPIC.life), " · ", linkOr(h, t.url, t.title), " ", h("span", {}, md(t.seen))));
    };
    const show = all ? open : open.slice(0, 4);
    const more = h("button", { type: "button", class: "link-btn" }, `${open.length - show.length}개 더 보기`);
    more.addEventListener("click", () => { all = true; draw(); });
    card.replaceChildren(h("h2", { id: "hm-todo" }, h("span", {}, `✅ 챙길 일 ${open.length}`), " ", h("small", {}, "최근 2주 기사에서 날짜·신청이 걸린 것만")),
      show.length ? h("ul", { class: "td-l" }, ...show.map(row)) : h("p", { class: "muted" }, "남은 일이 없어요."),
      ...(open.length > show.length ? [more] : []),
      ...(fin.length ? [h("details", { class: "td-fin" }, h("summary", {}, `끝낸 일 ${fin.length}`), h("ul", { class: "td-l" }, ...fin.map(row)))] : []));
  };
  draw();
  return card;
}

// ── 🆕 지난 방문 이후 ──
const VISIT_KEY = "daily-brief:visits";
/** 지난번에 본 브리핑 날짜. 새 브리핑을 처음 열 때 한 번 밀어 두고, 같은 날 다시 열면 그대로 둔다. 처음 쓰는 기기면 null */
export function noteVisit(date: string): string | null {
  let v = load<{ last?: string; prev?: string }>(VISIT_KEY, {});
  if (!v.last || v.last < date) {
    v = { last: date, prev: v.last };
    save(VISIT_KEY, v);
  }
  return v.prev && v.prev < date ? v.prev : null;
}
/** 지난번에 본 뒤 나온 기사(이미 본 기사·반복 보도·이어 온 기사 제외)를 중요한 순으로. skip 은 화면 위쪽에 이미 나온 기사 */
export function sinceItems(brief: Brief, recent: Brief[], since: string, all: Row[], visible: (key: SectionKey, it: Item) => boolean): { row: { it: Item; key: SectionKey; date: string }; b: Brief }[] {
  const missed = recent.filter((b) => b.date > since && b.date < brief.date).sort((x, y) => x.date.localeCompare(y.date));
  const seen = buildSeen({ date: missed[0]?.date ?? brief.date } as Brief, recent, 3);
  const out: { row: { it: Item; key: SectionKey; date: string }; b: Brief }[] = [];
  const add = (b: Brief, key: SectionKey, it: Item): void => {
    if (!isOld(it, seen)) out.push({ row: { it, key, date: b.date }, b });
    seen.ids.add(it.id);
    seen.keys.push(titleKeys(it.title_ko, it.original_title));
  };
  for (const b of missed) for (const [key, sec] of Object.entries(b.sections) as [SectionKey, Brief["sections"][SectionKey]][]) for (const it of sec.items) if (visible(key, it)) add(b, key, it);
  // 오늘 기사끼리는 서로 비교하지 않는다(같은 날 기사는 모두 새 소식) — 지난 날들과만 비교
  for (const x of all) if (!isOld(x.it, seen)) out.push({ row: { it: x.it, key: x.key, date: brief.date }, b: brief });
  return out.sort((x, y) => score(y.row.it) - score(x.row.it));
}
export function sinceCard(h: H, o: { brief: Brief; recent: Brief[]; since: string; all: Row[]; skip: Set<string>; visible: (key: SectionKey, it: Item) => boolean; label: (b: Brief, key: SectionKey) => string }): HTMLElement | null {
  const items = sinceItems(o.brief, o.recent, o.since, o.all, o.visible);
  const rest = items.filter((x) => !o.skip.has(x.row.it.id));
  if (!rest.length) return null;
  const days = o.recent.filter((b) => b.date > o.since && b.date < o.brief.date).length + 1;
  const li = ({ row: { it, key, date }, b }: (typeof items)[number]) => h("li", {},
    h("div", { class: "nc-mt" }, h("span", {}, date === o.brief.date ? "오늘" : md(date)), h("span", { class: "sec-label" }, o.label(b, key)), it.impact?.level === "high" ? impactBadge(h, it) : null,
      it.sources[0]?.name ? h("span", { class: "nc-place", "data-noi18n": "" }, sourceName(it.sources[0].name)) : null),
    linkOr(h, it.sources[0]?.url, it.title_ko, () => setRead(it.id, true)));
  const ul = h("ul", { class: "sn-l" }, ...rest.slice(0, 5).map(li));
  const max = Math.min(rest.length, 15);
  const more = h("button", { type: "button", class: "link-btn" }, `${max - 5}건 더 보기`);
  more.addEventListener("click", () => { ul.append(...rest.slice(5, max).map(li)); more.remove(); });
  return h("section", { class: "home-card sn", "aria-labelledby": "hm-since" },
    h("h2", { id: "hm-since" }, h("span", {}, `🆕 지난 방문 이후 새 소식 ${items.length}건`), " ", h("small", {}, h("span", {}, `${md(o.since)} 이후 ${days}일치`), " · ", h("span", {}, "중요한 순"))),
    ul, ...(max > 5 ? [more] : []));
}
