// 🧺 각국 비상 대비 지침 — 안보 탭 카드 + 홈 '두 나라' 비교용
//  · data/prep-guides.json: 나라별 '스스로 버틸 기간'·물·현금 권고 (공식 기관 링크, 손으로 확인해 갱신)
//  · data/prep-news.json: Google 뉴스에서 모은 '비축·현금 권고' 뉴스 (scripts/prep_news.py, 매일)
type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

export interface Guide {
  id: string; flag: string; name: string; agency: string; days: number | null; days_ideal?: number; since: string;
  water: string; cash: string; cash_k: "yes" | "amount" | "unk"; conf: "공식" | "보도"; note: string; src: [string, string][];
}
export interface Guides { checked: string; note: string; cash_ref: { text: string; src: [string, string][] }; countries: Guide[] }
export interface PrepNews { updated: string; stale?: boolean; items: { id: string; title: string; title_ko?: string; url: string; source: string; lang: string; date: string; c: string[] }[] }

const safe = (u: string) => (/^https?:\/\//i.test(u) ? u : "#");
const ext = (h: H, url: string, text: string) => h("a", { href: safe(url), target: "_blank", rel: "noopener noreferrer" }, text);
const md = (d: string) => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;

let gCache: Promise<Guides | null> | null = null, nCache: Promise<PrepNews | null> | null = null;
const getJSON = <T,>(p: string): Promise<T | null> => fetch(p, { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<T>) : null)).catch(() => null);
export const loadGuides = () => (gCache ??= getJSON<Guides>("./data/prep-guides.json"));
export const loadPrepNews = () => (nCache ??= getJSON<PrepNews>("./data/prep-news.json"));

const CASH_IC: Record<Guide["cash_k"], [string, string]> = { amount: ["💶", "현금 금액까지 권고"], yes: ["💵", "현금 보관 권고"], unk: ["·", "현금 안내 확인 못함"] };
const MAX_D = 10;

