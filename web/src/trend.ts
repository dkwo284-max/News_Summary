// 트렌드 탭: 지금 뜨는 검색어(Google Trends) · 넷플릭스 Top 10 · YouTube 인기 · 한국 박스오피스
import { EN } from "./ui";
const T = (ko: string, en: string) => (EN ? en : ko);
type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

interface News { title: string; url: string; source: string }
interface GItem { q: string; traffic?: string; news: News[]; pic?: string; streak?: number; seen?: number; first?: string; why?: string; cat?: string }
interface NItem { rank: number; title: string; season: string; weeks: number | null; prev: number | null }
interface NGeo { week: string; tv: NItem[]; films: NItem[] }
interface YItem { id: string; title: string; channel: string; published: string; views: number | null; cat: string }
interface Box { date: string; items: { rank: number; title: string; open: string; audi: number; acc: number; change: number; new: boolean }[] }
export interface Trends {
  updated: string;
  google: Record<string, GItem[]>;
  hidden?: Record<string, number>;   // 외국어로 찾은 말이라 뺀 수
  netflix: Record<string, NGeo>;
  youtube?: Record<string, YItem[]>;
  boxoffice?: Box;
}

let cache: Promise<Trends | null> | null = null;
export function loadTrends(): Promise<Trends | null> {
  cache ??= fetch("./data/trends.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<Trends>) : null)).catch(() => null);
  return cache;
}

const GEO_KEY = "daily-brief:trend-geo", NF_KEY = "daily-brief:trend-nf", CAT_KEY = "daily-brief:trend-cat";
const get = (k: string, d: string) => { try { return localStorage.getItem(k) || d; } catch { return d; } };
const put = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* 무시 */ } };
const WATCH = new Set(["영상·방송", "영화·드라마", "음악", "연예·인물", "게임"]);
const enc = encodeURIComponent;
const ext = (h: H, href: string, label: string, cls = "") => h("a", { href, target: "_blank", rel: "noopener", class: cls }, label);
const md = (d: string) => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
const views = (n: number | null) => (n == null ? "" : n >= 1e8 ? `${(n / 1e8).toFixed(1)}억회` : n >= 1e4 ? `${Math.round(n / 1e4).toLocaleString("ko-KR")}만회` : `${n.toLocaleString("ko-KR")}회`);

function seg(h: H, name: string, opts: [string, string][], cur: string, on: (v: string) => void): HTMLElement {
  return h("div", { class: "seg", role: "radiogroup" }, ...opts.map(([v, label]) => {
    const inp = h("input", { type: "radio", name, value: v });
    inp.checked = v === cur;
    inp.addEventListener("change", () => on(v));
    return h("label", {}, inp, label);
  }));
}

