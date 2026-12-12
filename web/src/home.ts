// 홈 화면: 오늘 핵심 3 · 내게 영향 큰 소식 · 탭별 새 소식 · 추이 그래프 · 최근 7일 정리 · 저장한 기사. AI 없음 (이미 만들어진 브리핑·데이터 파일만 읽는다).
import { costsCard, numbersCard, pairsCard, quickRead, safetyCard, threadsCard, topicsHeat, weatherCard, monthlyCard, UV, type LiveWx, type Monthly, type Topics, type WeekThread } from "./home-extra";
import { closeSavedView, localSaved, moveLocalToCode, openSavedByCode, removeSavedByCode, savedViewing } from "./saved";
import { calendarCard, loadCalendar, seasonGuides } from "./calendar";
import { canListen, loadPodAudio, startAudio, startListening, type PodAudio, type Track } from "./listen";
import { loadTension, tensionHomeCard } from "./tension";
import { loadGuides } from "./prep";
import { procDays } from "./tracker";
import type { Brief, Item, SectionKey } from "./types";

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
}

const safe = (u: string) => (/^https?:\/\//i.test(u) ? u : "#");
const IMPACT = { high: "영향 높음", medium: "영향 보통", low: "영향 낮음", none: "" } as const;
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

let onWeekly: ((w: Weekly) => void) | null = null;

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
  const root = h("div", { class: "home" });
  const all: { it: Item; key: SectionKey; tab: string }[] = [];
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
  const link = (it: Item, text: string) => (it.sources[0] ? h("a", { href: safe(it.sources[0].url), target: "_blank", rel: "noopener noreferrer" }, text) : text);

  // 0) 3분 읽기 전환 + 오늘의 숫자
  let quick = false;
  try { quick = localStorage.getItem("daily-brief:quick") === "1"; } catch { /* 무시 */ }
  const qb = h("button", { type: "button", class: "quick-btn", "aria-pressed": String(quick) }, quick ? "📖 전체 보기" : "⚡ 3분 읽기");
  qb.addEventListener("click", () => { try { localStorage.setItem("daily-brief:quick", quick ? "0" : "1"); } catch { /* 무시 */ } ctx.rerender(); });
  const qbar = h("div", { class: "quick-bar" }, qb, h("small", { class: "muted" }, quick ? "핵심만 모은 요약이에요." : "바쁜 날엔 핵심만 3분 안에."));
  // 🎧 오늘의 오클랜드·뉴질랜드 5분 브리핑(1인 앵커 대본을 폰 음성으로) — 맨 위 큰 버튼
  // 배포 때 만든 음성 파일(MP3)이 있으면 그걸로(화면 꺼져도 계속 재생), 없으면 폰 음성으로
  const pod = podcastTracks(brief);
  if (pod.length) {
    const sub = h("small", {}, `소식 ${pod.length - 2}개 · ${brief.podcast?.source === "ai" ? "앵커 브리핑" : "요약 읽기"} · 잠금 화면에서도 조작`);
    const pb = h("button", { type: "button", class: "pod-btn" }, h("span", { class: "pod-ico", "aria-hidden": "true" }, "🎧"),
      h("span", {}, h("b", {}, "오늘 오클랜드·뉴질랜드 5분 듣기"), sub));
    let file: PodAudio | null = null;
    const name = brief.podcast?.title || "오클랜드·뉴질랜드 브리핑";
    const tts = () => { if (canListen()) startListening(pod, name); };
    const ready = brief.podcast ? loadPodAudio(brief.date) : Promise.resolve(null);
    void ready.then((m) => {
      file = m;
      if (m) { sub.textContent = `소식 ${m.chapters.length - 2}개 · 앵커 음성 ${Math.round(m.duration / 60) || 1}분 · 화면 꺼져도 계속 재생`; pb.hidden = false; }
    });
    pb.hidden = !canListen();
    pb.addEventListener("click", async () => { const m = file ?? (await ready); if (m) startAudio(m, name, tts); else tts(); });
    root.append(pb);
  }
  root.append(qbar);

  // 1) 오늘 핵심 3
  const score = (x: { it: Item }) => x.it.importance * 10 + (x.it.impact?.level === "high" ? 18 : x.it.impact?.level === "medium" ? 6 : 0) + (ctx.fresh(x.it) ? 4 : 0);
  const top = [...all].filter((x) => !x.it.carried_from).sort((a, b) => score(b) - score(a)).slice(0, 3);
  if (!pod.length && canListen()) {   // 위 '5분 듣기'와 겹치므로, 그 대본이 없는 날(옛 브리핑)에만
    const lb = h("button", { type: "button", class: "quick-btn listen-btn", title: "오늘 핵심 → 내게 영향 큰 소식 → 탭별 브리핑 순서로 읽어 줘요" }, "🎧 듣기");
    lb.addEventListener("click", () => startListening(listenTracks(ctx, all, top)));
    qbar.insertBefore(lb, qbar.children[1] ?? null);
  }
  if (quick) {
    root.append(quickRead(h, brief, all, top));
    return root;
  }
  const todo = (it: Item) => (it.impact?.actions?.[0] ? h("p", { class: "todo" }, `👉 ${it.impact.actions[0]}`) : null);
  const press = (it: Item) => (it.sources.length >= 2 ? h("span", { class: "press", title: it.sources.map((s) => s.name).join(", ") }, `📰 ${it.sources.length}곳 보도`) : null);
  if (top.length) {
    root.append(h("section", { class: "home-card hm-primary", "aria-labelledby": "hm-top" }, h("h2", { id: "hm-top" }, "⭐ 오늘 핵심 3"),
      h("ol", { class: "hm-top" }, ...top.map(({ it, key, tab }, i) => {
        const go = h("button", { type: "button", class: "link-btn" }, "탭에서 보기");
        go.addEventListener("click", () => ctx.goTab(tab));
        return h("li", {}, h("span", { class: "hm-rank", "aria-hidden": "true" }, String(i + 1)),
          h("div", {}, h("div", { class: "hm-meta" }, h("span", { class: "sec-label" }, sectionLabel(brief, key)),
            it.impact && it.impact.level !== "none" ? h("span", { class: `impact-badge ${it.impact.level}` }, IMPACT[it.impact.level]) : null, press(it)),
            h("strong", {}, link(it, it.title_ko)), h("p", {}, it.summary_ko[0] ?? ""), todo(it), go));
      }))));
  }

  // 1-1) 🧭 시즌 생활 안내(일정 7일 전~다음 날) · 📅 앞으로 4주 일정 + D-day — 따로 받는 파일이라 늦게 채움
  const calSlot = h("div", { class: "home-slot" });
  root.append(calSlot);
  void loadCalendar().then((ev) => {
    if (!calSlot.isConnected) return;
    const g = seasonGuides(h, ev), c = calendarCard(h, ev);
    calSlot.append(...[g, c].filter((x): x is HTMLElement => !!x));
    if (!calSlot.childElementCount) calSlot.remove();
  }).catch(() => calSlot.remove());

  // 2) 내게 영향 큰 소식
  const high = all.filter((x) => x.it.impact?.level === "high" && !top.some((t) => t.it.id === x.it.id)).slice(0, 5);
  if (high.length) {
    root.append(h("section", { class: "home-card", "aria-labelledby": "hm-high" }, h("h2", { id: "hm-high" }, "🎯 내게 영향 큰 소식"),
      h("ul", { class: "hm-list" }, ...high.map(({ it, key }) => h("li", {}, h("span", { class: "sec-label" }, sectionLabel(brief, key)), " ", h("strong", {}, link(it, it.title_ko)),
        it.impact?.reason ? h("small", { class: "muted" }, ` — ${it.impact.reason}`) : null, todo(it))))));
  }

  // 오늘의 숫자·세계 긴장도는 핵심 3·영향 큰 소식 다음(카드 위계: 가장 중요한 것 먼저)
  const nums = numbersCard(h, all);
  if (nums) root.append(nums);
  const tz = h("div", {});   // 🌐 세계 군사 긴장도 (따로 받는 파일이라 늦게 채움)
  root.append(tz);
  void loadTension().then((t) => { if (t && tz.isConnected) tz.replaceWith(tensionHomeCard(h, t, ctx.goTab)); else tz.remove(); });

  // 2-1) 이어지는 이슈 · 주간 날씨 · 생활비 · 두 나라 같은 주제 · 오늘 치안
  const thrSlot = h("div", { class: "home-slot" });
  const thr0 = threadsCard(h, brief, all);
  if (thr0) thrSlot.append(thr0);
  root.append(thrSlot);
  const monSlot = h("div", { class: "home-slot" });
  onWeekly = (w) => {
    const c = threadsCard(h, brief, all, w.threads);
    if (c) thrSlot.replaceChildren(c);
    const mc = monthlyCard(h, w.monthly);
    if (mc) monSlot.replaceChildren(mc);
  };
  for (const c of [weatherCard(h, brief, ctx.liveWx), costsCard(h, brief, ctx.recent)]) if (c) root.append(c);
  // 같은 주제, 두 나라: 기사 짝(부동산·안보 먼저) + 각국 비상 대비 지침(한국 vs 뉴질랜드, 따로 받는 파일이라 늦게 채움)
  const pairSlot = h("div", { class: "home-slot" });
  const p0 = pairsCard(h, all);
  if (p0) pairSlot.append(p0);
  root.append(pairSlot);
  void loadGuides().then((g) => { const c = g && pairsCard(h, all, g, ctx.goSecurity); if (c && pairSlot.isConnected) pairSlot.replaceChildren(c); });
  const safeSlot = h("div", { class: "home-slot" });
  root.append(monSlot, safeSlot);
  void safetyCard(h, brief, ctx.suburbs, ctx.goSafety).then((c) => { if (c) safeSlot.append(c); }).catch(() => undefined);

  // 3) 탭별 새 소식 타일
  root.append(h("section", { class: "home-card", "aria-labelledby": "hm-tabs" }, h("h2", { id: "hm-tabs" }, "📚 탭별 오늘 소식"),
    h("div", { class: "hm-tiles" }, ...ctx.tabs.filter((t) => t.sections.length).map((t) => {
      const items = all.filter((x) => x.tab === t.id);
      const fresh = items.filter((x) => ctx.fresh(x.it)).length;
      const b = h("button", { type: "button", class: "hm-tile" }, h("span", { class: "hm-ic", "aria-hidden": "true" }, t.icon), h("span", { class: "hm-n" }, String(items.length)),
        h("span", { class: "hm-l" }, t.label), h("small", {}, fresh ? `새 소식 ${fresh}` : "지난·반복"));
      b.addEventListener("click", () => ctx.goTab(t.id));
      return b;
    }))));

  // 4) 추이 (환율·비자 처리 기간) — 비동기
  const trend = h("section", { class: "home-card", "aria-labelledby": "hm-trend" }, h("h2", { id: "hm-trend" }, "📈 추이"), h("p", { class: "muted" }, "불러오는 중…"));
  root.append(trend);
  void fillTrend(h, trend, ctx);

  // 5) 최근 7일 정리 — 비동기
  const weekly = h("section", { class: "home-card", "aria-labelledby": "hm-week" }, h("h2", { id: "hm-week" }, "📅 최근 7일 정리"), h("p", { class: "muted" }, "불러오는 중…"));
  root.append(weekly);
  void fillWeekly(h, weekly);

  // 6) 저장한 기사 — 사람별 숫자 4자리 코드로 따로 (볼 때·삭제할 때 코드를 물어봄)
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
      })) : h("p", { class: "muted" }, "아직 저장한 기사가 없어요. 기사 아래 🔖 저장을 누르고 이 코드를 넣으면 여기에 모여요."));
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
    root.append(h("section", { class: "home-card saved-card", "aria-labelledby": "hm-saved" },
      h("h2", { id: "hm-saved" }, v ? `🔖 저장한 기사 ${v.list.length}` : "🔖 저장한 기사"), ...body));
  }
  foldCards(root);
  return root;
}