/** 안보 탭: 나라별 권고 기간 막대 + 펼치면 물·현금·출처 + 각국 뉴스 */
export function prepGuidesCard(h: H, g: Guides, news: PrepNews | null, home: string[] = ["nz", "kr"]): HTMLElement {
  const items = news?.items ?? [];
  const byC = (id: string) => items.filter((x) => x.c.includes(id));
  const week = g.countries.filter((c) => (c.days ?? 0) >= 7), three = g.countries.filter((c) => c.days != null && c.days < 7);
  let open: string | null = null, filter = "all";
  const body = h("div", {});

  const row = (c: Guide) => {
    const d = c.days, ideal = c.days_ideal && d != null && c.days_ideal > d ? c.days_ideal : null;
    const n = byC(c.id).length, [ic, icT] = CASH_IC[c.cash_k];
    const bar = d == null
      ? h("span", { class: "pg-none" }, "일수 명시 없음")
      : h("span", { class: "pg-bar", "aria-hidden": "true" },
        h("i", { class: "pg-solid", style: `width:${(Math.min(d, MAX_D) / MAX_D) * 100}%` }),
        ideal ? h("i", { class: "pg-ideal", style: `width:${((Math.min(ideal, MAX_D) - d) / MAX_D) * 100}%` }) : null);
    const label = d == null ? "—" : ideal ? `${d}~${ideal}일` : d >= 7 && d % 7 === 0 ? `${d / 7}주일` : `${d}일`;
    const btn = h("button", { type: "button", class: `pg-row${home.includes(c.id) ? " pg-home" : ""}`, "aria-expanded": String(open === c.id),
      title: `${c.name}: ${d == null ? "일수 명시 없음" : ideal ? `최소 ${d}일, 가능하면 ${ideal}일` : label} · ${icT}` },
      h("span", { class: "pg-name" }, `${c.flag} ${c.name}`), bar, h("span", { class: "pg-val" }, label),
      h("span", { class: "pg-cash", title: icT, "aria-label": icT }, ic), h("span", { class: "pg-n" }, n ? `📰${n}` : ""));
    btn.addEventListener("click", () => { open = open === c.id ? null : c.id; draw(); });
    const wrap = h("li", {}, btn);
    if (open === c.id) {
      const rel = byC(c.id).slice(0, 4);
      wrap.append(h("div", { class: "pg-detail" },
        h("p", {}, h("strong", {}, c.agency), h("small", { class: "muted" }, ` · ${c.since}${c.conf === "보도" ? " · 보도·재게시로 확인" : ""}`)),
        h("ul", { class: "pg-facts" }, h("li", {}, "💧 물: ", c.water), h("li", {}, `${ic === "·" ? "💵" : ic} 현금: `, c.cash), h("li", {}, "📝 ", c.note)),
        rel.length ? h("ul", { class: "tz-arts" }, ...rel.map((x) => newsLine(h, x, g))) : null,
        h("p", { class: "board-note" }, "출처: ", ...c.src.flatMap(([u, t], i) => [i ? " · " : "", ext(h, u, t)]))));
    }
    return wrap;
  };

  const draw = () => {
    const cs = new Set(items.flatMap((x) => x.c));
    const chips = h("div", { class: "chips", role: "group", "aria-label": "뉴스 나라" },
      ...["all", ...g.countries.map((c) => c.id).filter((id) => cs.has(id))].map((id) => {
        const c = g.countries.find((x) => x.id === id);
        const b = h("button", { type: "button", class: "chip", "aria-pressed": String(filter === id) }, id === "all" ? "전체" : `${c!.flag} ${c!.name}`);
        b.addEventListener("click", () => { filter = id; draw(); });
        return b;
      }));
    const shown = (filter === "all" ? items : byC(filter)).slice(0, 8);
    body.replaceChildren(
      h("p", {}, h("strong", {}, `1주일 이상 ${week.length}곳`), ` (${week.map((c) => c.name).join("·")}) · `, h("strong", {}, `3일(72시간) ${three.length}곳`),
        " · 현금 금액까지 정한 곳: ", g.countries.filter((c) => c.cash_k === "amount").map((c) => c.name).join("·") || "없음"),
      h("div", { class: "pg-axis", "aria-hidden": "true" }, h("span", {}), h("span", { class: "pg-ticks" }, ...[3, 7, 10].map((t) => h("i", { style: `left:${(t / MAX_D) * 100}%` }, `${t}일`)))),
      h("ul", { class: "pg-list" }, ...g.countries.map(row)),
      h("p", { class: "muted pg-legend" }, h("i", { class: "pg-key pg-solid" }), " 권고 기간 ", h("i", { class: "pg-key pg-ideal" }), " 가능하면(3~7일 = 최소 3일, 가능하면 7일) · 💵 현금 권고 · 💶 금액까지 · 📰 최근 뉴스 수 — 나라를 누르면 물·현금·출처"),
      h("p", { class: "pg-cashref" }, "💶 ", g.cash_ref.text, " ", ...g.cash_ref.src.map(([u, t]) => ext(h, u, t))),
      h("h3", {}, "📰 최근 각국 대비 권고 뉴스"),
      items.length ? chips : "",
      shown.length ? h("ul", { class: "tz-arts" }, ...shown.map((x) => newsLine(h, x, g)))
        : h("p", { class: "muted" }, news ? "최근 45일 안에 모인 관련 뉴스가 없어요." : "뉴스는 매일 새벽 모아요. 아직 모은 자료가 없어요."),
      h("p", { class: "board-note" }, `지침 확인 ${g.checked}`, news ? ` · 뉴스 갱신 ${md(news.updated.slice(0, 10))}${news.stale ? " (수집 실패 — 지난 자료)" : ""}` : "",
        " · 각국 권고를 요약한 것이라 세부 내용은 기관 링크에서 확인하세요. '보도'로 표시한 나라는 공식 원문 대신 보도·재게시로 확인했어요."));
  };
  draw();
  return h("section", { class: "home-card pg-card", "aria-labelledby": "pg-h" }, h("h2", { id: "pg-h" }, "🧺 각국 비상 대비 지침 — 며칠 버틸 준비를 하라고 하나"), body);
}

function newsLine(h: H, x: PrepNews["items"][number], g: Guides): HTMLElement {
  const flags = x.c.map((id) => g.countries.find((c) => c.id === id)?.flag ?? "").join("");
  return h("li", {}, flags ? `${flags} ` : "", ext(h, x.url, x.title_ko ?? x.title), x.title_ko ? h("small", { class: "muted tz-en" }, ` ${x.title}`) : null,
    h("small", { class: "muted" }, ` · ${x.source} · ${md(x.date)}`));
}

/** 홈 '같은 주제, 두 나라'의 안보 줄: 한국·뉴질랜드 권고 비교 */
export function prepPair(g: Guides): { kr: Guide; nz: Guide } | null {
  const kr = g.countries.find((c) => c.id === "kr"), nz = g.countries.find((c) => c.id === "nz");
  return kr && nz ? { kr, nz } : null;
}
