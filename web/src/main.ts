import "./style.css";
import "./app.css";
import { immNumbersCard, incidentPinsCard, laneOf, LANES, scheduleCard, visaChips, visaTags, weeklyCard } from "./diverse";
import { applySettings, loadSettings, saveSettings, type Settings } from "./settings";
import { EN, fmtDay, icon, nzToday, safeUrl } from "./ui";
import { fetchLive, loadLive, type LiveData } from "./live";
import { isWarning, uvPill, uvTitle } from "./home-extra";
import { headerPill, importFromHash, renderEditor, visaCard } from "./visa";
import { gpSection, loadGP } from "./gpmap";
import { articleCard } from "./card";
import { loadIncidents, safetyAlert, safetySection } from "./crimemap";
import { loadTension, worldView } from "./tension";
import { loadGuides, loadPrepNews, prepGuidesCard } from "./prep";
import { loadTrends, trendView } from "./trend";
import { findHits, importWatchFromHash, loadAreas, loadWatch, mentions, neighbourhoodView, renderWatchEditor, type Hit } from "./areas";
import { EDU_OTHER, EDU_TOPICS, buildSeen, eduTopic, followUpdates, isOld, loadFollows, loadNewOnly, saveNewOnly, unfollow, type SeenIndex, englishUrl, setEnglishUrl } from "./news-tools";
import { homeView, statusPanel } from "./home";
import { decisionCard, ruleTimeline, type RuleDate } from "./immtime";
import { alertPoints, noteVisit } from "./today";
import { trackerCard } from "./tracker";
import { compareCard } from "./hood-compare";
import type { PolicyData, PolicyNews } from "./policy";
import type { Alert, ArchiveIndex, Brief, FuelPrice, Item, ProcessingItem, Section, SectionKey } from "./types";

// ── 탭/카테고리 정의 ───────────────────────────────────────
interface TabDef {
  id: string;
  icon: string;
  label: string;
  en: string;   // 영어 화면의 짧은 이름 (아래 탭 줄은 한 칸이 45px 안팎)
  sections: SectionKey[];
}

const TABS: TabDef[] = [
  { id: "home", icon: "🏠", label: "홈", en: "Home", sections: [] },
  { id: "akl", icon: "🏙️", label: "오클랜드", en: "Auckland", sections: ["akl_safety", "akl_local", "akl_life", "akl_property", "akl_health", "akl_education", "nz_auckland"] },
  { id: "nz", icon: "🇳🇿", label: "뉴질랜드", en: "NZ", sections: ["nz_society", "nz_education", "nz_economy", "nz_politics", "nz_national"] },
  { id: "leisure", icon: "🏌️", label: "레저", en: "Leisure", sections: [] },
  { id: "imm", icon: "🛂", label: "이민", en: "Visas", sections: ["nz_immigration"] },
  { id: "world", icon: "🌐", label: "세계", en: "World", sections: ["kr_world", "kr_tech"] },
  { id: "kr", icon: "🇰🇷", label: "한국", en: "Korea", sections: ["kr_society", "kr_economy", "kr_realestate", "kr_entertainment", "kr_politics"] },
  { id: "trend", icon: "🔥", label: "트렌드", en: "Trends", sections: [] },
];
const KR_CHIPS: { key: SectionKey | "all" | "krstocks"; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "kr_society", label: "사회" },
  { key: "kr_economy", label: "경제" },
  { key: "kr_realestate", label: "부동산" },
  { key: "kr_entertainment", label: "연예" },
  { key: "kr_politics", label: "정치" },
  { key: "krstocks", label: "📈 한국 주식" },
];

// ── 상태 ──────────────────────────────────────────────────
const settings: Settings = loadSettings();
let brief: Brief | null = null;
type ChipKey = SectionKey | "all" | "hood" | "leisure" | "car" | "tension" | "housing" | "buy" | "stocks" | "krstocks" | ImmKey;
type ImmKey = "news" | "mine" | "times" | "paths" | "rules" | "stats";
type Chip = { key: ChipKey; label: string };
const NZ_CHIPS: Chip[] = [
  { key: "all", label: "전체" },
  { key: "nz_society", label: "사회" },
  { key: "nz_education", label: "교육" },
  { key: "nz_economy", label: "경제" },
  { key: "nz_politics", label: "정치" },
  { key: "housing", label: "부동산" },
  { key: "buy", label: "🔑 집 사기" },
  { key: "stocks", label: "📈 NZ 주식" },
];
const AKL_CHIPS: Chip[] = [
  { key: "all", label: "전체" },
  { key: "akl_safety", label: "치안" },
  { key: "akl_local", label: "동네" },
  { key: "akl_life", label: "생활" },
  { key: "hood", label: "📍 내 동네" },
  { key: "akl_property", label: "주거·생활비" },
  { key: "akl_health", label: "의료" },
  { key: "car", label: "🚗 자동차" },
  { key: "akl_education", label: "교육" },
];
// 이민 탭: 21화면 길이로 이어지던 것을 여섯 칸으로 나눔
const IMM_CHIPS: Chip[] = [
  { key: "news", label: EN ? "News" : "소식" },
  { key: "mine", label: "내 일정" },
  { key: "times", label: "처리 기간" },
  { key: "paths", label: "영주권 경로" },
  { key: "rules", label: "규정 변경" },
  { key: "stats", label: "통계·정당" },
];
// 탭별로 선택한 카테고리 칩
const chipState: Record<string, ChipKey> = { kr: "all", nz: "all", akl: "all", world: "all", imm: "news" };
const WORLD_CHIPS: Chip[] = [
  { key: "all", label: "전체" },
  { key: "kr_world", label: "국제" },
  { key: "kr_tech", label: "기술·과학" },
  { key: "tension", label: "🛡 안보" },
];
let query = "";
let viewingLatest = true;
let live: LiveData | null = loadLive();
let liveError = "";
let liveBusy = false;
const AUTO_REFRESH_MS = 60 * 1000;
const AUTO_REFRESH_MIN_AGE_MS = 50 * 1000; // 갱신 직후 타이머가 겹쳐도 한 번 건너뛰지 않도록 주기보다 조금 짧게
let watch = loadWatch();
let newOnly = loadNewOnly(); // 새 소식만 보기 (지난 브리핑에 나온 기사·반복 기사·지난 소식 숨김)
let eduFilter = "all"; // 교육 칩 주제 필터
let visaFilter = "all"; // 이민 레이더 비자 종류 필터
let weeklyCache: Promise<unknown> | null = null;
const loadWeekly = () => (weeklyCache ??= getJSON<unknown>("./data/weekly.json").catch(() => null));
const HIGHER_KEY = "daily-brief:edu-higher";
let eduHigher = (() => { try { return localStorage.getItem(HIGHER_KEY) === "1"; } catch { return false; } })(); // 대학·유학생 기사 보기 (기본 숨김)
const eduHidden = (it: Item, key: SectionKey) => (key === "akl_education" || key === "nz_education") && !eduHigher && eduTopic(it).key === "higher";
const CARD_MODE_KEY = "daily-brief:card-mode";
let cardMode: "compact" | "full" = (() => { try { return localStorage.getItem(CARD_MODE_KEY) === "full" ? "full" : "compact"; } catch { return "compact"; } })(); // 기본은 간단히(제목·한 줄 요약)
let searchPast = false; // 검색에 지난 30일 브리핑 포함
let pastCache: Brief[] | null = null;
let seenIdx: SeenIndex | null = null; // 지금 보는 브리핑 이전 3일치 기사 (새 소식 판단용)
let since: string | null = null; // 지난번에 본 브리핑 날짜 (처음 쓰는 기기면 null)

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const main = $<HTMLElement>("main");

// ── 유틸 ──────────────────────────────────────────────────
function h<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string> = {},
  ...children: (Node | string | null | undefined)[]
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") el.className = v;
    else el.setAttribute(k, v);
  }
  for (const c of children) if (c != null) el.append(c); // 문자열은 텍스트 노드 → XSS 안전
  return el;
}

// 생성 시각은 브리핑 기준 타임존(뉴질랜드)으로. 기기 시간대가 다르면 어느 시각인지 함께 적는다
function fmtTime(iso: string, timeZone?: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const o = { hour: "numeric", minute: "2-digit" } as const;
  const here = d.toLocaleTimeString("ko-KR", o);
  try {
    const t = d.toLocaleTimeString("ko-KR", { ...o, timeZone });
    return t === here ? t : `뉴질랜드 ${t}`;
  } catch {
    return here;
  }
}

function fmtDateLabel(date: string): string {
  const d = new Date(date + "T00:00:00");
  return d.toLocaleDateString("ko-KR", { year: "numeric", month: "long", day: "numeric", weekday: "short" });
}

function visibleSections(tab: Pick<TabDef, "sections">): SectionKey[] {
  return tab.sections.filter((k) => k !== "kr_politics" || settings.showPolitics);
}

// ── 데이터 ────────────────────────────────────────────────
async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(path, { cache: "no-cache" });
  if (!res.ok) throw new Error(`${res.status} ${path}`);
  return res.json() as Promise<T>;
}

async function loadIndex(): Promise<string[]> {
  try {
    return (await getJSON<ArchiveIndex>("./data/index.json")).dates.slice(0, 30);
  } catch {
    return [];
  }
}

async function loadBrief(date?: string): Promise<void> {
  main.setAttribute("aria-busy", "true");
  try {
    brief = await getJSON<Brief>(date ? `./data/${date}.json` : "./data/latest.json");
    viewingLatest = !date;
  } catch {
    brief = null;
  }
  main.removeAttribute("aria-busy");
  if (brief && viewingLatest) since = noteVisit(brief.date);   // '지난 방문 이후' 목록의 기준 날짜
  seenIdx = null;
  renderAll();
  autoRefreshLive();
  // 지난 브리핑을 받아 '새 소식' 판단 기준을 만든 뒤 다시 그린다 (받기 전에는 '지난 소식'만 숨김)
  const cur = brief;
  if (cur) void recentBriefs().then((r) => {
    if (brief !== cur) return;
    seenIdx = buildSeen(cur, r);
    renderHeader(); // 탭 이름 옆 '새 소식 N'
    renderTabs(); // 이민 탭 숫자(새 소식 수)
    if (!query) renderMain();
  }).catch(() => undefined);
}

// ── 렌더링 ────────────────────────────────────────────────
const tabName = (t: TabDef): HTMLElement => h("span", EN ? { "data-noi18n": "" } : {}, EN ? t.en : t.label);
/** 이 탭의 '새 소식' 수 (지난 3일 브리핑·반복 보도·지난 소식 제외). 지난 브리핑을 받기 전에는 모름(null) */
function freshCount(tab: TabDef): number | null {
  if (!brief || !seenIdx || !tab.sections.length) return null;
  const ids = new Set<string>();
  return visibleSections(tab).flatMap((k) => (brief!.sections[k]?.items ?? []).filter((it) => !eduHidden(it, k)))
    .filter((it) => (ids.has(it.id) ? false : (ids.add(it.id), true))).filter((it) => !isOld(it, seenIdx)).length;
}

