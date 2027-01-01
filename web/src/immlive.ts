// 이민 속보: data/imm-live.json (낮 시간 30분마다 도는 scripts/imm_live.py 가 새 글이 있을 때만 고침)을 이민 탭 맨 위에 보여 준다.
// 확정(정부) · 예고 · 전문가 해석 · 소문(미확인)을 늘 글자로 구분하고, 같은 변경을 다룬 글은 윗글 아래에 묶는다.
// 화면 문구는 t(한국어, 영어)로 함께 적는다 (숫자가 든 문장이 많아 사전 대신).
// '마지막 확인' 시각은 저장하지 않고 GitHub 의 마지막 성공 실행 시각을 읽는다(새 글이 없으면 파일이 바뀌지 않기 때문).
import { EN, relTime, safeUrl, type H } from "./ui";

type Kind = "official" | "plan" | "expert" | "rumour";
export interface LiveItem {
  id: string; kind: Kind; src: string; name: string; title_ko?: string; title_en?: string; line_ko?: string; line_en?: string; url: string; date?: string | null;
  seen: string; when: string; tm: boolean; base?: boolean; no?: string; more?: number; from?: string; dates?: string[]; of?: string; hide?: boolean; n?: number; refs?: { url: string; site: string }[];
}
export interface LiveSource { key: string; kind: Kind; name: string; url: string; ok: boolean; since: string }
/** 지우지 않는 모음 한 줄 (imm-archive-해.json). k 는 종류 + 아침 브리핑에 실린 뉴스 */
interface Kept { id: string; k: Kind | "news"; n: string; ne: string; t: string; te?: string; o?: string; l?: string; le?: string; u: string; d: string; s: string; no?: string; from?: string }
export interface ImmLive { archive?: { total: number; since: string; years: Record<string, number> }; started: string; checked: string; changed: string; every_min: number; sources: LiveSource[]; items: LiveItem[] }

const LABEL: Record<Kind, string> = EN ? { official: "Confirmed", plan: "Planned", expert: "Expert view", rumour: "Rumour · unconfirmed" }
  : { official: "확정", plan: "예고", expert: "전문가 해석", rumour: "소문 · 미확인" };
const CHIPS: [string, string][] = EN ? [["all", "All"], ["official", "Govt"], ["plan", "Planned"], ["expert", "Experts"], ["rumour", "Rumours"]]
  : [["all", "전체"], ["official", "정부"], ["plan", "예고"], ["expert", "전문가"], ["rumour", "소문"]];
