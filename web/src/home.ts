// 홈 화면: 오늘 핵심 3 · 내게 영향 큰 소식 · 탭별 새 소식 · 추이 그래프 · 최근 7일 정리 · 저장한 기사. AI 없음 (이미 만들어진 브리핑·데이터 파일만 읽는다).
import { costsCard, numbersCard, pairs, pairsCard, quickRead, safetyCard, threadsCard, topicsHeat, weatherCard, monthlyCard, UV, type LiveWx, type Monthly, type Topics, type WeekThread } from "./home-extra";
import { closeSavedView, localSaved, moveLocalToCode, openSavedByCode, removeSavedByCode, savedViewing } from "./saved";
import { calendarCard, loadCalendar, seasonGuides } from "./calendar";
import { canListen, loadPodAudio, startAudio, startListening, type PodAudio, type Track } from "./listen";
import { loadTension, tensionHomeCard } from "./tension";
import { loadGuides } from "./prep";
import { coreCard, foldRow, goodBad, pickTop, seriesDelta, sinceCard, todayMap, todoCard } from "./today";
import { procDays } from "./tracker";
import type { Brief, Item, SectionKey } from "./types";
import { md, sourceName } from "./ui";

type H = <K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Record<string, string>, ...children: (Node | string | null | undefined)[]) => HTMLElementTagNameMap[K];

export interface HomeCtx {
  brief: Brief;
  recent: Brief[] | null;
  tabs: { id: string; icon: string; label: string; sections: SectionKey[] }[];
  sections: (tab: { id: string; icon: string; label: string; sections: SectionKey[] }) => SectionKey[];
  fresh: (it: Item) => boolean;
  hidden: (it: Item, key: SectionKey) => boolean;
  goTab: (id: string) => void;
  goSecurity?: () => void;   // 세계 탭 › 🛡 안보 칩으로
  goSafety: () => void;
  suburbs: string[];
  rerender: () => void;
  /** 최신 브리핑을 볼 때만: 실시간 날씨(지금 자외선·시간대별 자외선) */
  liveWx?: () => LiveWx | null;
  /** 한 달 추이 (recent.json): 환율·휘발유 [[날짜, 값], …] 오래된 순 */
  series: Record<string, [string, number][]>;
  /** 지난번에 본 브리핑 날짜 (최신 브리핑을 볼 때만, 처음 쓰는 기기면 null) */
  since: string | null;
  latest: boolean;
  /** 팔로우한 이슈 (오늘 관련 기사가 있으면 펼쳐 둠) */
  follow?: HTMLElement | null;
}