/** 머리 부분: 홈은 날짜가 제목이고 날씨·환율 한 줄이 붙는다. 다른 탭은 탭 이름이 제목. 제목을 누르면 날짜를 고른다(투명한 select) */
function renderHeader(): void {
  const when = $<HTMLParagraphElement>("when");
  const extras = $<HTMLDivElement>("extras");
  extras.replaceChildren();
  if (!brief) {
    when.textContent = "브리핑을 불러오지 못했습니다";
    return;
  }
  const tab = TABS.find((t) => t.id === settings.tab) ?? TABS[0], home = tab.id === "home";
  const caret = h("span", { class: "top-caret", "aria-hidden": "true" }, icon("down"));
  $("brand").replaceChildren(...(home ? [fmtDay(brief.date), caret] : [tabName(tab)]));
  const parts: (Node | string)[] = home ? [h("span", {}, `${fmtTime(brief.generated_at, brief.timezone)} 생성`)] : [h("span", {}, fmtDay(brief.date)), caret];
  if (!viewingLatest) {
    const back = h("button", { type: "button", class: "when-back" }, "오늘 브리핑으로 ›");
    back.addEventListener("click", () => { const sel = $<HTMLSelectElement>("date-select"); if (sel.options.length) sel.selectedIndex = 0; void loadBrief(); });
    parts.push(" · ", h("span", { class: "when-old" }, "지난 브리핑"), " ", back);
  } else if (home && brief.date < nzToday()) parts.push(" · ", h("span", {}, "오늘 브리핑은 준비 중"));
  else if (!home) {
    const n = freshCount(tab);
    if (n) parts.push(" · ", h("span", {}, `새 소식 ${n}`));
  }
  when.replaceChildren(...parts);
  if (!home) return;
  // 최신 브리핑을 볼 때는 새로고침한 실시간 값이 있으면 그것을, 아니면 브리핑 생성 시점 값을 보여준다
  const useLive = viewingLatest && live != null;
  const fx = useLive && live!.fx != null ? live!.fx : brief.extras?.nzd_krw;
  if (fx) extras.append(h("span", { class: "pill", title: `1 NZD = ${fx.toLocaleString("ko-KR")}원` }, "NZD ", h("strong", {}, `${fx.toLocaleString("ko-KR", { maximumFractionDigits: 1 })}원`)));
  const usd = useLive && live!.usd != null ? live!.usd : brief.extras?.usd_krw;
  if (usd) extras.append(h("span", { class: "pill", title: `1 USD = ${usd.toLocaleString("ko-KR")}원` }, "USD ", h("strong", {}, `${Math.round(usd).toLocaleString("ko-KR")}원`)));
  const aud = useLive && live!.aud != null ? live!.aud : brief.extras?.aud_krw;
  if (aud) extras.append(h("span", { class: "pill", title: `1 AUD = ${aud.toLocaleString("ko-KR")}원` }, "AUD ", h("strong", {}, `${Math.round(aud).toLocaleString("ko-KR")}원`)));
  const jpy = useLive && live!.jpy != null ? live!.jpy : brief.extras?.jpy100_krw;
  if (jpy) extras.append(h("span", { class: "pill", title: `100 JPY = ${jpy.toLocaleString("ko-KR")}원` }, "JPY100 ", h("strong", {}, `${Math.round(jpy).toLocaleString("ko-KR")}원`)));
  const btc = useLive && live!.btc != null ? live!.btc : brief.extras?.btc_usd;
  if (btc) extras.append(h("span", { class: "pill", title: `1 BTC = $${btc.toLocaleString("en-US")}` }, "BTC ", h("strong", {}, `$${(btc / 1000).toFixed(1)}k`)));
  const lw = useLive ? live!.weather : null;
  const w = brief.extras?.auckland_weather;
  // 오클랜드 기상 특보가 있으면 날씨 칸 아이콘을 ⚠️ 로 (다른 지역 특보는 홈 날씨 카드에만)
  const aklAlerts = (brief.extras?.weather_alerts ?? []).filter((x) => x.auckland && isWarning(x));
  const wxIcon = aklAlerts.length ? "⚠️ " : "🌤 ";
  const wxWarn = aklAlerts.length ? ` · 기상 특보: ${aklAlerts.map((x) => x.title_ko).join(" / ")}` : "";
  const wxCls = `pill wxp${aklAlerts.length ? " wx-warn" : ""}`;
  if (lw) {
    const rain = lw.rain != null ? ` · 강수 ${lw.rain}%` : "";
    const uv = lw.uvNow ?? lw.uv ?? w?.uv;
    extras.prepend(h("span", { class: wxCls, title: `오클랜드 지금 ${lw.now}° (${lw.min}°~${lw.max}°) ${lw.desc}${rain}${lw.uvNow != null ? ` · 지금 자외선 ${Math.round(lw.uvNow)}${lw.uv != null ? ` (오늘 최고 ${Math.round(lw.uv)})` : ""}` : uvTitle(uv)}${wxWarn}` }, wxIcon, h("strong", {}, `${lw.now}°`), ` ${lw.desc}${lw.rain != null ? ` · ☂${lw.rain}%` : ""}`, uvPill(h, uv)));
  } else if (w) {
    const rain = w.rain_chance != null ? ` · 강수 ${w.rain_chance}%` : "";
    extras.prepend(h("span", { class: wxCls, title: `오클랜드 ${w.min}°~${w.max}° ${w.desc}${rain}${uvTitle(w.uv)}${wxWarn}` }, wxIcon, h("strong", {}, `${w.min}~${w.max}°`), ` ${w.desc}${w.rain_chance != null ? ` · ☂${w.rain_chance}%` : ""}`, uvPill(h, w.uv)));
  }
  const vp = headerPill(h);
  if (vp) extras.append(vp);
  if (viewingLatest) {
    const btn = h("button", { class: `refresh${liveBusy ? " spinning" : ""}`, type: "button", "aria-label": "환율·날씨 새로고침", title: "환율·날씨 새로고침" }, "↻");
    btn.disabled = liveBusy;
    btn.addEventListener("click", () => void refreshLive());
    const stamp = liveError
      ? liveError
      : useLive
        ? `${new Date(live!.at).toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" })} 기준${live!.fxSource ? ` · 환율 ${live!.fxSource}` : ""}`
        : "브리핑 생성 시점 기준";
    btn.title = `환율·날씨 새로고침 (${stamp})`;
    extras.append(h("span", { class: "live-row" }, btn, h("span", { class: `stamp${liveError ? " err" : ""}`, role: "status" }, liveError ? "새로고침 실패" : useLive ? new Date(live!.at).toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" }) : "")));
  }
}

// auto: 자동 갱신은 버튼을 돌리지 않고, 실패해도 직전 값을 그대로 둔다(1분마다 오류 문구가 깜빡이지 않게)
async function refreshLive(auto = false): Promise<void> {
  if (liveBusy) return;
  liveBusy = true;
  if (!auto) renderHeader();
  try {
    live = await fetchLive(live);
    liveError = "";
    window.dispatchEvent(new Event("db:live")); // 홈 날씨 카드의 '지금 자외선'을 새 값으로
  } catch {
    if (!auto || !live) liveError = navigator.onLine ? "새로고침 실패 — 잠시 후 다시" : "오프라인 — 새로고침 불가";
  }
  liveBusy = false;
  renderHeader();
}

// 접속·탭 복귀·온라인 복구 때, 그리고 탭이 열려 있는 동안 1분마다 환율·날씨를 자동 갱신한다. 방금 갱신했다면 건너뛴다.
function autoRefreshLive(): void {
  if (!viewingLatest || document.hidden || !navigator.onLine) return;
  if (live && Date.now() - new Date(live.at).getTime() < AUTO_REFRESH_MIN_AGE_MS) return;
  void refreshLive(true);
}

function renderTabs(): void {
  const nav = $<HTMLElement>("tabs");
  nav.replaceChildren(
    ...TABS.map((t) => {
      const selected = settings.tab === t.id;
      const ic = h("span", { class: "tab-icon", "aria-hidden": "true" }, t.icon);
      const label = h("span", { class: "tab-label", ...(EN ? { "data-noi18n": "" } : {}) }, EN ? t.en : t.label);
      const btn = h("button", {
        class: "tab", role: "tab", id: `tab-${t.id}`,
        title: t.id === "imm" ? "이민 레이더" : t.label,
        "aria-selected": String(selected), "aria-controls": "main", tabindex: selected ? "0" : "-1",
      }, ic, label);
      // 이민 탭의 빨간 숫자 = 새 소식 수 (지난 브리핑을 받기 전에는 표시하지 않고, 받은 뒤 다시 그린다)
      const n = t.id === "imm" ? freshCount(t) : null;
      if (n) {
        ic.append(h("b", { class: "tab-badge" }, String(n)));
        btn.append(h("span", { class: "sr-only" }, `새 소식 ${n}건`));
      }
      btn.addEventListener("click", () => selectTab(t.id));
      btn.addEventListener("keydown", (e) => {
        const i = TABS.findIndex((x) => x.id === t.id);
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          const next = TABS[(i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length];
          selectTab(next.id);
          document.getElementById(`tab-${next.id}`)?.focus();
        }
      });
      return btn;
    }),
  );
}

function selectTab(id: string): void {
  closeSearch();   // 검색 중에 탭을 누르면 검색을 닫고 그 탭으로
  settings.tab = id;
  saveSettings(settings);
  renderHeader();
  renderTabs();
  renderMain();
  window.scrollTo({ top: 0 });
}

/** 오늘의 이민 알림에 오른 기사인가 (같은 기사를 위에 따로 또 보여 주지 않고 카드에 표시만) */
const isAlert = (it: Item): boolean => !!brief?.meta?.alerts?.some((a) => it.sources.some((s) => s.url && s.url === a.url));
function card(item: Item, region: "kr" | "nz", label?: string): HTMLElement {
  const edu = !!item.id && (["akl_education", "nz_education"] as const).some((k) => brief?.sections[k]?.items.some((x) => x.id === item.id));
  return articleCard(h, item, { region, label, edu, date: brief?.date ?? "", alert: isAlert(item), near: mentions(item, [...watch.suburbs, ...watch.schools]), open: cardMode === "full" });
}
/** 기사 카드 묶음: 휴대폰은 한 줄, 넓은 화면은 두 단 */
const cards = (items: Item[], region: "kr" | "nz"): HTMLElement => h("div", { class: "cards" }, ...items.map((it) => card(it, region)));

function sectionBlock(key: SectionKey, showHeading: boolean): HTMLElement | null {
  if (!brief) return null;
  const sec = brief.sections[key];
  if (!sec) return null;
  const region = key.startsWith("kr_") ? "kr" : "nz";
  const wrap = h("section", { class: "section", "aria-labelledby": `h-${key}` });
  wrap.append(h("h2", { id: `h-${key}`, class: showHeading ? "sec-title" : "sr-only" }, sec.label));
  if (sec.error && viewingLatest && brief.meta?.degraded) wrap.append(h("p", { class: "degraded sec-pending", role: "status" }, "⏳ 이 탭의 AI 요약을 다시 만드는 중이에요. 그동안 원문 제목으로 보여요. 완성되면 자동으로 바뀌어요."));
  if (sec.briefing) wrap.append(h("p", { class: "briefing" }, h("span", { class: "briefing-label" }, "오늘의 한 줄"), sec.briefing));
  if (!sec.items.length) wrap.append(h("p", { class: "empty" }, "새 소식이 없습니다."));
  const isEdu = key === "akl_education" || key === "nz_education";
  const visible = isEdu ? sec.items.filter((it) => !eduHidden(it, key)) : sec.items;
  const base = isEdu && eduFilter !== "all" ? visible.filter((it) => eduTopic(it).key === eduFilter) : visible;
  const shown = newOnly ? base.filter((it) => !isOld(it, seenIdx)) : base;
  const hidden = base.length - shown.length;
  if (newOnly && sec.items.length && !shown.length) wrap.append(h("p", { class: "empty" }, `오늘 처음 나온 소식이 없어요 (지난 소식 ${hidden}건 숨김).`));
  // 이민 레이더는 오늘의 알림에 오른 기사, 그다음 최신 기사 순(발행 시각 내림차순, 시각이 없는 기사는 뒤로 — 같으면 선별 순서 유지)
  const items = key === "nz_immigration"
    ? [...shown].sort((x, y) => +isAlert(y) - +isAlert(x) || (y.published_at ? Date.parse(y.published_at) : -Infinity) - (x.published_at ? Date.parse(x.published_at) : -Infinity))
    : shown;
  if (key === "nz_immigration" && items.length) {
    const chips = visaChips(h, items, visaFilter, (k) => { visaFilter = k; renderMain(); });
    if (chips) wrap.append(chips);
    const fit = visaFilter === "all" ? items : items.filter((it) => visaTags(it).includes(visaFilter));
    if (!fit.length) wrap.append(h("p", { class: "empty" }, "이 비자 종류의 오늘 소식은 없어요."));
    for (const ln of LANES) {
      const li = fit.filter((it) => laneOf(it) === ln.key);
      if (!li.length) continue;
      wrap.append(h("h3", { class: "lane-title" }, ln.label, h("small", { class: "muted" }, ` ${li.length}건 · ${ln.note}`)));
      wrap.append(cards(li, region));
    }
  } else if (items.length) wrap.append(cards(items, region));
  if (newOnly && hidden && shown.length) wrap.append(h("p", { class: "muted hidden-note" }, `지난 브리핑에 나온 소식 ${hidden}건은 숨겼어요.`));
  return wrap;
}

function renderChips(tabId: string): HTMLElement | null {
  let chips: Chip[];
  if (tabId === "kr") {
    chips = KR_CHIPS.filter((c) => (c.key !== "kr_politics" || settings.showPolitics) && (c.key === "all" || c.key === "krstocks" || !!brief?.sections[c.key as SectionKey])); // 예전 브리핑엔 부동산 칸 없음
  } else if (tabId === "akl") {
    if (!brief?.sections.akl_life) return null; // 예전 브리핑(오클랜드 단일 섹션)
    chips = AKL_CHIPS;
  } else if (tabId === "world") {
    if (!brief?.sections.kr_world) return null; // 예전 브리핑(세계 뉴스 섹션 없음 → 안보만)
    chips = WORLD_CHIPS;
  } else if (tabId === "imm") {
    chips = IMM_CHIPS;
  } else {
    // 예전 브리핑(뉴질랜드 단일 섹션)에는 칩을 보여주지 않음
    if (!brief?.sections.nz_society) return null;
    chips = NZ_CHIPS;
  }
  if (!chips.some((c) => c.key === chipState[tabId])) chipState[tabId] = chips[0].key;
  const count = tabId === "imm" ? new Set(visibleSections(TABS.find((t) => t.id === "imm")!).flatMap((k) => (brief?.sections[k]?.items ?? []).map((it) => it.id))).size : 0;
  const row = h("div", { class: "chips tabchips", role: "group", "aria-label": "카테고리" }, ...chips.map((c) => {
    const b = h("button", { type: "button", class: "chip", "aria-pressed": String(chipState[tabId] === c.key) }, h("span", {}, c.label), c.key === "news" && count ? ` ${count}` : null);
    b.addEventListener("click", () => pickChip(tabId, c.key));
    return b;
  }));
  // 다시 그려도 고른 칩이 보이게 (칩 줄은 옆으로 밀리는 줄)
  requestAnimationFrame(() => {
    const on = row.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (on) row.scrollLeft = Math.max(0, on.offsetLeft - 48);
  });
  return row;
}
/** 칩을 누르면 그 칸의 맨 위부터 (칩 줄은 화면 위에 붙어 있어 아래쪽을 읽다가도 바로 바꿀 수 있다) */
function pickChip(tabId: string, key: ChipKey): void {
  chipState[tabId] = key;
  renderMain();
  const y = main.offsetTop - (getComputedStyle($("tabs")).position === "sticky" ? $("tabs").offsetHeight : 0);
  if (window.scrollY > y) window.scrollTo({ top: y });
}

function renderSearch(): void {
  if (!brief) return;
  const q = query.toLowerCase();
  const hits: { item: Item; key: SectionKey }[] = [];
  for (const tab of TABS) {
    for (const key of visibleSections(tab)) {
      for (const item of brief.sections[key]?.items ?? []) {
        const hay = [item.title_ko, item.original_title ?? "", item.why_it_matters ?? "", ...item.summary_ko, ...item.tags,
          item.impact?.reason ?? "", ...(item.impact?.actions ?? []), item.changed ?? "",
          ...item.sources.map((s) => s.name)].join(" ").toLowerCase();
        if (hay.includes(q) && !hits.some((x) => x.item.id === item.id)) hits.push({ item, key }); // 이민 레이더 중복 제외
      }
    }
  }
  const pastBtn = h("button", { type: "button", class: "chip", "aria-pressed": String(searchPast) }, "🗂 지난 30일까지 검색");
  pastBtn.addEventListener("click", () => { searchPast = !searchPast; renderMain(); });
  main.append(h("div", { class: "chips" }, pastBtn), h("p", { class: "result-count", role: "status" }, `‘${query}’ 오늘 브리핑 검색 결과 ${hits.length}건`));
  main.append(h("div", { class: "cards" }, ...hits.map(({ item, key }) => {
    // 검색 결과에서는 '사회'처럼 같은 이름이 두 나라에 있으므로 나라를 붙여 표시
    const label = brief!.sections[key].label;
    const tagged = (key === "kr_world" || key === "kr_tech") ? `세계 ${label}` : key.startsWith("kr_") ? `한국 ${label}` : key.startsWith("akl_") ? `오클랜드 ${label}`
      : ["nz_auckland", "nz_immigration"].includes(key) ? label : `뉴질랜드 ${label}`;
    return card(item, key.startsWith("kr_") ? "kr" : "nz", tagged);
  })));
  if (searchPast) {
    const slot = h("section", { class: "past-hits" }, h("p", { class: "muted" }, "지난 브리핑을 불러오는 중…"));
    main.append(slot);
    void allBriefs().then((all) => {
      if (!slot.isConnected) return;
      const rows: { date: string; label: string; item: Item }[] = [];
      for (const b of all) {
        if (b.date === brief!.date) continue;
        const done = new Set<string>();
        for (const [k, sec] of Object.entries(b.sections)) {
          if (k === "kr_politics" && !settings.showPolitics) continue;
          for (const it of sec.items) {
            const hay = [it.title_ko, it.original_title ?? "", ...it.summary_ko, ...it.tags].join(" ").toLowerCase();
            if (hay.includes(q) && !done.has(it.id)) { done.add(it.id); rows.push({ date: b.date, label: sectionLabelOf(b, k as SectionKey), item: it }); }
          }
        }
      }
      rows.sort((a, c) => c.date.localeCompare(a.date));
      slot.replaceChildren(h("h2", { class: "sec-title" }, `지난 브리핑 검색 결과 ${rows.length}건`),
        rows.length ? h("ul", { class: "hm-list past-list" }, ...rows.slice(0, 80).map((r) => h("li", {}, h("small", { class: "muted" }, `${r.date.slice(5).replace("-", "/")} ${r.label} · `),
          r.item.sources[0] ? h("a", { href: safeUrl(r.item.sources[0].url), target: "_blank", rel: "noopener noreferrer" }, r.item.title_ko) : r.item.title_ko))) : h("p", { class: "muted" }, "지난 30일에는 없어요."));
    });
  }
}

const sectionLabelOf = (b: Brief, key: SectionKey): string => {
  const l = b.sections[key]?.label ?? "";
  return (key === "kr_world" || key === "kr_tech") ? `세계 ${l}` : key.startsWith("kr_") ? `한국 ${l}` : key.startsWith("akl_") ? `오클랜드 ${l}` : ["nz_auckland", "nz_immigration"].includes(key) ? l : `뉴질랜드 ${l}`;
};

async function allBriefs(): Promise<Brief[]> {
  if (pastCache) return pastCache;
  const dates = await loadIndex();
  const got = await Promise.all(dates.map((d) => getJSON<Brief>(`./data/${d}.json`).catch(() => null)));
  pastCache = got.filter((b): b is Brief => !!b);
  return pastCache;
}

// AI 요약·선별이 실패한 날: 원문으로 보이는 이유와 자동 재시도 안내
function degradedBanner(): HTMLElement | null {
  const m = brief?.meta;
  if (!m?.degraded || !viewingLatest) return null;
  const tries = m.retries ?? 0;
  const msg = tries >= 6
    ? "오늘은 AI 서버 오류가 길어져 일부 탭이 아직 원문으로 보여요. 오전 중 계속 자동으로 다시 시도하고, 요약이 끝난 탭은 이미 완성돼 있어요."
    : "AI 서버 오류로 일부 탭의 요약이 아직 안 끝났어요. 실패한 탭만 30분 간격으로 자동 복구 중이고, 나머지 탭은 이미 완성돼 있어요.";
  return h("section", { class: "degraded", role: "status" }, h("strong", {}, "⚠️ AI 요약 일부 실패 "), msg);
}

// 목록 위 한 줄: 지금 칸의 새 소식·지난 소식·영향 높음 수 + '새 소식만' 토글
function overview(keys: SectionKey[]): HTMLElement | null {
  if (!brief) return null;
  const ids = new Set<string>();
  const items = keys.flatMap((k) => (brief!.sections[k]?.items ?? []).filter((it) => !eduHidden(it, k))).filter((it) => (ids.has(it.id) ? false : (ids.add(it.id), true)));
  if (!items.length) return null;
  const fresh = items.filter((it) => !isOld(it, seenIdx)).length;
  const high = items.filter((it) => it.impact?.level === "high").length;
  const tog = h("button", { type: "button", class: "chip ov-toggle", "aria-pressed": String(newOnly) }, "🆕 새 소식만");
  tog.addEventListener("click", () => {
    newOnly = !newOnly;
    saveNewOnly(newOnly);
    renderMain();
  });
  return h("section", { class: "ovl", "aria-label": "오늘 한눈에" },
    h("p", {}, seenIdx ? h("b", {}, `새 소식 ${fresh}`) : h("span", {}, "새 소식 확인 중"), items.length - fresh ? h("span", {}, `지난 소식 ${items.length - fresh}`) : null, high ? h("b", { class: "hi" }, `영향 높음 ${high}`) : null), tog);
}

// 팔로우한 이슈: 오늘 브리핑에 나온 관련 기사
function followSection(): HTMLElement | null {
  if (!brief || !loadFollows().length) return null;
  const ups = followUpdates(brief);
  const n = ups.reduce((a, f) => a + f.items.length, 0);
  const box = h("details", { class: "follows" }, h("summary", {}, `📌 팔로우 중인 이슈 ${ups.length}개${n ? ` · 오늘 새 소식 ${n}건` : " · 오늘은 새 소식 없음"}`));
  box.open = n > 0;
  box.append(h("ul", {}, ...ups.map(({ follow, items }) => {
    const x = h("button", { type: "button", class: "link-btn", "aria-label": `${follow.title} 팔로우 해제` }, "해제");
    x.addEventListener("click", () => { unfollow(follow.id); renderMain(); });
    return h("li", {}, h("div", { class: "fl-head" }, h("strong", {}, follow.title), h("small", { class: "muted" }, ` ${follow.since.slice(5).replace("-", "/")}부터`), " ", x),
      items.length ? h("ul", { class: "fl-items" }, ...items.slice(0, 4).map(({ item, section }) => h("li", {},
        h("span", { class: "sec-label" }, section), " ",
        item.sources[0] ? h("a", { href: safeUrl(item.sources[0].url), target: "_blank", rel: "noopener noreferrer" }, item.title_ko) : item.title_ko))) : h("p", { class: "muted" }, "오늘은 관련 새 소식이 없어요."));
  })));
  return box;
}

// 교육 칩: 주제별 필터 (정책·교사·급식·학군·안전·대학) — 규칙 기반, AI 없음
function eduTopicBar(keys: SectionKey[]): HTMLElement | null {
  if (!brief) return null;
  const all = keys.flatMap((k) => (brief!.sections[k]?.items ?? []).map((it) => ({ it, k })));
  const higherN = all.filter(({ it }) => eduTopic(it).key === "higher").length;
  const items = all.filter(({ it, k }) => !eduHidden(it, k)).map(({ it }) => it);
  if (!all.length) return null;
  const count: Record<string, number> = {};
  for (const it of items) count[eduTopic(it).key] = (count[eduTopic(it).key] ?? 0) + 1;
  const tabs = [{ key: "all", label: "전체", icon: "", color: "var(--accent)" }, ...EDU_TOPICS, EDU_OTHER].filter((t) => t.key === "all" || count[t.key]);
  if (eduFilter !== "all" && !count[eduFilter]) eduFilter = "all";
  const total = items.length;
  const dist = h("div", { class: "edu-dist", role: "img", "aria-label": "교육 기사 주제 비율" },
    ...tabs.filter((t) => t.key !== "all").map((t) => h("i", { style: `flex:${count[t.key]};background:${t.color}`, title: `${t.label} ${count[t.key]}건` })));
  const chips = h("div", { class: "chips edu-chips", role: "group", "aria-label": "교육 주제" }, ...tabs.map((t) => {
    const b = h("button", { type: "button", class: "chip", "aria-pressed": String(eduFilter === t.key), style: t.key === "all" ? "" : `--c:${t.color}` },
      `${t.icon ? t.icon + " " : ""}${t.label} ${t.key === "all" ? total : count[t.key]}`);
    b.addEventListener("click", () => { eduFilter = t.key; renderMain(); });
    return b;
  }));
  // 대학·유학생은 기본 숨김 — 켜면 보이고 주제 칩에도 나타남 (이 기기에 저장)
  const hb = h("button", { type: "button", class: "chip edu-higher", "aria-pressed": String(eduHigher), style: "--c:#0d9488" },
    `🎓 대학·유학생 ${eduHigher ? "보는 중" : `보기${higherN ? ` (${higherN}건 숨김)` : ""}`}`);
  hb.addEventListener("click", () => {
    eduHigher = !eduHigher;
    try { localStorage.setItem(HIGHER_KEY, eduHigher ? "1" : "0"); } catch { /* 무시 */ }
    if (!eduHigher && eduFilter === "higher") eduFilter = "all";
    renderMain();
  });
  return h("section", { class: "edu-bar" }, dist, chips, hb);
}

/** 직접 만든 화면(지도·표·그래프)이 들어가는 칩 — 기사 목록이 아니라서 넓은 화면에서도 한 단으로 */
const CUSTOM = new Set<ChipKey>(["hood", "leisure", "car", "tension", "housing", "buy", "stocks", "krstocks"]);

/** 따로 받는 자료로 만드는 카드의 자리. 그사이 다른 화면으로 옮겼으면 버린다 */
function lazy(load: () => Promise<(Node | null)[]>): HTMLElement {
  const slot = h("div", { class: "slot" }, h("p", { class: "muted" }, "불러오는 중…"));
  void load().then((els) => { if (slot.isConnected) slot.replaceChildren(...els.filter((x): x is Node => !!x)); })
    .catch(() => { if (slot.isConnected) slot.replaceChildren(h("p", { class: "muted" }, "자료를 불러오지 못했어요. 잠시 뒤 다시 열어 주세요.")); });
  return slot;
}

function renderMain(): void {
  main.replaceChildren();
  const wide = !!query || settings.tab === "home" || settings.tab === "imm" || (["akl", "nz", "world", "kr"].includes(settings.tab) && !CUSTOM.has(chipState[settings.tab]));
  main.classList.toggle("wide", wide);   // 넓은 화면에서 두 단으로 펼칠 화면인가
  if (!brief) {
    main.append(h("div", { class: "empty-state" },
      h("p", {}, "아직 표시할 브리핑이 없습니다."),
      h("p", { class: "muted" }, navigator.onLine ? "매일 아침 8시 전에 새 브리핑이 올라옵니다." : "오프라인 상태이며 저장된 브리핑이 없습니다.")));
    return;
  }
  if (query) {
    renderSearch();
    return;
  }
  const tab = TABS.find((t) => t.id === settings.tab) ?? TABS[0];
  main.setAttribute("aria-labelledby", `tab-${tab.id}`);
  const banner = degradedBanner();
  if (tab.id === "home") {
    if (banner) main.append(banner);
    main.append(homeView(h, { brief, recent, series, since: viewingLatest ? since : null, latest: viewingLatest, follow: followSection(),
      tabs: TABS, sections: visibleSections, fresh: (it) => !isOld(it, seenIdx), hidden: eduHidden, goTab: selectTab, rerender: renderMain, suburbs: watch.suburbs,
      liveWx: () => (viewingLatest && live?.weather ? live.weather : null),
      goSafety: () => { chipState.akl = "akl_safety"; selectTab("akl"); },
      goSecurity: () => { chipState.world = "tension"; selectTab("world"); } }));
    return;   // 지난 14일치를 받으면 loadBrief 가 한 번 더 그린다
  }
  if (tab.id === "leisure") {
    void renderLeisure();
    return;
  }
  if (tab.id === "trend") {
    const slot = h("div", {}, h("p", { class: "muted" }, "트렌드를 불러오는 중…"));
    main.append(slot);
    void loadTrends().then((t) => {
      if (!slot.isConnected) return;
      slot.replaceChildren(t ? trendView(h, t) : h("p", { class: "muted" }, "아직 트렌드 자료가 없어요. 하루 두 번(오전·오후 6시쯤) 갱신됩니다."));
    });
    return;
  }
  if (tab.id === "world" && (!brief.sections.kr_world || chipState.world === "tension")) {
    // 안보(세계 군사 긴장도): 예전 브리핑은 이것만, 새 브리핑은 '🛡 안보' 칩에서
    const wchips = renderChips("world");
    if (wchips) main.append(wchips);
    main.append(...securityBlocks());
    return;
  }
  if (tab.id === "kr" || tab.id === "nz" || tab.id === "akl" || tab.id === "world") {
    const chips = renderChips(tab.id);
    if (chips) main.append(chips);
    if (banner) main.append(banner);
    const sel = chipState[tab.id];
    if (tab.id === "nz" && sel === "buy") {
      // 집 사기 가이드: 단계별 체크리스트·처음 현금·매년 비용·bright-line (home-buying.json, 손으로 확인해 갱신)
      const slot = h("div", {}, h("p", { class: "muted" }, "집 사기 가이드를 불러오는 중…"));
      main.append(slot);
      void import("./buyhome").then(async (m) => {
        const g = await m.loadBuyGuide();
        if (slot.isConnected) slot.replaceChildren(g ? m.buyGuideView(h, g) : h("p", { class: "muted" }, "집 사기 가이드를 불러오지 못했어요."));
      });
      return;
    }
    if (tab.id === "nz" && sel === "stocks") {
      // NZ 주식 요약: 마켓 레이더(Whale_Radar)의 nz.json — 지수·배당 높은 순·1년 수익 상위·다가오는 배당락·세계 경쟁력 (평일 갱신)
      const slot = h("div", {}, h("p", { class: "muted" }, "NZ 주식 자료를 불러오는 중…"));
      main.append(slot);
      void import("./nzstocks").then(async (m) => {
        const d = await m.loadNzStocks();
        if (slot.isConnected) slot.replaceChildren(d ? m.nzStocksView(h, d) : h("p", { class: "muted" }, "NZ 주식 자료를 불러오지 못했어요. ",
          h("a", { href: m.NZ_APP }, "마켓 레이더 NZ 탭에서 보기 ›")));
      });
      return;
    }
    if (tab.id === "kr" && sel === "krstocks") {
      // 한국 주식: 국내 상장 비과세 ETF (커버드콜 분배율·수익률, 매매차익 비과세 국내주식형) + 일반 주식 — kr-etf.json(세금·보수, 손으로 확인) + kr-stocks.json(수익률·배당, 매주 자동)
      const slot = h("div", {}, h("p", { class: "muted" }, "한국 주식 자료를 불러오는 중…"));
      main.append(slot);
      void import("./krstocks").then(async (m) => {
        const [d, st] = await Promise.all([m.loadKrEtf(), m.loadKrStocks()]);
        if (slot.isConnected) slot.replaceChildren(d ? m.krEtfView(h, d, st) : h("p", { class: "muted" }, "한국 주식 자료를 불러오지 못했어요."));
      });
      return;
    }
    if (tab.id === "nz" && sel === "housing") {
      // 부동산 시장판: 집값·렌트·호주 동조 (housing.json, 월 2회 갱신)
      const slot = h("div", {}, h("p", { class: "muted" }, "부동산 자료를 불러오는 중…"));
      main.append(slot);
      void import("./housing").then(async (m) => {
        const d = await m.loadHousing();
        if (slot.isConnected) slot.replaceChildren(d ? m.housingView(h, d) : h("p", { class: "muted" }, "아직 부동산 자료가 없어요. 매달 6일·20일에 갱신됩니다."));
      });
      return;
    }
    if (tab.id === "kr" && sel === "kr_realestate") {
      // 서울·경기 37곳 아파트값 지도 + 금액대별 한 달 변화 (seoul-housing.json, 국토부 실거래가, 매일) — 기사 위에
      const slot = h("div", {});
      main.append(slot);
      void import("./seoul").then(async (m) => {
        const [d, shp, pub] = await m.loadSeoul();
        if (slot.isConnected) slot.replaceChildren(d ? m.seoulView(h, d, shp, pub) : h("p", { class: "muted" }, "서울 구별 실거래 시세는 준비 중이에요."));
      });
    }
    if (!CUSTOM.has(sel)) {
      const ov = overview((sel === "all" ? visibleSections(tab) : [sel as SectionKey]).filter((k) => brief!.sections[k]));
      if (ov) main.append(ov);
      const fs = followSection();
      if (fs) main.append(fs);
    }
    if (tab.id === "akl") {
      // 관심 동네 반경 2km 안 최근 7일 1급 사건 알림 (모든 칩 위)
      const alertSlot = h("div", {});
      main.append(alertSlot);
      void Promise.all([loadIncidents(), loadGP()]).then(([inc, gp]) => {
        const homes = Object.fromEntries(watch.suburbs.filter((x) => gp?.suburbs[x]).map((x) => [x, gp!.suburbs[x]]));
        const a = safetyAlert(h, inc, homes);
        if (a && alertSlot.isConnected) alertSlot.replaceChildren(a);
      });
    }
    if (tab.id === "akl" && sel === "hood") {
      renderHood();
      return;
    }
    if (tab.id === "akl" && sel === "car") {
      const slot = h("div", {}, h("p", { class: "muted" }, "불러오는 중…"));
      main.append(slot);
      void Promise.all([import("./carmap"), loadGP()]).then(async ([m, gp]) => {
        const [data, market] = await Promise.all([m.loadCar(), m.loadMarket()]);
        const homes = watch.suburbs.filter((x) => gp?.suburbs[x]).map((x) => ({ s: x, at: gp!.suburbs[x] as [number, number] }));
        if (slot.isConnected) slot.replaceChildren(m.carSection(h, data, homes, market));
      });
      return;
    }
    if (tab.id === "akl" && sel === "all") {
      const wslot = h("div", {});
      main.append(wslot);
      const cur3 = brief;
      void loadWeekly().then((w) => { const wc = weeklyCard(h, "akl", w as never, null); if (wc && wslot.isConnected && brief === cur3) wslot.replaceWith(wc); });
      const pins = incidentPinsCard(h, brief, () => { chipState.akl = "akl_safety"; renderMain(); });
      if (pins) main.append(pins);
      const sch = scheduleCard(h, brief, visibleSections(tab));
      if (sch) main.append(sch);
    }
    if (tab.id === "akl") {
      // 생활비 지표는 주거·생활비 칩에서만, 주제별 안내 링크는 해당 칩에서
      if (sel === "akl_property") {
        const hslot = h("div", {});
        main.append(hslot);
        void import("./housing").then(async (m) => {
          const d = await m.loadHousing();
          if (d && hslot.isConnected) hslot.replaceWith(m.housingSummary(h, d, () => { chipState.nz = "housing"; selectTab("nz"); }));
        });
        const go = h("button", { type: "button", class: "link-btn" }, "단계별 체크리스트·비용·세금 보기 ›");
        go.addEventListener("click", () => { chipState.nz = "buy"; selectTab("nz"); });
        main.append(h("section", { class: "home-card bh-link" }, h("h2", {}, "🔑 오클랜드에서 집 사기 가이드"),
          h("p", { class: "muted" }, "자격 확인 → 대출 → 실사 → 계약 → 정산까지 서류·비용과 rates·양도세(bright-line)를 한 화면에"), go));
        const costs = costBoard();
        if (costs) main.append(costs);
      }
      const guide = topicGuide(sel);
      if (guide) main.append(guide);
      if (sel === "akl_safety") {
        const slot = h("div", {});
        main.append(slot);
        void Promise.all([loadIncidents(), loadGP()]).then(([inc, gp]) => {
          const homes = Object.fromEntries(watch.suburbs.filter((x) => gp?.suburbs[x]).map((x) => [x, gp!.suburbs[x]]));
          if (slot.isConnected) slot.replaceChildren(safetySection(h, inc, homes, gp?.suburbs ?? {}));
        });
      }
      if (sel === "akl_property") {
        // 지역별 민족 구성(인구총조사 거주자 분포 — 동네 고를 때 참고, 범죄 자료 아님)
        const eslot = h("div", {});
        main.append(eslot);
        void import("./ethmap").then(async (m) => [await m.ethnicSection(h, watch.suburbs), await m.originSection(h)] as const).then(([el, origin]) => {
          if (eslot.isConnected) eslot.replaceChildren(el, ...(origin ? [origin] : []));
        });
      }
      if (sel === "akl_health") {
        const slot = h("div", {});
        main.append(slot);
        void loadGP().then((gp) => {
          if (slot.isConnected) slot.replaceChildren(gpSection(h, gp, watch.suburbs));
        });
      }
    }
    if (tab.id === "nz" && sel === "nz_economy") {
      const rates = ratesBoard();
      if (rates) main.append(rates);
    }
    const keys = (sel === "all" ? visibleSections(tab) : [sel as SectionKey]).filter((k) => brief!.sections[k]);
    if (sel === "akl_education" || sel === "nz_education") {
      const bar = eduTopicBar(keys);
      if (bar) main.append(bar);
    } else eduFilter = "all";
    for (const k of keys) {
      const block = sectionBlock(k, !!chips);
      if (block) main.append(block);
    }
    if (tab.id === "world" && sel === "all") {
      // '전체'에는 국제·기술 기사 아래에 안보(긴장도·각국 대비 지침)도 함께
      main.append(h("h2", { class: "sec-title world-sec-title" }, "🛡 안보"), ...securityBlocks());
    }
  } else {
    const chips = renderChips(tab.id);
    if (chips) main.append(chips);
    if (banner) main.append(banner);
    immBlocks(chipState.imm as ImmKey);
  }
  const failed = brief.meta?.failed_feeds ?? [];
  if (failed.length) {
    main.append(h("details", { class: "failed" },
      h("summary", {}, `수집 실패한 피드 ${failed.length}개`),
      h("ul", {}, ...failed.map((f) => h("li", {}, f.name ? `${f.name} (${f.id})` : f.id)))));
  }
}

// ── 이민 탭 여섯 칸 (모두 공식 자료·기사에서 규칙으로 만든 카드, AI 없음) ──
const loadRules = () => lazy(async () => [ruleTimeline(h, (await getJSON<{ items: RuleDate[] }>("./data/rule-dates.json")).items)]);
const decisions = (): HTMLElement | null => decisionCard(h, brief?.extras?.processing_times?.items ?? []);
const IV_H = "daily-brief:iv-h";   // 이민 속보 카드의 지난번 '화면 폭:높이'
function immBlocks(sel: ImmKey): void {
  const cur = brief!, before = (r: Brief[]) => r.filter((b) => b.date !== cur.date);
  const box = h("div", { class: sel === "news" ? "imm" : "imm stack" });
  main.append(box);
  const add = (...els: (Node | null)[]) => box.append(...els.filter((x): x is Node => !!x));
  if (sel === "news") {
    // 기사 목록이 먼저, 그 아래에 앞으로 시행되는 규정과 결정 예상일. 기사로 이어지는 알림은 그 카드에 '🚨 알림'으로 붙어 있어 여기서는 뺀다
    const urls = new Set((cur.sections.nz_immigration?.items ?? []).flatMap((it) => it.sources.map((x) => x.url)));
    // 맨 위는 이민 속보(낮 시간 30분마다 확인한 새 글). 지난번 카드 높이만큼 자리를 미리 잡아 아래 기사가 밀리지 않게 한다
    const live = lazy(async () => {
      try {
        const [d, m] = await Promise.all([getJSON<import("./immlive").ImmLive>("./data/imm-live.json"), import("./immlive")]), card = m.immLiveCard(h, d);
        requestAnimationFrame(() => { if (!card.isConnected) return; live.classList.remove("iv-slot"); live.style.minHeight = ""; try { localStorage.setItem(IV_H, `${innerWidth}:${card.offsetHeight}`); } catch { /* 저장이 막힌 브라우저 */ } });
        return [card];
      } catch (e) { live.classList.remove("iv-slot"); live.style.minHeight = ""; throw e; }
    });
    live.classList.add("iv-slot");
    try { const [w, px] = (localStorage.getItem(IV_H) || "").split(":").map(Number); if (w === innerWidth && px > 300) live.style.minHeight = `${Math.min(px, 1600)}px`; } catch { /* 저장이 막힌 브라우저 */ }
    add(live, alertBanner((cur.meta?.alerts ?? []).filter((x) => !urls.has(x.url))), overview(["nz_immigration"]), followSection(), sectionBlock("nz_immigration", false),
      h("div", { class: "cols" }, loadRules(), decisions()));
  } else if (sel === "mine") {
    // 비자 만료·신청 시점 + 이민 단계 트래커 (최근 2주 브리핑을 받으면 관련 소식까지 채운다)
    const slot = h("div", {}, trackerCard(h, cur, recent && before(recent), openSettings));
    add(h("div", { class: "cols" }, visaCard(h, openSettings), slot));
    if (!recent) void recentBriefs().then((r) => { if (slot.isConnected) slot.replaceChildren(trackerCard(h, cur, before(r), openSettings)); }).catch(() => undefined);
  } else if (sel === "times") {
    add(decisions(), processingBoard());
  } else if (sel === "paths") {
    // 🧭 영주권 경로 비교(SMC 6점·그린리스트 1·2단계): 처리 기간 막대·추이·흐름·규정 체크·변경 이력
    add(lazy(async () => {
      const [d, hist, m] = await Promise.all([getJSON<import("./pathways").Pathways>("./data/pathways.json"),
        getJSON<Record<string, { date: string; p50: string; p90: string }[]>>("./data/processing-history.json").catch(() => null), import("./pathways")]);
      return [m.pathwaysCard(h, d, hist)];
    }));
    // 숙련 이민(SMC) 한눈에: INZ 공식 원문 요건·임금 기준·점수표·변경 기록 (매일 아침 확인)
    add(lazy(async () => {
      const [d, m] = await Promise.all([getJSON<import("./smc").SmcData>("./data/smc.json"), import("./smc")]);
      return [m.smcCard(h, d, cur.extras?.processing_times as never)];
    }));
  } else if (sel === "rules") {
    add(loadRules());
    // 이번 주 규정 변화 요약 · INZ 규정 변경 이력: 공식 페이지 숫자·문장을 매일 어제와 비교해 '이전 → 이후'로 누적
    add(lazy(async () => { const [w, pol] = await Promise.all([loadWeekly(), loadPolicy()]); return [weeklyCard(h, "imm", w as never, pol[1] as never)]; }));
    add(lazy(async () => { const [d, m] = await Promise.all([getJSON<import("./inzlog").InzLog>("./data/inz-changes.json"), import("./inzlog")]); return [m.inzLogCard(h, d)]; }));
  } else {
    // 이번 주 이민 숫자(최근 7일 기사 속 수치 + 처리 기간 변화) · 이민자·유학생 추이(Stats NZ·ENZ) · 정당 이민 정책 추적
    add(lazy(async () => {
      const [r, w] = await Promise.all([recentBriefs().catch(() => [] as Brief[]), loadWeekly()]);
      return [immNumbersCard(h, [cur, ...before(r)], ((w as { processing?: unknown[] } | null)?.processing ?? []) as never)];
    }));
    add(lazy(async () => { const [d, pol, m] = await Promise.all([getJSON<import("./migration").MigData>("./data/migration.json"), loadPolicy(), import("./migration")]); return [m.migrationCard(h, d, pol[0]?.timeline)]; }));
    add(lazy(async () => { const [[d, n], m] = await Promise.all([loadPolicy(), import("./policy")]); return [d ? m.policyPanel(h, d, n) : null]; }));
  }
}
/** '누적 변경 이력 보기' 링크(알림·SMC 카드)는 규정 변경 칸을 열고 그 자리로 간다 */
function openInzHistory(): void {
  chipState.imm = "rules";
  selectTab("imm");
  let n = 0;
  const go = () => { const el = document.getElementById("inz-history"); if (el) el.scrollIntoView(); else if (n++ < 40) setTimeout(go, 100); };
  go();
}

function fmtDateShort(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("ko-KR", { month: "numeric", day: "numeric" });
}

let policyCache: Promise<[PolicyData | null, PolicyNews | null]> | null = null;
function loadPolicy(): Promise<[PolicyData | null, PolicyNews | null]> {
  policyCache ??= Promise.all([getJSON<PolicyData>("./data/policy.json").catch(() => null), getJSON<PolicyNews>("./data/policy-news.json").catch(() => null)]);
  return policyCache;
}

// 이민 레이더 전광판: 비자별 처리 기간 (공식 페이지 기준, 매일 아침 갱신)
function processingBoard(): HTMLElement | null {
  const pt = brief?.extras?.processing_times;
  if (!pt || !pt.items?.length) return null;
  const tile = (it: ProcessingItem) => {
    const has = !!(it.p90 || it.p50);
    const pct = it.pct ?? 90;
    const sub = !has ? "공식 페이지에서 확인" : it.p50 && it.p90 ? `절반은 ${it.p50} 이내` : it.sub || "";
    const t = h("li", { class: `tile${has ? "" : " tile-missing"}`, "data-key": it.key },
      h("span", { class: "tile-group" }, it.group),
      h("span", { class: "tile-name" }, it.name),
      h("span", { class: "tile-pct" }, has ? `${pct}% 처리` : ""),
      h("span", { class: "tile-value", "aria-label": has ? `${pct}% 처리 ${it.p90 || it.p50}` : "확인 불가" }, has ? it.p90 || it.p50 : "—"),
      h("span", { class: "tile-sub" }, sub),
    );
    const tr = it.trend;
    if (tr && has) {
      const d = tr.delta_days;
      const cls = d > 0 ? "up" : d < 0 ? "down" : "flat";
      const label = d === 0 ? "지난주와 같음" : `${d > 0 ? "▲" : "▼"} ${Math.abs(d)}일 ${d > 0 ? "늘어남" : "줄어듦"}`;
      t.append(h("span", { class: `tile-trend ${cls}`, title: `${fmtDateShort(tr.since)} ${tr.prev_p90} → ${it.p90}` }, label));
    }
    const foot = h("span", { class: "tile-foot" });
    if (it.status === "stale" && it.as_of) foot.append(h("span", { class: "stale" }, `${it.as_of.slice(5).replace("-", "/")} 기준`));
    foot.append(h("a", { href: safeUrl(it.url), target: "_blank", rel: "noopener noreferrer" }, "출처 ↗"));
    t.append(foot);
    if (it.note) t.title = it.note;
    return t;
  };
  const board = h("section", { class: "board", "aria-labelledby": "board-title" },
    h("div", { class: "board-head" },
      h("h2", { id: "board-title" }, "⏱ 비자 처리 기간 전광판"),
      h("span", { class: "board-meta" }, `INZ·DIA 공식 안내 · ${fmtDateShort(pt.updated_at)} 확인`)),
    h("ul", { class: "tiles" }, ...pt.items.map(tile)),
    h("p", { class: "board-note" }, "‘80% 처리’는 신청의 80%가 결정된 기간이에요(INZ 기준, 근무일 계산). 서류 상태에 따라 달라질 수 있으니 신청 전 공식 페이지를 꼭 확인하세요."),
  );
  // 비자별 처리 기간 추이 (기록이 3일 이상 쌓인 것만)
  void getJSON<Record<string, { date: string; p50: string; p90: string }[]>>("./data/processing-history.json").then(async (hist) => {
    const { sparkline } = await import("./home");
    const { procDays } = await import("./tracker");
    for (const li of board.querySelectorAll<HTMLElement>("li.tile[data-key]")) {
      const rows = hist[li.dataset.key ?? ""] ?? [];
      const vals = rows.map((r) => procDays(r.p90 || r.p50)).filter((v): v is number => v != null);
      if (vals.length < 3) continue;
      const first = li.querySelector(".tile-sub");
      const wrap = h("span", { class: "tile-spark" }, sparkline(vals, { w: 110, h: 28, label: `처리 기간 ${vals.length}일 추이` }), h("small", {}, `${vals.length}일 추이`));
      first?.after(wrap);
    }
  }).catch(() => undefined);
  return board;
}

// 이민 알림 가운데 오늘 기사와 이어지지 않는 것 (처리 기간 급변·SMC/INZ 규정 변경)
function alertBanner(alerts: Alert[]): HTMLElement | null {
  if (!alerts.length) return null;
  // 2건만 먼저 보이고 나머지는 '더 보기'
  const item = (a: Alert) => h("li", {},
    h("span", { class: "alert-kind" }, a.kind === "processing" ? "처리 기간" : a.kind === "smc" ? "SMC 규정" : a.kind === "inz" ? "INZ 규정" : "중요 뉴스"),
    a.url ? h("a", { href: safeUrl(a.url), target: "_blank", rel: "noopener noreferrer" }, a.text) : a.text,
    a.ai ? h("span", { class: "alert-ai" }, "AI 요약") : null,
    alertPoints(h, a),
    a.kind === "inz" ? h("a", { class: "alert-hist", href: "#inz-history" }, "누적 변경 이력 보기") : null);
  const ul = h("ul", {}, ...alerts.slice(0, 2).map(item));
  let more: HTMLElement | null = null;
  if (alerts.length > 2) {
    more = h("button", { type: "button", class: "alert-more" }, `${alerts.length - 2}건 더 보기`);
    more.addEventListener("click", () => { alerts.slice(2).forEach((a) => ul.append(item(a))); more!.remove(); });
  }
  return h("section", { class: "alerts", role: "status", "aria-label": "이민 알림" },
    h("h2", {}, `🚨 오늘의 이민 알림 ${alerts.length}건`),
    ul, ...(more ? [more] : []));
}

// 뉴질랜드 경제 칩: 뉴질랜드·한국·미국 기준금리 비교표
function ratesBoard(): HTMLElement | null {
  const pr = brief?.extras?.policy_rates;
  if (!pr || !Object.keys(pr.rates).length) return null;
  const pct = (v: number) => `${v.toFixed(2)}%`;
  const diff = (a: number, b: number) => {
    const bp = Math.round((a - b) * 100);
    return bp === 0 ? h("span", { class: "vs flat" }, "변동 없음") : h("span", { class: `vs ${bp > 0 ? "up" : "down"}` }, `${bp > 0 ? "▲" : "▼"}${Math.abs(bp)}bp`);
  };
  const order: ("NZ" | "KR" | "US")[] = ["NZ", "KR", "US"];
  const flag = { NZ: "🇳🇿", KR: "🇰🇷", US: "🇺🇸" };
  const rows = order.filter((c) => pr.rates[c]).map((c) => {
    const r = pr.rates[c]!;
    const now = r.range ? `${pct(r.range[0])}~${pct(r.range[1])}` : pct(r.value);
    return h("tr", {},
      h("th", { scope: "row" }, `${flag[c]} ${r.name}`, h("small", { class: "rate-label" }, r.label)),
      h("td", {}, h("strong", {}, now), r.stale ? h("small", { class: "rate-date" }, `지난 값 ${fmtDateShort(r.as_of)}`) : null),
      h("td", {}, r.changed_on && r.previous != null ? h("span", {}, diff(r.value, r.previous), h("small", { class: "rate-date" }, fmtDateShort(r.changed_on))) : "—"),
      h("td", {}, r.year_ago != null ? h("span", {}, pct(r.year_ago), " ", diff(r.value, r.year_ago)) : "—"));
  });
  const nz = pr.rates.NZ, kr = pr.rates.KR, us = pr.rates.US;
  const gaps = [nz && kr ? `뉴질랜드-한국 ${Math.round((nz.value - kr.value) * 100)}bp` : "", nz && us ? `뉴질랜드-미국 ${Math.round((nz.value - us.value) * 100)}bp` : ""].filter(Boolean);
  const asOf = [...new Set(order.filter((c) => pr.rates[c]).map((c) => fmtDateShort(pr.rates[c]!.as_of)))].join("·");
  return h("section", { class: "hood-card rates", "aria-labelledby": "rates-title" },
    h("h2", { id: "rates-title" }, "🏦 기준금리 비교"),
    h("div", { class: "table-wrap" }, h("table", { class: "hood-table" },
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "국가"), h("th", { scope: "col" }, "현재"), h("th", { scope: "col" }, "최근 변경"), h("th", { scope: "col" }, "1년 전"))),
      h("tbody", {}, ...rows))),
    h("p", { class: "board-note" },
      gaps.length ? `금리 차: ${gaps.join(" · ")}. ` : "",
      `${asOf} 기준 (BIS 중앙은행 정책금리, 미국은 FRED 목표 범위). BIS 자료는 1주 정도 늦게 반영되니 최근 결정은 뉴스를 함께 보세요.`));
}