const t = (ko: string, en: string): string => (EN ? en : ko);
const RUNS = "https://api.github.com/repos/dkwo284-max/News_Summary/actions/workflows/imm-live.yml/runs?status=success&per_page=1";
const FIRST = 4;
const link = (url: string, text: string): HTMLAnchorElement => {
  const a = document.createElement("a");
  a.href = safeUrl(url); a.target = "_blank"; a.rel = "noopener noreferrer"; a.textContent = `${text}\u00a0↗`;
  return a;
};
const ymd = (s: string): string => EN ? new Date(s + "T12:00:00Z").toLocaleDateString("en-NZ", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : s.split("-").map(Number).join(".");
const md = (s: string): string => EN ? new Date(s + "T12:00:00Z").toLocaleDateString("en-NZ", { day: "numeric", month: "short", timeZone: "UTC" }) : `${+s.slice(5, 7)}.${+s.slice(8, 10)}`;
const nzDay = (iso: string): string => new Date(iso).toLocaleDateString("sv-SE", { timeZone: "Pacific/Auckland" });
/** '12.15 오후 3:23' (오클랜드 시각). 시각을 모르는 글은 날짜만 */
function when(it: LiveItem): string {
  if (!it.tm) return md(it.date || it.when.slice(0, 10));
  return `${md(nzDay(it.when))} ${new Date(it.when).toLocaleTimeString(EN ? "en-NZ" : "ko-KR", { timeZone: "Pacific/Auckland", hour: "numeric", minute: "2-digit" })}`;
}
const title = (it: LiveItem): string => (EN ? it.title_en || it.title_ko : it.title_ko || it.title_en) || "";
const line = (it: LiveItem): string => (EN ? it.line_en : it.line_ko) || "";
const who = (it: LiveItem): string => (it.no ? `${it.name} ${it.no}` : it.name);

/** 이 작업이 마지막으로 잘 끝난 시각. 못 읽으면 null (5분 동안은 다시 묻지 않음) */
async function lastCheck(): Promise<string | null> {
  const K = "daily-brief:immlive-check";
  try {
    const [t, v] = JSON.parse(sessionStorage.getItem(K) || "[0,null]") as [number, string | null];
    if (Date.now() - t < 3e5 && v) return v;
  } catch { /* 저장소를 못 쓰는 환경 */ }
  try {
    const r = await fetch(RUNS, { headers: { Accept: "application/vnd.github+json" } });
    const v = r.ok ? ((await r.json()) as { workflow_runs?: { updated_at?: string }[] }).workflow_runs?.[0]?.updated_at ?? null : null;
    if (v) try { sessionStorage.setItem(K, JSON.stringify([Date.now(), v])); } catch { /* 무시 */ }
    return v;
  } catch { return null; }
}

/** 쌓인 소식: 누를 때 받아서 달마다 나눠 보여 준다. 종류·낱말로 거를 수 있다 */
function keptPanel(h: H, years: string[]): HTMLElement {
  const KINDS: ["all" | Kept["k"], string][] = [["all", t("전체", "All")], ["official", t("정부", "Govt")], ["plan", t("예고", "Planned")], ["expert", t("전문가", "Experts")], ["news", t("뉴스", "News")]];
  const TAG: Record<Kept["k"], string> = { ...LABEL, news: t("뉴스", "News") }, STEP = 20;
  const body = h("div", { class: "ik-body" }, h("p", { class: "iv-empty" }, t("불러오는 중…", "Loading…"))), box = h("div", { class: "ik", id: "ik-panel" }, body);
  const head = (x: Kept): string => (EN ? x.te || x.o || x.t : x.t), say = (x: Kept): string => (EN ? x.le : x.l) || "";
  void Promise.all(years.map(async (y) => { const r = await fetch(`./data/imm-archive-${y}.json`, { cache: "no-cache" }); if (!r.ok) throw new Error(String(r.status)); return ((await r.json()) as { items: Kept[] }).items; })).then((parts) => {
    const all = parts.flat().sort((a, b) => b.d.localeCompare(a.d) || b.s.localeCompare(a.s)), yesterday = nzDay(new Date(Date.now() - 864e5).toISOString()), first = all.reduce((m, x) => (x.s < m ? x.s : m), "9");
    let kind: string = "all", n = STEP;
    const q = h("input", { type: "search", id: "ik-q", placeholder: t("낱말로 찾기 (예: 그린리스트)", "Search (e.g. Green List)"), "aria-label": t("쌓인 소식에서 찾기", "Search saved posts"), autocomplete: "off" }) as HTMLInputElement;
    const list = h("div", { class: "ik-list" }), more = h("button", { type: "button", class: "iv-more" }), count = h("p", { class: "ik-n", role: "status" });
    const chips = h("div", { class: "iv-chips", role: "group", "aria-label": t("종류", "Type") }, ...KINDS.map(([k, l]) => {
      const c = k === "all" ? all.length : all.filter((x) => x.k === k).length, b = h("button", { type: "button", "aria-pressed": String(k === kind) }, l, h("small", {}, ` ${c}`)) as HTMLButtonElement;
      b.dataset.k = k; b.disabled = !c;
      b.addEventListener("click", () => { kind = k; n = STEP; draw(); });
      return b;
    }));
    const draw = (): void => {
      chips.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.k === kind)));
      const w = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      const hit = all.filter((x) => (kind === "all" || x.k === kind) && w.every((v) => `${x.t} ${x.te ?? ""} ${x.o ?? ""} ${x.l ?? ""} ${x.le ?? ""} ${x.n} ${x.no ?? ""}`.toLowerCase().includes(v)));
      const byMonth = new Map<string, number>();
      hit.forEach((x) => byMonth.set(x.d.slice(0, 7), (byMonth.get(x.d.slice(0, 7)) ?? 0) + 1));
      const out: Node[] = [];
      let ul: HTMLElement | null = null, cur = "";
      for (const x of hit.slice(0, n)) {
        const m = x.d.slice(0, 7);
        if (m !== cur) {
          cur = m;
          out.push(h("h3", { class: "ik-m" }, EN ? new Date(m + "-15T12:00:00Z").toLocaleDateString("en-NZ", { month: "long", year: "numeric", timeZone: "UTC" }) : `${+m.slice(0, 4)}년 ${+m.slice(5)}월`, h("small", {}, t(` ${byMonth.get(m)}건`, ` ${byMonth.get(m)}`))), (ul = h("ul", { class: "ik-ul" })));
        }
        ul!.append(h("li", {}, h("p", { class: "iv-meta" }, h("span", { class: `iv-k ${x.k}` }, TAG[x.k]), h("span", {}, `${md(x.d)} · ${EN ? x.ne : x.n}${x.no ? ` ${x.no}` : ""}`), x.s >= yesterday && x.s > first ? h("b", { class: "iv-new" }, t("새 글", "New")) : null),
          link(x.u, head(x)), say(x) ? h("p", { class: "ik-l" }, say(x)) : null));
      }
      list.replaceChildren(...(out.length ? out : [h("p", { class: "iv-empty" }, t("맞는 소식이 없어요.", "Nothing matches."))]));
      count.textContent = w.length ? t(`${hit.length}건 찾음`, `${hit.length} found`) : "";
      more.hidden = hit.length <= n;
      more.textContent = t(`${Math.min(STEP, hit.length - n)}건 더 보기 (남은 ${hit.length - n}건)`, `Show ${Math.min(STEP, hit.length - n)} more (${hit.length - n} left)`);
    };
    more.addEventListener("click", () => { n += STEP; draw(); });
    q.addEventListener("input", () => { n = STEP; draw(); });
    draw();
    box.replaceChildren(chips, q, count, list, more);
  }).catch(() => body.replaceChildren(h("p", { class: "iv-empty" }, t("쌓인 소식을 받지 못했어요. 잠시 뒤 다시 눌러 주세요.", "Couldn't load saved posts. Please try again shortly."))));
  return box;
}