const safe = (u: string) => (/^https?:\/\//i.test(u) ? u : "#");
const NS = "http://www.w3.org/2000/svg";

/** 작은 추이 선 그래프 (SVG). values 는 오래된 순. 마지막 점을 강조한다. */
export function sparkline(values: number[], opts: { w?: number; h?: number; label: string }): SVGElement {
  const w = opts.w ?? 120, hh = opts.h ?? 34, pad = 3;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${w} ${hh}`);
  svg.setAttribute("class", "spark");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", opts.label);
  if (values.length < 2) return svg;
  const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const pts = values.map((v, i) => [pad + (i / (values.length - 1)) * (w - pad * 2), hh - pad - ((v - min) / span) * (hh - pad * 2)] as const);
  const path = document.createElementNS(NS, "polyline");
  path.setAttribute("points", pts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" "));
  path.setAttribute("class", "spark-line");
  svg.append(path);
  const last = pts[pts.length - 1];
  const dot = document.createElementNS(NS, "circle");
  dot.setAttribute("cx", last[0].toFixed(1));
  dot.setAttribute("cy", last[1].toFixed(1));
  dot.setAttribute("r", "2.6");
  dot.setAttribute("class", "spark-dot");
  svg.append(dot);
  return svg;
}

async function getJSON<T>(p: string): Promise<T | null> {
  try {
    const r = await fetch(p, { cache: "no-cache" });
    return r.ok ? ((await r.json()) as T) : null;
  } catch {
    return null;
  }
}

const sectionLabel = (b: Brief, key: SectionKey) => {
  const l = b.sections[key]?.label ?? "";
  return (key === "kr_world" || key === "kr_tech") ? `세계 ${l}` : key.startsWith("kr_") ? `한국 ${l}` : key.startsWith("akl_") ? `오클랜드 ${l}` : ["nz_auckland", "nz_immigration"].includes(key) ? l : `뉴질랜드 ${l}`;
};

type Row = { it: Item; key: SectionKey; tab: string };
const ORD = ["첫 번째", "두 번째", "세 번째"];
/** 듣는 브리핑 재생 목록: 인사·날씨·환율 → 이민 알림 → 오늘 핵심 3 → 내게 영향 큰 소식 → 탭 순서대로 탭별 브리핑 */
/** 팟캐스트 재생 목록: 대본(brief.podcast)이 있으면 그대로, 없으면(옛 브리핑) 오클랜드·뉴질랜드 기사 요약으로 */
const HANGUL = /[가-힣]/;
const isEN = (): boolean => !!(window as unknown as { I18N?: { en?: boolean } }).I18N?.en;
/** 영어 화면용 5분 듣기: 영어 대본이 아직 없으면 기사 영어판(없으면 영어 원제목)으로만 만든다 — 한국어 문장은 넣지 않음 */
function podcastTracksEn(brief: Brief): Track[] {
  const lv: Record<string, number> = { high: 3, medium: 2, low: 1, none: 0 };
  const en = (it: Item) => { const t = !HANGUL.test(it.title_ko || "") ? it.title_ko : (it.original_title && !HANGUL.test(it.original_title) ? it.original_title : "");
    const sum = ((it as Item & { summary_en?: string[] }).summary_en || (it.summary_ko || []).filter((x) => !HANGUL.test(x))).slice(0, 2);
    return t ? { t, sum } : null; };
  const pick = (pre: string) => Object.entries(brief.sections).filter(([k]) => k.startsWith(pre) && k !== "nz_immigration" && k !== "nz_national" && k !== "nz_auckland")
    .flatMap(([, s]) => s.items.filter((it) => !it.carried_from && en(it))).sort((a, b) => (b.importance + (lv[b.impact?.level ?? "none"] ?? 0) * 1.5) - (a.importance + (lv[a.impact?.level ?? "none"] ?? 0) * 1.5)).slice(0, 4);
  const akl = pick("akl_"), nz = pick("nz_").filter((x) => !akl.includes(x));
  if (!akl.length && !nz.length) return [];
  const d = new Date(brief.date + "T12:00:00Z");
  const MON = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const seg = (it: Item, region: string, first: boolean) => { const e = en(it)!;
    return { title: `${region} · ${e.t}`, text: `${first ? (region === "Auckland" ? "First, news from Auckland. " : "Now to news from around New Zealand. ") : ""}${e.t}. ${e.sum.join(" ")}`, readTitle: false, seg: true }; };
  return [{ title: "Start of today's briefing", text: `${MON[d.getUTCMonth()]} ${d.getUTCDate()}. Here's today's top news from Auckland and New Zealand.`, readTitle: false },
    ...akl.map((it, i) => seg(it, "Auckland", i === 0)), ...nz.map((it, i) => seg(it, "New Zealand", i === 0)),
    { title: "Wrap-up", text: "That's all for today's briefing. Have a great day.", readTitle: false, seg: false }];
}

export function podcastTracks(brief: Brief): Track[] {
  const pc = brief.podcast;
  if (isEN() && !(pc && (pc as unknown as { intro_en?: string }).intro_en)) return podcastTracksEn(brief);   // 영어 대본 없음 → 영어판 기사로
  if (pc && pc.segments?.length) return [{ title: "오늘의 브리핑 시작", text: pc.intro, readTitle: false },
    ...pc.segments.map((s) => ({ title: `${s.region === "akl" ? "오클랜드" : "뉴질랜드"} · ${s.title}`, text: s.text, readTitle: false, seg: true })),
    { title: "마무리", text: pc.outro, readTitle: false, seg: false }];
  const lv: Record<string, number> = { high: 3, medium: 2, low: 1, none: 0 };
  const pick = (pre: string) => Object.entries(brief.sections).filter(([k]) => k.startsWith(pre) && k !== "nz_immigration" && k !== "nz_national" && k !== "nz_auckland")
    .flatMap(([, s]) => s.items.filter((it) => !it.carried_from)).sort((a, b) => (b.importance + (lv[b.impact?.level ?? "none"] ?? 0) * 1.5) - (a.importance + (lv[a.impact?.level ?? "none"] ?? 0) * 1.5)).slice(0, 4);
  const akl = pick("akl_"), nz = pick("nz_").filter((x) => !akl.includes(x));
  if (!akl.length && !nz.length) return [];
  const d = new Date(brief.date + "T12:00:00Z");
  const seg = (it: Item, region: string, first: boolean) => ({ title: `${region} · ${it.title_ko}`, text: `${first ? (region === "오클랜드" ? "먼저 오클랜드 소식입니다. " : "이어서 뉴질랜드 전국 소식입니다. ") : ""}${it.title_ko}. ${(it.summary_ko || []).slice(0, 2).join(" ")}`, readTitle: false, seg: true });
  return [{ title: "오늘의 브리핑 시작", text: `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일, 오늘의 오클랜드와 뉴질랜드 주요 소식입니다.`, readTitle: false },
    ...akl.map((it, i) => seg(it, "오클랜드", i === 0)), ...nz.map((it, i) => seg(it, "뉴질랜드", i === 0)),
    { title: "마무리", text: "오늘 브리핑은 여기까지입니다. 좋은 하루 보내세요.", readTitle: false, seg: false }];
}

export function listenTracks(ctx: HomeCtx, all: Row[], top: Row[]): Track[] {
  const b = ctx.brief, out: Track[] = [];
  const d = new Date(b.date + "T12:00:00");
  const day = `${d.getMonth() + 1}월 ${d.getDate()}일 ${"일월화수목금토"[d.getDay()]}요일`;
  const w = b.extras?.auckland_weather;
  const intro = [w ? `오클랜드 날씨는 ${w.desc}, 최저 ${w.min}도 최고 ${w.max}도${w.rain_chance != null ? `, 비 올 확률 ${w.rain_chance}퍼센트` : ""}${w.uv != null ? `, 자외선 지수 ${Math.round(w.uv)}로 ${UV(w.uv)}${w.uv >= 6 ? ", 선크림을 챙기세요" : ""}` : ""}입니다.` : "",
    b.extras?.nzd_krw ? `환율은 뉴질랜드 1달러에 ${Math.round(b.extras.nzd_krw).toLocaleString("ko-KR")}원입니다.` : ""].filter(Boolean).join(" ");
  out.push({ title: `${day} 데일리 브리프입니다.`, text: intro });
  const alerts = b.meta?.alerts ?? [];
  if (alerts.length) out.push({ title: "오늘의 알림", text: alerts.slice(0, 3).map((a) => a.text).join(". ") + "." });
  top.forEach(({ it, key }, i) => out.push({ title: `오늘 핵심 ${ORD[i]}. ${sectionLabel(b, key)}`,
    text: [it.title_ko + ".", ...it.summary_ko.slice(0, 3), it.impact?.actions?.[0] ? `할 일: ${it.impact.actions[0]}` : ""].filter(Boolean).join(" ") }));
  const high = all.filter((x) => x.it.impact?.level === "high" && !top.some((t) => t.it.id === x.it.id)).slice(0, 4);
  if (high.length) out.push({ title: "내게 영향 큰 소식", text: high.map(({ it }) => `${it.title_ko}. ${it.impact?.reason ?? ""}`).join(" ") });
  const used = new Set([...top, ...high].map((x) => x.it.id));
  for (const t of ctx.tabs) {
    for (const key of ctx.sections(t)) {
      const sec = b.sections[key];
      if (!sec || sec.error) continue;
      const items = sec.items.filter((it) => !it.carried_from && !used.has(it.id) && !ctx.hidden(it, key)).slice(0, 3);
      if (!sec.briefing && !items.length) continue;
      items.forEach((it) => used.add(it.id));
      out.push({ title: `${t.label}. ${sectionLabel(b, key)}`, text: [sec.briefing, items.length ? `주요 기사는 ${items.map((it) => it.title_ko).join(", ")}입니다.` : ""].filter(Boolean).join(" ") });
    }
  }
  return out;
}

export function homeView(h: H, ctx: HomeCtx): HTMLElement {
  const { brief } = ctx;
  // 넓은 화면에서는 두 단(a 왼쪽 · b 오른쪽), 휴대폰에서는 a 다음에 b 가 이어진다
  const a = h("div", { class: "hm-col" }), b = h("div", { class: "hm-col" });
  const root = h("div", { class: "home" }, a, b);
  const all: Row[] = [];
  const seen = new Set<string>();
  for (const t of ctx.tabs) {
    for (const key of ctx.sections(t)) {
      for (const it of brief.sections[key]?.items ?? []) {
        if (seen.has(it.id) || ctx.hidden(it, key)) continue;
        seen.add(it.id);
        all.push({ it, key, tab: t.id });
      }
    }
  }
  const { top, rest } = pickTop(all, brief.meta?.alerts ?? [], ctx.fresh);
  const topRows = top.map((t) => t.row).filter((x): x is Row => !!x);

  // 1) 듣기 · 3분 읽기 (반 칸씩)
  let quick = false;
  try { quick = localStorage.getItem("daily-brief:quick") === "1"; } catch { /* 무시 */ }
  const qb = h("button", { type: "button", "aria-pressed": String(quick), title: quick ? "핵심만 모은 요약이에요" : "바쁜 날엔 핵심만 3분 안에" }, quick ? "📖 전체 보기" : "⚡ 3분 읽기");
  qb.addEventListener("click", () => { try { localStorage.setItem("daily-brief:quick", quick ? "0" : "1"); } catch { /* 무시 */ } ctx.rerender(); });
  // 🎧 오늘의 오클랜드·뉴질랜드 5분 브리핑: 배포 때 만든 음성 파일(MP3)이 있으면 그걸로(화면 꺼져도 계속 재생), 없으면 폰 음성으로.
  // 대본이 없는 날(옛 브리핑)은 핵심 → 영향 큰 소식 → 탭별 브리핑 순서로 읽어 준다
  const pod = podcastTracks(brief);
  const pb = h("button", { type: "button", title: "오늘 오클랜드·뉴질랜드 소식을 읽어 드려요 · 잠금 화면에서도 조작" }, pod.length ? "🎧 5분 듣기" : "🎧 듣기");
  pb.hidden = !canListen();
  if (pod.length) {
    let file: PodAudio | null = null;
    const name = brief.podcast?.title || "오클랜드·뉴질랜드 브리핑";
    const tts = () => { if (canListen()) startListening(pod, name); };
    const ready = brief.podcast ? loadPodAudio(brief.date) : Promise.resolve(null);
    void ready.then((m) => {
      file = m;
      if (m) { pb.textContent = `🎧 ${Math.round(m.duration / 60) || 1}분 듣기`; pb.title = `소식 ${m.chapters.length - 2}개 · 화면이 꺼져도 계속 재생`; pb.hidden = false; }
    });
    pb.addEventListener("click", async () => { const m = file ?? (await ready); if (m) startAudio(m, name, tts); else tts(); });
  } else pb.addEventListener("click", () => startListening(listenTracks(ctx, all, topRows)));
  a.append(h("div", { class: "hm-two" }, pb, qb));
  if (quick) {
    root.classList.add("quick-on");
    a.append(quickRead(h, brief, all, topRows));
    return root;
  }

  // 2) 오늘 핵심 3 (이민 알림 포함) · 3) 오늘 기사 한눈에
  if (top.length) a.append(coreCard(h, { date: brief.date, top, rest, label: (k) => sectionLabel(brief, k), goTab: ctx.goTab }));
  const map = todayMap(h, all, ctx.tabs, ctx.goTab);
  if (map) a.append(map);

  // 4) 접힌 카드: 펼치지 않아도 값과 작은 추이가 보인다
  a.append(foldGroup(h, ctx, all));

  // 5) 내게 영향 큰 소식 · 팔로우한 이슈
  const todo = (it: Item) => (it.impact?.actions?.[0] ? h("p", { class: "todo" }, `👉 ${it.impact.actions[0]}`) : null);
  const high = all.filter((x) => x.it.impact?.level === "high" && !topRows.some((t) => t.it.id === x.it.id)).slice(0, 5);
  if (high.length) {
    a.append(h("section", { class: "home-card", "aria-labelledby": "hm-high" }, h("h2", { id: "hm-high" }, "🎯 내게 영향 큰 소식"),
      h("ul", { class: "sn-l" }, ...high.map(({ it, key }) => h("li", {},
        h("div", { class: "nc-mt" }, h("span", { class: "sec-label" }, sectionLabel(brief, key)), it.sources[0]?.name ? h("span", { class: "nc-place", "data-noi18n": "" }, sourceName(it.sources[0].name)) : null),
        it.sources[0] ? h("a", { href: safe(it.sources[0].url), target: "_blank", rel: "noopener noreferrer" }, it.title_ko) : h("span", {}, it.title_ko),
        it.impact?.reason ? h("p", { class: "sn-w" }, it.impact.reason) : null, todo(it))))));
  }
  if (ctx.follow) a.append(ctx.follow);

  // 6) 챙길 일 · 지난 방문 이후 (최신 브리핑을 볼 때만)
  if (ctx.latest) {
    const tdSlot = h("div", { class: "home-slot" });
    a.append(tdSlot);
    void todoCard(h).then((c) => { if (c && tdSlot.isConnected) tdSlot.append(c); }).catch(() => undefined);
    const hiddenTabs = new Set(Object.keys(brief.sections).filter((k) => !ctx.tabs.some((t) => ctx.sections(t).includes(k as SectionKey))));
    const sn = ctx.since && ctx.recent ? sinceCard(h, { brief, recent: ctx.recent, since: ctx.since, all, skip: new Set([...topRows, ...high].map((x) => x.it.id)),
      visible: (k, it) => !hiddenTabs.has(k) && !ctx.hidden(it, k), label: sectionLabel }) : null;
    if (sn) a.append(sn);
  }

  const nums = numbersCard(h, all);
  if (nums) a.append(nums);

  // 7) 🧭 시즌 생활 안내(일정 7일 전~다음 날) · 📅 앞으로 4주 일정 + D-day — 따로 받는 파일이라 늦게 채움
  const calSlot = h("div", { class: "home-slot" });
  b.append(calSlot);
  void loadCalendar().then((ev) => {
    if (!calSlot.isConnected) return;
    const g = seasonGuides(h, ev), c = calendarCard(h, ev);
    calSlot.append(...[g, c].filter((x): x is HTMLElement => !!x));
  }).catch(() => undefined);

  //    🧭 이달(하순이면 다음 달)에 가기 좋은 여행지 — 그림이 들어 있어 따로 받는다
  const tripSlot = h("div", { class: "home-slot" });
  b.append(tripSlot);
  void import("./trips").then((x) => x.tripCard(h)).then((c) => { if (tripSlot.isConnected) tripSlot.append(c); }).catch(() => undefined);

  // 8) 주간 날씨 · 오늘 치안
  const wx = weatherCard(h, brief, ctx.liveWx);
  if (wx) b.append(wx);
  const safeSlot = h("div", { class: "home-slot" });
  b.append(safeSlot);
  void safetyCard(h, brief, ctx.suburbs, ctx.goSafety).then((c) => { if (c) safeSlot.append(c); }).catch(() => undefined);

  // 9) 저장한 기사 (넓은 화면은 왼쪽 단 끝, 휴대폰은 맨 아래) — 사람별 숫자 4자리 코드로 따로 (볼 때·삭제할 때 코드를 물어봄)
  {
    const v = savedViewing(), local = localSaved();
    const body: (HTMLElement | null)[] = [];
    if (v) {
      const other = h("button", { type: "button", class: "link-btn" }, "닫기");
      other.addEventListener("click", () => { closeSavedView(); ctx.rerender(); });
      body.push(h("p", { class: "muted saved-who" }, `코드 ${v.code.slice(0, 1)}••• 의 저장 목록 · `, other));
      body.push(v.list.length ? h("ul", { class: "hm-list" }, ...v.list.slice(0, 30).map((s) => {
        const x = h("button", { type: "button", class: "link-btn", "aria-label": `${s.title} 저장 삭제` }, "삭제");
        x.addEventListener("click", async () => { if (await removeSavedByCode(s.id)) ctx.rerender(); });
        return h("li", {}, h("small", { class: "muted" }, `${s.date.slice(5).replace("-", "/")} ${s.section} · `), h("a", { href: safe(s.url), target: "_blank", rel: "noopener noreferrer" }, s.title), " ", x);
      })) : h("p", { class: "muted" }, "아직 저장한 기사가 없어요. 기사 아래 책갈피를 누르고 이 코드를 넣으면 여기에 모여요."));
    } else {
      const open = h("button", { type: "button", class: "quick-btn" }, "🔢 내 코드로 보기");
      open.addEventListener("click", async () => { if (await openSavedByCode()) ctx.rerender(); });
      body.push(h("p", { class: "muted" }, "사람마다 숫자 4자리 코드로 따로 저장돼요. 같은 코드를 넣으면 다른 기기에서도 보여요."), open);
    }
    if (local.length) {
      const mv = h("button", { type: "button", class: "link-btn" }, "내 코드로 옮기기");
      mv.addEventListener("click", async () => { if (await moveLocalToCode()) ctx.rerender(); });
      body.push(h("p", { class: "muted" }, `코드 없이 이 기기에만 저장된 기사 ${local.length}개가 있어요 · `, mv));
    }
    a.append(h("section", { class: "home-card saved-card", "aria-labelledby": "hm-saved" },
      h("h2", { id: "hm-saved" }, v ? `🔖 저장한 기사 ${v.list.length}` : "🔖 저장한 기사"), ...body));
  }
  return root;
}

/** 접힌 카드 묶음. 줄은 바로 그려 자리를 잡아 두고, 따로 받는 파일의 값은 도착하면 채운다(자료가 없으면 그 줄만 뺀다).
 *  이름(key)은 예전 접힘 기억과 같게 두어 펼쳐 둔 카드가 그대로 펼쳐진다 */
function foldGroup(h: H, ctx: HomeCtx, all: Row[]): HTMLElement {
  const { brief } = ctx;
  const spark = (vals: number[], label: string) => sparkline(vals, { w: 92, h: 26, label });
  const fx = ctx.series.nzd_krw ?? [], fuel = ctx.series.petrol91 ?? [];

  const tz = foldRow(h, "🌐 세계 군사 긴장도", "🌐 군사 긴장도", async () => { const t = await loadTension(); return t ? tensionHomeCard(h, t, ctx.goTab) : null; });
  void loadTension().then((t) => {
    if (!t) { tz.drop(); return; }
    const s = t.world.series.map((x) => x.s), d = s.length > 7 ? Math.round(s[s.length - 1] - s[s.length - 8]) : null;
    tz.set({ v: `${Math.round(t.world.score)} ${t.world.level}`, d: d == null ? "" : `${d === 0 ? "변동 없음" : `${d > 0 ? "▲" : "▼"}${Math.abs(d)}`} · 7일`, g: s.length > 2 ? spark(s.slice(-31), "세계 군사 긴장도 최근 한 달") : null });
  }).catch(() => tz.drop());

  // 환율을 못 받은 날에는 마지막으로 받은 값을 날짜와 함께 (빈칸으로 두지 않는다)
  const last = fx[fx.length - 1], won = brief.extras?.nzd_krw ?? last?.[1];
  const trend = foldRow(h, "📈 추이", "💱 NZD/KRW", () => trendBody(h, ctx));
  trend.set({ v: won ? `${won.toLocaleString("ko-KR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}원` : "",
    d: !brief.extras?.nzd_krw && last ? `지난 값 ${+last[0].slice(5, 7)}. ${+last[0].slice(8, 10)}.` : fx.length > 2 ? seriesDelta(fx, 1) : "", g: fx.length > 2 ? spark(fx.map((x) => x[1]), "NZD/KRW 최근 한 달") : null });

  let week: Promise<Weekly | null> | null = null;
  const weekly = () => (week ??= getJSON<Weekly>("./data/weekly.json"));
  const mon = foldRow(h, "🗓 한 달 변화", "🗓 한 달 변화", async () => monthlyCard(h, (await weekly())?.monthly));
  const thr = foldRow(h, "🧵 이어지는 이슈", "🧵 이어지는 이슈", async () => threadsCard(h, brief, all, (await weekly())?.threads));
  const wk = foldRow(h, "📅 최근 7일 정리", "📅 최근 7일", async () => weeklyBody(h, await weekly()));
  void weekly().then((w) => {
    const m = w?.monthly;
    if (m?.rows?.length) mon.set({ v: `${m.rows.length}개 항목`, g: goodBad(h, m.good, m.bad) }); else mon.drop();
    const t = threadsCard(h, brief, all, w?.threads), last = t?.querySelector(".thr-line li.now");
    if (t && last) thr.set({ v: `${t.querySelectorAll(".thr").length}개`, d: last.querySelector("a, span:last-child")?.textContent ?? "" }); else thr.drop();
    if (w) wk.set({ v: `${md(w.from)}~${md(w.to)}`, d: "주요 기사·주제 흐름" }); else wk.drop();
  });

  const costs = costsCard(h, brief, ctx.recent);
  const cost = foldRow(h, "💸 생활비 한눈에", "⛽ 휘발유 91", () => costs);
  const f = brief.extras?.living_costs?.fuel?.petrol91;
  if (costs) cost.set(f ? { v: `$${f.nzd_per_l.toFixed(2)}/L`, d: fuel.length > 2 ? seriesDelta(fuel, 0, 100, "센트") : "", g: fuel.length > 2 ? spark(fuel.map((x) => x[1]), "휘발유 91 최근 한 달") : null } : { v: "생활비 한눈에" });

  // 같은 주제, 두 나라: 기사 짝(부동산·안보 먼저) + 각국 비상 대비 지침(한국 vs 뉴질랜드)
  const ps = pairs(all);
  const pair = foldRow(h, "🇰🇷↔🇳🇿 같은 주제", "🇰🇷🇳🇿 같은 주제", async () => pairsCard(h, all, await loadGuides(), ctx.goSecurity));
  pair.set({ v: `${ps.length}쌍`, d: ps.map((p) => p.topic).join("·") });
  return h("section", { class: "home-card pvs", "aria-label": "값만 먼저 보기" }, tz.el, trend.el, mon.el, costs ? cost.el : null, thr.el, ps.length ? pair.el : null, wk.el);
}

async function trendBody(h: H, ctx: HomeCtx): Promise<HTMLElement> {
  const rows: HTMLElement[] = [];
  const fx = ctx.series.nzd_krw?.length ? ctx.series.nzd_krw.map((x) => x[1])
    : [...(ctx.recent ?? [])].sort((x, y) => x.date.localeCompare(y.date)).map((x) => x.extras?.nzd_krw).filter((v): v is number => typeof v === "number");
  const row = (label: string, now: string, delta: string, cls: string, svg: SVGElement) =>
    h("li", { class: "trend-row" }, h("span", { class: "tr-l" }, label), h("span", { class: "tr-v" }, now, h("small", { class: cls }, delta)), svg);
  if (fx.length >= 2) {
    const d = fx[fx.length - 1] - fx[0];
    rows.push(row(`💱 NZD/KRW ${fx.length}일`, `${fx[fx.length - 1].toLocaleString("ko-KR")}원`, `${d > 0 ? "▲" : d < 0 ? "▼" : "＝"}${Math.abs(d).toFixed(1)}`, d > 0 ? "up" : d < 0 ? "down" : "flat",
      sparkline(fx, { label: `NZD/KRW 최근 ${fx.length}일 추이` })));
  }
  const hist = await getJSON<Record<string, { date: string; p50: string; p90: string }[]>>("./data/processing-history.json");
  const names = Object.fromEntries((ctx.brief.extras?.processing_times?.items ?? []).map((i) => [i.key, i.name.replace(/\s*\(.*\)/, "")]));
  for (const [key, list] of Object.entries(hist ?? {})) {
    const vals = list.map((r) => procDays(r.p90 || r.p50)).filter((v): v is number => v != null);
    if (vals.length < 3 || !names[key]) continue;
    const last = list[list.length - 1], d = vals[vals.length - 1] - vals[0];
    rows.push(row(`🛂 ${names[key]}`, last.p90 || last.p50, d === 0 ? "변동 없음" : `${d > 0 ? "▲" : "▼"}${Math.abs(d)}일`, d > 0 ? "up" : d < 0 ? "down" : "flat",
      sparkline(vals, { label: `${names[key]} 처리 기간 추이` })));
  }
  // 변동이 있는 항목을 먼저 보여주고, 변동 없는 비자는 접어 둔다
  const moving = rows.filter((r) => !/변동 없음/.test(r.textContent ?? ""));
  const flat = rows.filter((r) => /변동 없음/.test(r.textContent ?? ""));
  return h("div", {},
    rows.length ? h("ul", { class: "trend" }, ...moving) : h("p", { class: "muted" }, "추이를 그릴 만큼 기록이 쌓이지 않았어요."),
    ...(flat.length ? [h("details", {}, h("summary", {}, `변동 없는 처리 기간 ${flat.length}개`), h("ul", { class: "trend" }, ...flat))] : []),
    h("p", { class: "board-note" }, "환율은 최근 브리핑 값, 처리 기간은 INZ 공식 안내 기록이에요. 오를수록(▲) 길어졌다는 뜻이에요."));
}

interface Weekly {
  from: string; to: string; days: number;
  groups: { id: string; label: string; items: { title_ko: string; url: string; source: string; date: string; section: string; importance: number; impact: string; days: number }[] }[];
  threads: WeekThread[];
  alerts: { date: string; text: string; url?: string }[];
  processing: { name: string; from: string; to: string; delta_days: number }[];
  topics?: Topics;
  monthly?: Monthly | null;
  fx: { first: number; last: number } | null;
}

function weeklyBody(h: H, w: Weekly | null): HTMLElement | null {
  if (!w) return null;
  const parts: (Node | null)[] = [h("p", { class: "muted" }, `${md(w.from)} ~ ${md(w.to)} (${w.days}일치 브리핑)`)];
  if (w.processing.length) parts.push(h("p", {}, h("strong", {}, "⏱ 처리 기간 변화 "), w.processing.map((p) => `${p.name.replace(/\s*\(.*\)/, "")} ${p.from}→${p.to}`).join(" · ")));
  if (w.fx) parts.push(h("p", {}, h("strong", {}, "💱 환율 "), `${w.fx.first.toLocaleString("ko-KR")} → ${w.fx.last.toLocaleString("ko-KR")}원 (${w.fx.last - w.fx.first >= 0 ? "+" : ""}${(w.fx.last - w.fx.first).toFixed(1)})`));
  if (w.threads.length) parts.push(h("p", {}, h("strong", {}, "🧵 여러 날 이어진 이슈 "), w.threads.map((t) => `${t.title_ko} (${t.days}일)`).join(" · ")));
  if (w.alerts.length) parts.push(h("details", {}, h("summary", {}, `🚨 이민 알림 ${w.alerts.length}건`),
    h("ul", { class: "hm-list" }, ...w.alerts.map((a) => h("li", {}, h("small", { class: "muted" }, `${md(a.date)} `), a.url ? h("a", { href: safe(a.url), target: "_blank", rel: "noopener noreferrer" }, a.text) : a.text)))));
  for (const g of w.groups) {
    if (!g.items.length) continue;
    parts.push(h("details", {}, h("summary", {}, `${g.label} 이번 주 핵심 ${g.items.length}`),
      h("ul", { class: "hm-list" }, ...g.items.map((i) => h("li", {}, h("small", { class: "muted" }, `${md(i.date)} · `), h("a", { href: safe(i.url), target: "_blank", rel: "noopener noreferrer" }, i.title_ko),
        i.days > 1 ? h("small", { class: "muted" }, ` · ${i.days}일 보도`) : null, i.impact === "high" ? h("span", { class: "impact-badge high" }, "영향 높음") : null)))));
  }
  return h("div", {}, ...parts.filter((x): x is Node => x != null), topicsHeat(h, w.topics));
}

// ── 데이터 상태 ──
interface Status {
  brief: { date: string; generated_at: string; mode: string; degraded: boolean; degraded_reason: string; rank_fallback?: boolean; retries: number; requests: number };
  feeds: { total: number | null; failed: { id: string; name?: string }[] };
  ai: { today: number; cap: number | null };
  files: Record<string, string | null>;
  week?: { days: number; degraded: number; repaired: number; retries: number; bad_items: number; items: number; redone: number; requests: number; by: Record<string, number> };
  // 선별 성적표(지난 7일, scorecard.py): AI 채점 비율·규칙 대체일·약한 기사·사건사고/좋은 소식 비율·생활 주제·높은 점수인데 빠진 기사
  selection?: { days: number; ai_share: number; rule_days: number; chosen: number; weak: number; incident_pct: number; positive_pct: number; negative_pct: number;
    topics: number; topics_total: number; left_out: number; cut_pct: number };
}
const KIND_KO: Record<string, string> = { scheduled: "정기", retry: "복구", manual: "수동", side: "부가 작업" };

const FILE_LABEL: Record<string, string> = { processing: "비자 처리 기간", leisure: "레저 요금", spots: "지도 장소", areas: "동네 시세", stores: "매장", policy: "정당 정책", incidents: "치안 사건" };

export async function statusPanel(h: H, host: HTMLElement): Promise<void> {
  const st = await getJSON<Status>("./data/status.json");
  if (!st) {
    host.replaceChildren(h("p", { class: "muted" }, "상태 정보를 불러오지 못했어요."));
    return;
  }
  const ago = (iso: string | null | undefined) => {
    if (!iso) return "—";
    const d = new Date(iso.length === 10 ? iso + "T00:00:00" : iso);
    const mins = (Date.now() - d.getTime()) / 60000;
    if (!Number.isFinite(mins)) return iso;
    return mins < 90 ? `${Math.max(1, Math.round(mins))}분 전` : mins < 2880 ? `${Math.round(mins / 60)}시간 전` : `${Math.round(mins / 1440)}일 전`;
  };
  const dot = (ok: boolean, warn = false) => h("i", { class: `st-dot ${ok ? "ok" : warn ? "warn" : "bad"}`, "aria-hidden": "true" });
  const b = st.brief;
  const rows: HTMLElement[] = [
    h("li", {}, dot(!b.degraded, b.degraded), h("span", {}, `브리핑 ${b.date}`), h("small", {}, `${ago(b.generated_at)} 생성 · AI 요청 ${b.requests}회${b.degraded ? ` · ⚠️ 요약 일부 실패(${b.retries}회 재시도)` : ""}${b.rank_fallback ? " · 기사 고르기는 AI 대신 규칙으로" : ""}`)),
    h("li", {}, dot(st.feeds.failed.length === 0, st.feeds.failed.length < 3), h("span", {}, "뉴스 피드"), h("small", {}, `${st.feeds.total ?? "?"}개 중 실패 ${st.feeds.failed.length}${st.feeds.failed.length ? ` (${st.feeds.failed.map((f) => f.name || f.id).slice(0, 3).join(", ")})` : ""}`)),
    h("li", {}, dot(true), h("span", {}, "AI 사용"), h("small", {}, `오늘 ${st.ai.today}회${st.ai.cap ? ` (브리핑 몫 ${st.ai.cap}회)` : ""}`)),
  ];
  for (const [k, label] of Object.entries(FILE_LABEL)) {
    const v = st.files[k];
    const days = v ? (Date.now() - new Date(v.length === 10 ? v + "T00:00:00" : v).getTime()) / 86400000 : 999;
    rows.push(h("li", {}, dot(days < 3, days < 14), h("span", {}, label), h("small", {}, ago(v))));
  }
  const wk = st.week;
  if (wk && wk.days) {
    const by = Object.entries(wk.by ?? {}).filter(([, v]) => v > 0).map(([k, v]) => `${KIND_KO[k] ?? k} ${v}`).join(" · ");
    rows.push(h("li", {}, dot(wk.degraded === 0, wk.degraded <= 1), h("span", {}, "지난 7일 품질"),
      h("small", {}, `요약 실패로 끝난 날 ${wk.degraded}/${wk.days}일 · 자동 복구 ${wk.repaired}일 · 재시도 ${wk.retries}회${wk.items ? ` · 기준 미달 기사 ${wk.bad_items}/${wk.items}건` : ""}${wk.redone ? ` · 품질 재요약 ${wk.redone}회` : ""} · AI ${wk.requests}회${by ? ` (${by})` : ""}`)));
  }
  const sel = st.selection;
  if (sel && sel.days) {
    // 숫자가 바뀌는 조각마다 따로 두어 영어 화면에서 조각별로 번역되게
    const parts = [`AI 채점 ${sel.ai_share}%`, `규칙 대체 ${sel.rule_days}일`, `5점 미만 기사 ${sel.weak}건`, `사건사고 ${sel.incident_pct}%`,
      `좋은 소식 ${sel.positive_pct}%`, `생활 주제 ${sel.topics}/${sel.topics_total}`, `8점 이상인데 빠짐 ${sel.left_out}건`];
    rows.push(h("li", {}, dot(sel.rule_days === 0 && sel.ai_share >= 90, sel.rule_days <= 1), h("span", {}, "선별 성적표"),
      h("small", {}, ...parts.flatMap((p, i) => (i ? [" · ", h("span", {}, p)] : [h("span", {}, p)])))));
  }
  host.replaceChildren(h("ul", { class: "st-list" }, ...rows),
    h("p", { class: "board-note" }, "초록: 최신 · 노랑: 며칠 지남 · 빨강: 오래됨/문제. 레저·장소·동네·매장은 일부러 드물게(연 몇 회) 갱신해요."));
}