// 오클랜드 정착 비용판: 렌트 중간값·유가 (정부 공개 데이터)
function costBoard(): HTMLElement | null {
  const c = brief?.extras?.living_costs;
  if (!c || (!c.rent && !c.fuel)) return null;
  const fx = (viewingLatest && live?.fx) || brief!.extras.nzd_krw;
  const won = (nzd: number) => (fx ? `≈ ${Math.round((nzd * fx) / 10000).toLocaleString("ko-KR")}만 원` : "");
  const rows: HTMLElement[] = [];
  const r = c.rent;
  if (r) {
    const yoy = r.yoy_pct != null ? `작년 같은 달보다 ${r.yoy_pct > 0 ? "+" : ""}${r.yoy_pct}%` : "";
    rows.push(h("li", { class: "cost" },
      h("span", { class: "cost-name" }, `🏠 주간 렌트 중간값 (${Number(r.month.slice(5))}월 신규 계약)`),
      h("span", { class: "cost-value" }, `$${r.median.toLocaleString("en-NZ")}`, h("small", {}, " /주")),
      h("span", { class: "cost-sub" }, [won(r.median * 52 / 12) && `한 달 ${won(r.median * 52 / 12)}`, r.lower && r.upper ? `대부분 $${r.lower}~$${r.upper}` : "", yoy].filter(Boolean).join(" · ")),
      h("a", { class: "cost-src", href: safeUrl(r.url), target: "_blank", rel: "noopener noreferrer" }, "Tenancy Services ↗")));
  }
  const f = c.fuel;
  const fuel = (label: string, p?: FuelPrice) => {
    if (!p) return null;
    const w = p.wow_cents;
    const chg = w == null ? "" : w === 0 ? "지난주와 같음" : `지난주보다 ${w > 0 ? "▲" : "▼"}${Math.abs(w)}c`;
    return h("li", { class: "cost" },
      h("span", { class: "cost-name" }, label),
      h("span", { class: "cost-value" }, `$${p.nzd_per_l.toFixed(2)}`, h("small", {}, " /L")),
      h("span", { class: "cost-sub" }, [won(p.nzd_per_l * 50) && `50L ${won(p.nzd_per_l * 50)}`, chg].filter(Boolean).join(" · ")),
      h("a", { class: "cost-src", href: safeUrl(f!.url), target: "_blank", rel: "noopener noreferrer" }, `MBIE ${fmtDateShort(p.date)} ↗`));
  };
  if (f) {
    for (const el of [fuel("⛽ 휘발유 91", f.petrol91), fuel("🚚 경유", f.diesel)]) if (el) rows.push(el);
  }
  return h("section", { class: "costs", "aria-labelledby": "costs-title" },
    h("div", { class: "board-head" },
      h("h2", { id: "costs-title" }, "💰 오클랜드 생활비 지표"),
      h("span", { class: "board-meta" }, `${fmtDateShort(c.updated_at)} 확인`)),
    h("ul", { class: "cost-list" }, ...rows),
    h("p", { class: "board-note" }, "렌트는 그 달 새로 맺은 임대차의 보증금 신고 기준(오클랜드 전체), 유가는 전국 평균 주유소 게시 가격이에요. 원화는 현재 환율로 어림한 값입니다."));
}