export function immLiveCard(h: H, d: ImmLive): HTMLElement {
  const items = d.items.filter((i) => !i.hide), byId = new Map(items.map((i) => [i.id, i]));
  const subs = (id: string): LiveItem[] => items.filter((i) => i.of === id);
  const fresh = (i: LiveItem): boolean => !i.base && Date.now() - Date.parse(i.seen) < 864e5;
  const hasRumour = d.sources.some((s) => s.kind === "rumour");
  let sel = "all", open = false;

  const row = (it: LiveItem): HTMLElement => {
    const sub = subs(it.id), head = title(it), say = line(it), tell = say ? null : sub.find((s) => s.kind === "expert" && line(s));   // 공식 글에 한 줄이 없으면 딸린 전문가 글의 한 줄을 보여 준다
    const meta = it.kind === "rumour" ? t(`서로 다른 글 ${it.n ?? 0}곳 · ${md(nzDay(it.seen))} 처음 봄`, `${it.n ?? 0} separate posts · first seen ${md(nzDay(it.seen))}`) : `${who(it)} · ${when(it)}`;
    const foot: (Node | string)[] = [];
    if (it.kind === "rumour") foot.push(...(it.refs ?? []).flatMap((r, k) => [k ? " · " : "", link(r.url, r.site)]));
    else foot.push(link(it.url, it.kind === "official" ? t("공식 원문", "Official page") : t("원문", "Source")));
    if (it.more) foot.push(t(` · 같은 날 ${it.more}건 더`, ` · ${it.more} more the same day`));
    return h("li", { class: "iv-row" },
      h("p", { class: "iv-meta" }, h("span", { class: `iv-k ${it.kind}` }, LABEL[it.kind]), " ", h("span", {}, meta), fresh(it) ? h("b", { class: "iv-new" }, t("새 글", "New")) : null),
      h("h3", {}, it.kind === "rumour" ? `“${head}”` : head),
      say ? h("p", { class: "iv-line" }, say) : null,
      it.kind === "rumour" ? h("p", { class: "iv-line" }, t("공식 발표 없음. 14일 안에 확인되지 않으면 내려가요.", "No official announcement. Removed if not confirmed within 14 days."))
        : it.kind === "plan" ? h("p", { class: "iv-line mut" }, t("아직 시행 전이라 바뀔 수 있어요.", "Not in force yet, so it may change.")) : null,
      it.from ? h("p", { class: "iv-from" }, h("b", {}, t("시행", "In force")), ` ${(it.dates ?? [it.from]).map(ymd).join(" · ")}`, it.dates ? h("span", {}, t(" 내용마다 달라요", " varies by change")) : null) : null,
      h("p", { class: "iv-links" }, ...foot),
      sub.length ? h("ul", { class: "iv-sub", "aria-label": t("같은 건을 다룬 글", "Posts about the same change") }, ...sub.slice(0, 4).map((s) => h("li", {},
        h("span", {}, s.kind === "rumour" ? t("먼저 돌던 소문", "Earlier rumour") : s.kind === "plan" ? t("먼저 나온 예고", "Earlier plan") : s.kind === "official" ? t("규정 개정문", "Amendment circular") : LABEL.expert), " ",
        link(s.url, s.kind === "official" ? s.no || who(s) : s.name), fresh(s) ? h("b", { class: "iv-new" }, t(" 새 글", " New")) : null, s === tell ? h("p", { class: "iv-line" }, line(s)) : null))) : null);
  };

  const list = h("ul", { class: "iv-list" });
  const more = h("button", { type: "button", class: "iv-more" });
  const chips = h("div", { class: "iv-chips", role: "group", "aria-label": t("종류", "Type") }, ...CHIPS.map(([k, l]) => {
    const b = h("button", { type: "button", "aria-pressed": String(k === sel) }, l);
    b.addEventListener("click", () => { sel = k; open = false; draw(); });
    b.dataset.k = k;
    return b;
  }));
  function draw(): void {
    chips.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.k === sel)));
    // '전체'에서는 묶인 글을 윗글 아래에만, 종류를 고르면 그 종류의 글을 모두
    const rows = items.filter((i) => (sel === "all" ? !(i.of && byId.has(i.of)) : i.kind === sel));
    const show = open ? rows : rows.slice(0, FIRST);
    list.replaceChildren(...show.map(row));
    if (!rows.length) list.append(empty());
    more.hidden = rows.length <= FIRST;
    more.textContent = open ? t("접기", "Show less") : t(`${rows.length - FIRST}건 더 보기`, `Show ${rows.length - FIRST} more`);
    more.setAttribute("aria-expanded", String(open));
  }
  more.addEventListener("click", () => { open = !open; draw(); });
  const empty = (): HTMLElement => sel === "rumour" && !hasRumour
    ? h("li", { class: "iv-empty" }, h("p", {}, t("소문을 모을 출처가 아직 연결되지 않았어요.", "No rumour source is connected yet.")),
      h("p", { class: "iv-links" }, link("https://section.cafe.naver.com/ca-fe/home/search/articles?q=" + encodeURIComponent("뉴질랜드 이민"), t("네이버 카페에서 찾기", "Search Naver Cafe")), " · ",
        link("https://www.reddit.com/r/newzealand/search/?q=immigration%20visa&restrict_sr=1&sort=new", t("레딧에서 찾기", "Search Reddit"))))
    : h("li", { class: "iv-empty" }, h("p", {}, sel === "rumour" ? t("지금 도는 소문이 없어요.", "No rumours right now.") : t("최근에 새 글이 없어요.", "Nothing new lately.")));
  draw();

  const stamp = h("span", { class: "iv-stamp" }, t(`${d.every_min}분마다 확인`, `Checked every ${d.every_min} min`));
  // '마지막 확인'만 보면 새 글이 있었는지 알 수 없어서, 가장 최근에 새로 들어온 글의 날짜도 함께 적는다
  const lastNew = items.filter((i) => !i.base).map((i) => i.seen).sort().pop(), tail = lastNew ? t(` · 마지막 새 글 ${md(nzDay(lastNew))}`, ` · last new post ${md(nzDay(lastNew))}`) : "";
  const setStamp = (iso: string): void => { const ago = relTime(iso); if (ago) stamp.textContent = t(`마지막 확인 ${ago}`, `Last checked ${ago.replace("분 전", " min ago").replace("시간 전", " h ago").replace("일 전", " d ago")}`) + tail; };
  setStamp(d.checked);
  void lastCheck().then((v) => { if (v && v > d.checked) setStamp(v); });

  const src = (k: Kind): HTMLElement | null => {
    const xs = d.sources.filter((s) => s.kind === k);
    return xs.length ? h("li", {}, h("b", {}, LABEL[k]), " ", ...xs.flatMap((s, i) => [i ? " · " : "", s.url ? link(s.url, s.name) : s.name, s.ok ? "" : h("span", { class: "iv-bad" }, t(" ⚠ 연결 안 됨", " ⚠ not connected"))])) : null;
  };
  // 쌓인 소식: 최근 목록에서 내려간 글도 지우지 않고 모아 둔 것 (소문 제외)
  const kept = d.archive?.total ? h("div", { class: "ik-slot" }) : null;
  if (kept) {
    const a = d.archive!, words = (on: boolean): string => on ? t("쌓인 소식 접기", "Hide saved posts") : t(`📚 지금까지 쌓인 소식 ${a.total}건 보기`, `📚 See all ${a.total} saved posts`);
    const b = h("button", { type: "button", class: "iv-more ik-open", "aria-expanded": "false" }, words(false));
    b.addEventListener("click", () => { const on = b.getAttribute("aria-expanded") !== "true"; b.setAttribute("aria-expanded", String(on)); b.textContent = words(on); if (on) kept.append(keptPanel(h, Object.keys(a.years))); else kept.querySelector(".ik")?.remove(); });
    kept.append(b);
  }
  return h("section", { class: "home-card iv", "aria-labelledby": "iv-title" },
    h("div", { class: "iv-head" }, h("h2", { id: "iv-title" }, t("이민 속보", "Immigration live")), stamp), chips, list, more, kept,
    h("details", { class: "iv-src" }, h("summary", {}, t(`확인하는 곳 ${d.sources.filter((s) => s.ok).length}곳`, `${d.sources.filter((s) => s.ok).length} sources checked`)), h("ul", {}, src("official"), src("plan"), src("expert"), src("rumour"))),
    h("p", { class: "iv-note" }, t("낮 시간에 30분마다 확인해요. 위 목록에서 내려간 글도 '쌓인 소식'에 계속 남아요. 소문은 홈 화면과 알림에는 올리지 않아요. 이민 자문이 아니에요.", "Checked every 30 minutes in the daytime. Posts that leave the list above stay in the saved posts. Rumours never go on the home screen or in alerts. Not immigration advice.")));
}