function googleList(h: H, items: GItem[], geo: string): HTMLElement {
  const cats = ["전체", "🎬 볼거리만", ...Array.from(new Set(items.map((x) => x.cat).filter((c): c is string => !!c)))];
  let cat = get(CAT_KEY, "전체");
  if (!cats.includes(cat)) cat = "전체";
  const list = h("ol", { class: "tr-list" });
  const draw = () => {
    const shown = items.filter((x) => cat === "전체" || (cat === "🎬 볼거리만" ? WATCH.has(x.cat ?? "") : x.cat === cat));
    list.replaceChildren(...(shown.length ? shown.map((x) => {
      const badge = (x.streak ?? 1) <= 1 && (x.seen ?? 1) <= 1 ? h("span", { class: "tr-badge new" }, "NEW") : h("span", { class: "tr-badge" }, `${x.streak ?? 1}일째`);
      const why = x.why || x.news[0]?.title || "";
      const yt = `https://www.youtube.com/results?search_query=${enc(x.q)}`;
      return h("li", { class: "tr-item" },
        h("span", { class: "tr-rank" }, String(items.indexOf(x) + 1)),
        h("div", { class: "tr-body" },
          h("div", { class: "tr-q" }, h("b", {}, x.q), badge, x.cat ? h("span", { class: "tr-cat" }, x.cat) : null, x.traffic ? h("span", { class: "tr-traffic" }, `검색 ${x.traffic}`) : null),
          why ? h("p", { class: `tr-why${x.why ? "" : " raw"}` }, why) : null,
          h("div", { class: "tr-links" },
            x.news[0] ? ext(h, x.news[0].url, `📰 ${x.news[0].source || "기사"}`) : null,
            ext(h, yt, "▶ 영상"),
            ext(h, `https://www.google.com/search?q=${enc(x.q)}${geo === "NZ" ? "&gl=nz" : "&gl=kr"}`, "🔎 검색"))));
    }) : [h("li", { class: "muted" }, "이 분류에 해당하는 검색어가 없어요.")]));
  };
  const chips = h("div", { class: "chips tr-chips" }, ...cats.map((c) => {
    const b = h("button", { type: "button", class: "chip", "aria-pressed": String(c === cat) }, c);
    b.addEventListener("click", () => { cat = c; put(CAT_KEY, c); chips.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", String(x === b))); draw(); });
    return b;
  }));
  draw();
  return h("div", {}, chips, list);
}

function move(x: NItem): HTMLElement | string {
  if (x.prev == null) return x.weeks === 1 || x.weeks == null ? "NEW" : `${x.weeks}주째`;
  const d = x.prev - x.rank;
  return d > 0 ? `▲${d}` : d < 0 ? `▼${-d}` : "–";
}

function netflixList(h: H, n: NGeo | undefined): HTMLElement {
  if (!n) return h("p", { class: "muted" }, "넷플릭스 순위를 아직 받지 못했어요.");
  const box = h("div", {});
  let kind = get(NF_KEY, "tv");
  const draw = () => {
    const items = kind === "films" ? n.films : n.tv;
    box.replaceChildren(h("ol", { class: "tr-list nf" }, ...items.map((x) => {
      const m = move(x);
      return h("li", { class: "tr-item" },
        h("span", { class: "tr-rank" }, String(x.rank)),
        h("div", { class: "tr-body" },
          h("div", { class: "tr-q" }, h("b", {}, x.title), h("span", { class: `tr-badge${m === "NEW" ? " new" : String(m).startsWith("▲") ? " up" : String(m).startsWith("▼") ? " down" : ""}` }, m),
            x.weeks && x.weeks > 1 && x.prev != null ? h("span", { class: "tr-traffic" }, `${x.weeks}주째 순위권`) : null),
          x.season && x.season !== x.title ? h("p", { class: "tr-why raw" }, x.season) : null,
          h("div", { class: "tr-links" },
            ext(h, `https://www.netflix.com/search?q=${enc(x.title)}`, "넷플릭스에서 보기"),
            ext(h, `https://www.youtube.com/results?search_query=${enc(x.title + " trailer")}`, "▶ 예고편"))));
    })));
  };
  draw();
  return h("div", {}, seg(h, "tr-nf", [["tv", "시리즈"], ["films", "영화"]], kind, (v) => { kind = v; put(NF_KEY, v); draw(); }),
    h("p", { class: "board-note" }, `${md(n.week)}까지 한 주 기준 · 지난주 순위와 비교`), box);
}

function youtubeList(h: H, items: YItem[] | undefined): HTMLElement {
  if (!items?.length) return h("p", { class: "muted" }, "YouTube 인기 영상은 YouTube API 키(무료)를 넣으면 여기에 보여요.");
  return h("ol", { class: "tr-yt" }, ...items.slice(0, 12).map((v, i) => h("li", {},
    h("a", { href: `https://www.youtube.com/watch?v=${enc(v.id)}`, target: "_blank", rel: "noopener", class: "tr-yt-a" },
      h("img", { src: `https://i.ytimg.com/vi/${enc(v.id)}/mqdefault.jpg`, alt: "", loading: "lazy", width: "120", height: "68" }),
      h("span", { class: "tr-yt-t" }, h("b", {}, `${i + 1}. ${v.title}`), h("small", {}, [v.channel, views(v.views), v.cat].filter(Boolean).join(" · ")))))));
}

function boxList(h: H, b: Box | undefined): HTMLElement | null {
  if (!b?.items.length) return null;
  return h("section", { class: "home-card tr-sec" }, h("h3", {}, `🎟 한국 박스오피스 (${md(b.date)})`),
    h("ol", { class: "tr-list" }, ...b.items.map((x) => h("li", { class: "tr-item" },
      h("span", { class: "tr-rank" }, String(x.rank)),
      h("div", { class: "tr-body" },
        h("div", { class: "tr-q" }, h("b", {}, x.title), h("span", { class: `tr-badge${x.new ? " new" : x.change > 0 ? " up" : x.change < 0 ? " down" : ""}` }, x.new ? "NEW" : x.change > 0 ? `▲${x.change}` : x.change < 0 ? `▼${-x.change}` : "–")),
        h("p", { class: "tr-why raw" }, `하루 ${x.audi.toLocaleString("ko-KR")}명 · 누적 ${x.acc.toLocaleString("ko-KR")}명${x.open ? ` · ${x.open} 개봉` : ""}`))))),
    h("p", { class: "board-note" }, "출처: 영화진흥위원회 KOBIS"));
}

export function trendView(h: H, t: Trends): HTMLElement {
  const root = h("div", { class: "trend" });
  let geo = get(GEO_KEY, "KR");
  const body = h("div", {});
  const draw = () => {
    const g = t.google[geo] ?? [];
    const watch = g.filter((x) => WATCH.has(x.cat ?? "")).slice(0, 3);
    body.replaceChildren(...[
      watch.length ? h("p", { class: "tr-top" }, "🎬 지금 볼거리: ", ...watch.flatMap((x, i) => [i ? " · " : "", h("b", {}, x.q)])) : null,
      h("section", { class: "home-card tr-sec" }, h("h3", {}, "🔥 지금 뜨는 검색어"),
        g.length ? googleList(h, g, geo) : h("p", { class: "muted" }, "검색어 자료를 아직 받지 못했어요."),
        t.hidden?.[geo] ? h("p", { class: "board-note" }, geo === "KR" ? T(`한국에 사는 외국인이 모국어로 찾은 검색어 ${t.hidden[geo]}개는 뺐어요. 검색이 많은 순서예요.`, `Left out ${t.hidden[geo]} searches made in other languages. Sorted by search volume.`) : T(`영어가 아닌 말로 찾은 검색어 ${t.hidden[geo]}개는 뺐어요. 검색이 많은 순서예요.`, `Left out ${t.hidden[geo]} searches not in English. Sorted by search volume.`)) : null,
        h("p", { class: "board-note" }, "Google Trends 기준 · 'n일째'는 하루 두 번 확인해 연속으로 보인 날 수 · 설명은 관련 기사 제목을 바탕으로 AI가 쓴 한 줄이라 틀릴 수 있어요 (회색 글씨는 기사 제목 그대로).")),
      h("section", { class: "home-card tr-sec" }, h("h3", {}, "🎬 넷플릭스 이번 주 Top 10"), netflixList(h, t.netflix[geo])),
      t.youtube?.[geo]?.length ? h("section", { class: "home-card tr-sec" }, h("h3", {}, "▶️ YouTube 인기 영상"), youtubeList(h, t.youtube?.[geo]),
        h("p", { class: "board-note" }, "YouTube 인기 차트(음악·영화·게임 중심) 기준")) : null,
      geo === "KR" ? boxList(h, t.boxoffice) : null].filter((x): x is HTMLElement => x != null));
  };
  root.append(
    h("div", { class: "tr-head" },
      seg(h, "tr-geo", [["KR", "🇰🇷 한국"], ["NZ", "🇳🇿 뉴질랜드"]], geo, (v) => { geo = v; put(GEO_KEY, v); draw(); }),
      h("span", { class: "tr-upd" }, `업데이트 ${new Date(t.updated).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit" })}`)),
    body);
  draw();
  return root;
}