// 오클랜드 주제별 안내: 새 소식이 없는 날에도 바로 쓸 수 있는 공식 창구
type Guide = { title: string; links: { label: string; desc: string; url: string }[] };
const GUIDES: Partial<Record<SectionKey, Guide>> = {
  akl_health: { title: "🏥 의료 이용 안내", links: [
    { label: "응급 111", desc: "생명이 위급할 때 (구급차)", url: "tel:111" },
    { label: "Healthline 0800 611 116", desc: "24시간 무료 전화 상담 · 통역 요청 가능", url: "tel:0800611116" },
    { label: "Healthpoint", desc: "GP·야간/주말 진료소(A&M)·약국 찾기, 신규 환자 등록 가능 여부", url: "https://www.healthpoint.co.nz/" },
    { label: "🇰🇷 한인 GP 목록 (한인.nz)", desc: "아래 지도의 원본 목록 — 지역별 한인 GP·등록 가능 여부", url: "https://hanin.nz/korean-gp" },
    { label: "Health NZ", desc: "공공의료 이용 자격(eligibility)은 비자 종류에 따라 달라요 — 사이트에서 'eligibility' 검색", url: "https://www.healthnz.govt.nz/" },
  ] },
  akl_education: { title: "🎒 초등학교 안내", links: [
    { label: "학교 찾기·학군(zone)", desc: "주소로 학군 학교와 학교 정보 확인 (Education Counts)", url: "https://www.educationcounts.govt.nz/find-school" },
    { label: "ERO 학교 평가 보고서", desc: "학교별 교육평가원 보고서", url: "https://ero.govt.nz/" },
  ] },
  akl_safety: { title: "🚓 치안 안내", links: [
    { label: "응급 111", desc: "범죄 진행 중·위험할 때", url: "tel:111" },
    { label: "비응급 신고 105", desc: "이미 지난 도난·피해 신고 (온라인 신고는 경찰 홈페이지)", url: "tel:105" },
    { label: "NZ Police", desc: "지역 경찰서·온라인 신고", url: "https://www.police.govt.nz/" },
    { label: "동네별 범죄 통계", desc: "경찰 공개 데이터 policedata.nz", url: "https://www.police.govt.nz/about-us/publications-statistics/data-and-statistics/policedatanz" },
  ] },
  akl_property: { title: "🏠 부동산 확인 도구", links: [
    { label: "동네별 시세 렌트", desc: "지역·집 크기별 렌트 (Tenancy Services)", url: "https://www.tenancy.govt.nz/rent-bond-and-bills/market-rent/" },
    { label: "QV 집값 지수", desc: "오클랜드·지역별 주택 가치 추세", url: "https://www.qv.co.nz/price-index/" },
    { label: "GeoMaps", desc: "주소별 침수 위험·용도지역(Unitary Plan) 확인", url: "https://geomapspublic.aucklandcouncil.govt.nz/viewer/index.html" },
  ] },
};