// 홈 길이 줄이기: 보조 카드는 제목 한 줄로 접어 두고, 누르면 펼침(펼친 상태는 이 기기에 기억).
// 카드 내용이 나중에 채워져도(replaceChildren) 섹션의 class 는 그대로라 접힘이 유지된다.
const FOLD = ["🌐 세계 군사 긴장도", "🧵 이어지는 이슈", "💸 생활비 한눈에", "🇰🇷↔🇳🇿 같은 주제", "🗓 한 달 변화", "📈 추이", "📅 최근 7일 정리"];
const FOLD_KEY = "daily-brief:open-cards";
function foldCards(root: HTMLElement): void {
  let open: string[] = [];
  try { open = JSON.parse(localStorage.getItem(FOLD_KEY) || "[]") as string[]; } catch { /* 무시 */ }
  const tag = (): void => {
    root.querySelectorAll<HTMLElement>("section.home-card").forEach((sec) => {
      const h2 = sec.querySelector(":scope > h2");
      const name = FOLD.find((f) => (h2?.textContent || "").trim().startsWith(f));
      if (!h2 || !name) return;
      if (!sec.dataset.fold) { sec.dataset.fold = name; sec.classList.add("fold"); sec.classList.toggle("open", open.includes(name)); }
      h2.setAttribute("role", "button"); h2.setAttribute("tabindex", "0"); h2.setAttribute("aria-expanded", String(sec.classList.contains("open")));
    });
  };
  tag();
  new MutationObserver(tag).observe(root, { childList: true, subtree: true });
  const toggle = (sec: HTMLElement): void => {
    const on = sec.classList.toggle("open"), name = sec.dataset.fold || "";
    open = on ? [...new Set([...open, name])] : open.filter((x) => x !== name);
    try { localStorage.setItem(FOLD_KEY, JSON.stringify(open)); } catch { /* 무시 */ }
    sec.querySelector(":scope > h2")?.setAttribute("aria-expanded", String(on));
  };
  root.addEventListener("click", (e) => { const h2 = (e.target as HTMLElement).closest("section.fold > h2"); if (h2 && !(e.target as HTMLElement).closest("a,button")) toggle(h2.parentElement as HTMLElement); });
  root.addEventListener("keydown", (e) => { const h2 = (e.target as HTMLElement).closest("section.fold > h2"); if (h2 && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(h2.parentElement as HTMLElement); } });
}

async function fillTrend(h: H, box: HTMLElement, ctx: HomeCtx): Promise<void> {
  const rows: HTMLElement[] = [];
  const recent = [...(ctx.recent ?? [])].sort((a, b) => a.date.localeCompare(b.date));
  const fx = recent.map((b) => b.extras?.nzd_krw).filter((v): v is number => typeof v === "number");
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
  box.replaceChildren(h("h2", { id: "hm-trend" }, "📈 추이"),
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

async function fillWeekly(h: H, box: HTMLElement): Promise<void> {
  const w = await getJSON<Weekly>("./data/weekly.json");
  if (!w) {
    box.replaceChildren(h("h2", { id: "hm-week" }, "📅 최근 7일 정리"), h("p", { class: "muted" }, "아직 정리가 없어요 (내일 브리핑부터 만들어져요)."));
    return;
  }
  onWeekly?.(w);
  const md = (d: string) => d.slice(5).replace("-", "/");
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
  const heat = topicsHeat(h, w.topics);
  box.replaceChildren(h("h2", { id: "hm-week" }, "📅 최근 7일 정리"), ...parts.filter((x): x is Node => x != null), ...(heat ? [heat] : []));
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