function topicGuide(sel: ChipKey): HTMLElement | null {
  const g = GUIDES[sel as SectionKey];
  if (!g) return null;
  const empty = !(brief?.sections[sel as SectionKey]?.items.length);
  return h("details", { class: "guide", ...(empty ? { open: "" } : {}) },
    h("summary", {}, g.title),
    h("ul", {}, ...g.links.map((l) => h("li", {},
      h("a", { href: l.url.startsWith("tel:") ? l.url : safeUrl(l.url), ...(l.url.startsWith("tel:") ? {} : { target: "_blank", rel: "noopener noreferrer" }) }, l.label),
      h("span", { class: "guide-desc" }, l.desc)))));
}

// 지난 14일치: 홈·이민 탭은 제목·중요도만 든 가벼운 파일(recent.json) 하나로 충분하다. 추이(환율·휘발유) 31일치도 여기 들어 있다
let recent: Brief[] | null = null;
let series: Record<string, [string, number][]> = {};
let recentLoad: Promise<Brief[]> | null = null;
function recentBriefs(): Promise<Brief[]> {
  return (recentLoad ??= getJSON<{ briefs: Brief[]; series?: typeof series }>("./data/recent.json").then((r) => {
    series = r.series ?? {};
    for (const b of r.briefs) for (const sec of Object.values(b.sections)) for (const it of sec.items) { it.summary_ko ??= []; it.tags ??= []; }
    return r.briefs;
  }).catch(fullBriefs).then((r) => (recent = r)).catch((e: unknown) => { recentLoad = null; throw e; }));
}
/** 요약까지 든 14일치 (내 동네처럼 본문에서 이름을 찾을 때만) */
let fullLoad: Promise<Brief[]> | null = null;
function fullBriefs(): Promise<Brief[]> {
  return (fullLoad ??= loadIndex().then((dates) => Promise.all(dates.slice(0, 14).map((d) => getJSON<Brief>(`./data/${d}.json`).catch(() => null)))).then((got) => got.filter((b): b is Brief => !!b)));
}

const extLink = (url: string, label: string) => h("a", { href: safeUrl(url), target: "_blank", rel: "noopener noreferrer" }, label);

/** 안보 화면: 세계 군사 긴장도(지도·원인·체크리스트) + 각국 비상 대비 지침·뉴스 (따로 받는 파일이라 늦게 채움) */
function securityBlocks(): HTMLElement[] {
  const slot = h("div", {}, h("p", { class: "muted" }, "세계 군사 긴장도를 불러오는 중…"));
  void loadTension().then((t) => {
    if (!slot.isConnected) return;
    slot.replaceChildren(t ? worldView(h, t, briefItemsForTension()) : h("p", { class: "muted" }, "아직 긴장도 자료가 없어요. 매일 새벽에 GDELT 뉴스 데이터로 갱신됩니다."));
  });
  const pslot = h("div", {});
  void Promise.all([loadGuides(), loadPrepNews()]).then(([g, n]) => { if (g && pslot.isConnected) pslot.replaceChildren(prepGuidesCard(h, g, n)); });
  return [slot, pslot];
}

/** 안보 탭에서 지역과 관련된 오늘 브리핑 기사를 찾을 때 쓸 목록 (한국어 제목·요약·원제목을 한 덩어리 글로) */
function briefItemsForTension(): { label: string; title: string; text: string; url: string }[] {
  if (!brief) return [];
  const out: { label: string; title: string; text: string; url: string }[] = [];
  for (const [key, sec] of Object.entries(brief.sections) as [SectionKey, Section][]) {
    if (key === "nz_national" || key === "nz_auckland") continue;
    const region = (key === "kr_world" || key === "kr_tech") ? "세계" : key.startsWith("kr_") ? "한국" : key.startsWith("akl_") ? "오클랜드" : ["nz_immigration"].includes(key) ? "이민" : "뉴질랜드";
    for (const it of sec.items ?? []) {
      const url = it.sources?.[0]?.url;
      if (url) out.push({ label: `${region} ${sec.label}`.replace(/^이민 이민 레이더$/, "이민 레이더"), title: it.title_ko, text: [it.title_ko, ...(it.summary_ko ?? []), it.original_title ?? "", ...(it.tags ?? [])].join(" "), url });
    }
  }
  return out;
}

async function renderLeisure(): Promise<void> {
  const holder = h("div", { "aria-busy": "true" }, h("p", { class: "muted" }, "레저 정보를 불러오는 중…"));
  main.append(holder);
  const [gp, mod] = await Promise.all([loadGP(), import("./leisure")]);
  if (settings.tab !== "leisure" || !holder.isConnected) return;
  const fx = (viewingLatest && live?.fx) || brief?.extras.nzd_krw;
  const view = await mod.leisureView(h, { suburbs: watch.suburbs, gp, fx, link: extLink, week: brief?.extras.auckland_weather?.days, compact: true });
  if (settings.tab !== "leisure" || !holder.isConnected) return;
  holder.replaceChildren(view);
  holder.removeAttribute("aria-busy");
}

// 📍 내 동네: 최근 2주 브리핑에서 관심 동네·학교가 나온 기사를 모으고, 동네별 렌트·집값과 함께 보여준다
async function renderHood(): Promise<void> {
  const holder = h("div", { "aria-busy": "true" }, h("p", { class: "muted" }, "내 동네 정보를 불러오는 중…"));
  main.append(holder);
  const names = [...watch.suburbs, ...watch.schools];
  const [areas, briefs, gp, inc] = await Promise.all([loadAreas(), names.length ? fullBriefs() : Promise.resolve([] as Brief[]), loadGP(), loadIncidents()]);
  if (chipState.akl !== "hood" || settings.tab !== "akl" || !holder.isConnected) return;
  const hits: Hit[] = names.length ? findHits(briefs, names) : [];
  const fx = (viewingLatest && live?.fx) || brief?.extras.nzd_krw;
  const showGPMap = () => {
    chipState.akl = "akl_health";
    renderMain();
    window.scrollTo({ top: 0 });
  };
  holder.replaceChildren(
    compareCard(h, { watch: watch.suburbs, areas: areas as never, incidents: inc?.incidents ?? [], coords: gp?.suburbs ?? {}, link: extLink }),
    neighbourhoodView(h, watch, areas, hits, fx, extLink, openSettings, gp, showGPMap));
  holder.removeAttribute("aria-busy");
}

function renderAll(): void {
  renderHeader();
  renderTabs();
  renderMain();
}

// ── 날짜 선택 / 검색 / 설정 ───────────────────────────────
async function initDates(): Promise<void> {
  const select = $<HTMLSelectElement>("date-select");
  const dates = await loadIndex();
  const options = dates.length ? dates : brief ? [brief.date] : [];
  select.replaceChildren(...options.map((d, i) => h("option", { value: d }, i === 0 ? `${fmtDateLabel(d)} (최신)` : fmtDateLabel(d))));
  if (brief) select.value = brief.date;
  select.disabled = options.length < 2;
  select.addEventListener("change", () => {
    const latest = options[0];
    void loadBrief(select.value === latest ? undefined : select.value);
  });
}

function initSearch(): void {
  const input = $<HTMLInputElement>("search");
  let t: number | undefined;
  input.addEventListener("input", () => {
    clearTimeout(t);
    t = window.setTimeout(() => {
      query = input.value.trim();
      renderMain();
    }, 150);
  });
}

function openSettings(): void {
  $("settings-btn").click();
}

function initSettings(): void {
  const dialog = $<HTMLDialogElement>("settings");
  const politics = $<HTMLInputElement>("opt-politics");
  $("settings-btn").addEventListener("click", () => {
    void loadAreas().then((a) => renderWatchEditor(h, $("watch-editor"), Object.keys(a?.suburbs ?? {}), () => {
      watch = loadWatch();
      renderMain();
    }));
    renderEditor(h, $("visa-editor"), () => {
      renderHeader();
      if (settings.tab === "imm") renderMain();
    });
    politics.checked = settings.showPolitics;
    $<HTMLInputElement>("opt-english").value = englishUrl();
    dialog.querySelectorAll<HTMLInputElement>('input[name="font"]').forEach((r) => (r.checked = Number(r.value) === settings.fontScale));
    dialog.querySelectorAll<HTMLInputElement>('input[name="theme"]').forEach((r) => (r.checked = r.value === settings.theme));
    dialog.showModal();
  });
  const eng = $<HTMLInputElement>("opt-english");
  eng.addEventListener("change", () => {
    const ok = setEnglishUrl(eng.value);
    $("opt-english-msg").textContent = ok ? (eng.value.trim() ? "저장했어요. 모든 기사에 적용돼요." : "주소를 지웠어요.") : "https:// 로 시작하는 주소를 넣어 주세요";
  });
  politics.addEventListener("change", () => {
    settings.showPolitics = politics.checked;
    saveSettings(settings);
    renderMain();
  });
  dialog.addEventListener("change", (e) => {
    const t = e.target as HTMLInputElement;
    if (t.name === "font") settings.fontScale = Number(t.value);
    if (t.name === "theme") settings.theme = t.value as Settings["theme"];
    saveSettings(settings);
    applySettings(settings);
  });
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close(); // 바깥 클릭으로 닫기
  });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applySettings(settings));

  const ua = navigator.userAgent;
  const standalone = window.matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone;
  const hint = $<HTMLParagraphElement>("install-hint");
  if (!standalone) {
    hint.textContent = /iPhone|iPad|iPod/.test(ua)
      ? "홈 화면에 추가: Safari 공유 버튼 → ‘홈 화면에 추가’"
      : "홈 화면에 추가: 브라우저 메뉴 → ‘앱 설치’ 또는 ‘홈 화면에 추가’";
  }
}

// 검색: 돋보기를 누르면 제목 자리에 검색창이 열린다. 다시 누르면(✕) 검색을 닫고 원래 화면으로
function searchMode(on: boolean): void {
  const btn = $("search-btn");
  $("top").classList.toggle("searching", on);
  btn.setAttribute("aria-expanded", String(on));
  btn.setAttribute("aria-label", on ? "검색 닫기" : "검색 열기");
  btn.replaceChildren(icon(on ? "close" : "find"));
}
function closeSearch(): void {
  const inp = $<HTMLInputElement>("search");
  if (!query && !inp.value && !$("top").classList.contains("searching")) return;
  query = "";
  inp.value = "";
  searchMode(false);
}
function initSearchToggle(): void {
  const btn = $("search-btn"), inp = $<HTMLInputElement>("search");
  btn.addEventListener("pointerdown", (e) => e.preventDefault());   // 입력 칸의 blur 가 먼저 닫아 버려 다시 열리는 것을 막음
  btn.addEventListener("click", () => {
    if ($("top").classList.contains("searching")) { closeSearch(); renderMain(); }
    else { searchMode(true); inp.focus(); }
  });
  inp.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeSearch(); renderMain(); btn.focus(); } });
  inp.addEventListener("blur", () => { if (!inp.value) searchMode(false); });
  if (inp.value) searchMode(true);
}

// 기사 카드 보기 방식(간단히/자세히) — 보기 설정 안
function initCardMode(): void {
  document.querySelectorAll<HTMLInputElement>('input[name="cardmode"]').forEach((r) => {
    r.checked = r.value === cardMode;
    r.addEventListener("change", () => {
      if (!r.checked) return;
      cardMode = r.value === "full" ? "full" : "compact";
      try { localStorage.setItem(CARD_MODE_KEY, cardMode); } catch { /* 무시 */ }
      renderMain();
    });
  });
}

// 데이터 상태: 푸터의 접이식 패널 (열 때 status.json 을 읽는다)
function initStatus(): void {
  const foot = document.querySelector("footer.foot");
  if (!foot) return;
  const host = h("div", { class: "status-host" });
  const det = h("details", { class: "data-status" }, h("summary", {}, "🩺 데이터 상태 (브리핑·피드·AI·갱신 시각)"), host);
  let loaded = false;
  det.addEventListener("toggle", () => {
    if (det.open && !loaded) { loaded = true; host.append(h("p", { class: "muted" }, "불러오는 중…")); void statusPanel(h, host); }
  });
  foot.prepend(det);
}

function initOffline(): void {
  const banner = $<HTMLDivElement>("offline");
  const update = () => (banner.hidden = navigator.onLine);
  window.addEventListener("online", update);
  window.addEventListener("offline", update);
  update();
}

async function init(): Promise<void> {
  applySettings(settings);
  if (importFromHash()) {
    settings.tab = "imm"; // 설정 링크로 들어오면 비자 일정을 바로 보여줌
    chipState.imm = "mine";
    saveSettings(settings);
  }
  if (importWatchFromHash()) {
    settings.tab = "akl"; // 관심 동네 링크로 들어오면 내 동네를 바로 보여줌
    saveSettings(settings);
    chipState.akl = "hood";
    watch = loadWatch();
  }
  { // 다른 앱(My Hub 알림 등)에서 탭을 바로 여는 링크: #tab=imm
    const m = location.hash.match(/^#tab=([a-z]+)$/);
    if (m && TABS.some((t) => t.id === m[1])) {
      settings.tab = m[1];
      saveSettings(settings);
      history.replaceState(null, "", location.pathname + location.search);
    }
  }
  document.addEventListener("click", (e) => {
    if ((e.target as Element).closest?.('a[href="#inz-history"]')) { e.preventDefault(); openInzHistory(); }
  });
  initSearch();
  initSettings();
  initOffline();
  initCardMode();
  initSearchToggle();
  initStatus();
  await loadBrief();
  await initDates();
  document.addEventListener("visibilitychange", autoRefreshLive);
  window.addEventListener("online", autoRefreshLive);
  window.setInterval(autoRefreshLive, AUTO_REFRESH_MS); // 탭을 열어 둔 채로 있어도 1분마다 갱신 (숨겨진 탭은 건너뜀)
  if ("serviceWorker" in navigator && import.meta.env.PROD) {
    navigator.serviceWorker.register("./sw.js").catch(() => undefined);
  }
}

void init();
