// 기사 카드: 접힌 모양은 배지·시간 / 제목과 요약(합쳐서 폰 네 줄, 넓은 화면 세 줄) / 도구 한 줄이고 높이가 모두 같다. 제목이나 요약을 누르면 그 자리에서 펼쳐진다.
// 펼치거나 원문을 열면 '읽음'이 된다(이 기기에만 저장). 홈의 '오늘 핵심 3'도 같은 펼친 내용과 도구를 쓴다.
import { placeLabel, vaguePlace } from "./crimemap";
import { eduTopic, englishPanel, isFollowed, toggleFollow } from "./news-tools";
import { isSavedNow, toggleSavedByCode } from "./saved";
import type { Item } from "./types";
import { EN, icon, isRead, md, relTime, safeUrl, setRead, shareLink, sourceName, toast, type H } from "./ui";

export type Region = "kr" | "nz";
export const IMPACT_LABEL = { high: "높음", medium: "보통", low: "낮음", none: "없음" } as const;
const ext = { target: "_blank", rel: "noopener noreferrer" };

export const impactBadge = (h: H, it: Item): HTMLElement | null =>
  it.impact && it.impact.level !== "none" ? h("span", { class: `impact-badge ${it.impact.level}` }, `영향 ${IMPACT_LABEL[it.impact.level]}`) : null;

/** 출처: 첫 곳은 바로 열리는 링크, 나머지는 '외 N곳'을 누르면 아래 줄에 펼침 */
export function sourceRow(h: H, it: Item, onOpen: () => void): { row: HTMLElement; list: HTMLElement | null } {
  const link = (s: { name: string; url: string }, arrow: string): HTMLElement => {
    if (!/^https?:\/\//i.test(s.url)) return h("span", { class: "nc-src", "data-noi18n": "" }, sourceName(s.name));
    const a = h("a", { class: "nc-src", href: safeUrl(s.url), ...ext }, h("span", { "data-noi18n": "" }, sourceName(s.name)), h("i", { "aria-hidden": "true" }, arrow));
    a.addEventListener("click", onOpen);
    return a;
  };
  const [first, ...rest] = it.sources;
  const row = h("div", { class: "nc-srcs" }, first ? link(first, "›") : null);
  if (!rest.length) return { row, list: null };
  const list = h("div", { class: "nc-list" }, ...rest.map((s) => link(s, "↗")));
  list.hidden = true;
  const more = h("button", { type: "button", class: "nc-n", "aria-expanded": "false", ...(EN ? {} : { title: rest.map((s) => sourceName(s.name)).join(", ") }) }, `외 ${rest.length}곳`);
  more.addEventListener("click", () => { list.hidden = !list.hidden; more.setAttribute("aria-expanded", String(!list.hidden)); });
  row.append(more);
  return { row, list };
}

/** 도구 한 줄: 출처 · 영어로 익히기 · 팔로우 · 저장 · 공유. 아래로 펼치는 것(다른 출처·영어)은 after 에 담아 함께 돌려준다 */
export function toolRow(h: H, it: Item, o: { region: Region; date: string; label?: string; onOpen: () => void }): { row: HTMLElement; after: HTMLElement } {
  const { row: srcs, list } = sourceRow(h, it, o.onOpen);
  const after = h("div", { class: "nc-after" }, list);
  const tool = (label: string, inner: Node, attrs: Record<string, string> = {}) => h("button", { type: "button", class: "nc-i", "aria-label": label, title: label, ...attrs }, inner);
  const row = h("div", { class: "nc-tl" }, srcs);

  const en = it.original_title ?? "";
  if (o.region === "nz" && en !== it.title_ko && /[A-Za-z]{3,}/.test(en)) {
    const b = tool("영어로 익히기", h("b", { class: "nc-en", "data-noi18n": "" }, "A가"), { "aria-expanded": "false" });
    let panel: HTMLElement | null = null;
    b.addEventListener("click", () => {
      if (panel) { panel.remove(); panel = null; }
      else {
        panel = englishPanel(en, it.title_ko);
        after.append(panel);
        (panel as HTMLDetailsElement).open = true;
      }
      b.setAttribute("aria-expanded", String(!!panel));
    });
    row.append(b);
  }

  const pin = tool("이 이슈 팔로우", icon("pin"), { "aria-pressed": String(isFollowed(it)) });
  pin.addEventListener("click", () => {
    const on = toggleFollow(it, o.date);
    pin.setAttribute("aria-pressed", String(on));
    toast(on ? "팔로우했어요. 새 기사가 나오면 위에 모아 보여 드려요" : "팔로우를 해제했어요");
  });

  const save = tool("저장", icon("save"), { "aria-pressed": String(isSavedNow(it.id)) });
  save.addEventListener("click", async () => {   // 숫자 4자리 코드를 받아 그 사람 목록에 저장/삭제
    const on = await toggleSavedByCode(it, o.date, o.label ?? "");
    if (on != null) save.setAttribute("aria-pressed", String(on));
  });
  row.append(pin, save);

  const url = it.sources.find((s) => /^https?:\/\//i.test(s.url))?.url;
  if (url) {
    const share = tool("공유", icon("share"));
    share.addEventListener("click", () => void shareLink(it.title_ko, url));
    row.append(share);
  }
  return { row, after };
}

/** 펼친 내용: 요약 전체 · 내게 미치는 영향 · 이슈 흐름 · 원제목 · 고른 이유 · 태그 */
export function articleDetails(h: H, it: Item, region: Region): HTMLElement {
  const box = h("div", { class: "nc-more" }, it.summary_ko.length ? h("ul", { class: "summary" }, ...it.summary_ko.map((s) => h("li", {}, s))) : null);
  const imp = it.impact;
  if (imp && imp.level !== "none") {
    // 내게 미치는 영향: 이유·할 일·지켜볼 것 (이유가 없으면 이민자 관점 문장)
    const why = h("div", { class: `why impact-${imp.level}` },
      h("span", { class: "why-label" }, "내게 미치는 영향 ", h("span", { class: `impact-badge ${imp.level}` }, IMPACT_LABEL[imp.level])),
      h("p", {}, imp.reason || it.why_it_matters || ""));
    if (imp.actions.length) why.append(h("ul", { class: "impact-actions", "aria-label": "할 일" }, ...imp.actions.map((x) => h("li", {}, x))));
    if (imp.watch) why.append(h("p", { class: "impact-watch" }, h("strong", {}, "지켜볼 것 "), imp.watch));
    box.append(why);
  } else if (imp) {
    box.append(h("p", { class: "impact-none" }, `내 상황 영향 거의 없음${imp.reason ? ` · ${imp.reason}` : ""}`));
  } else if (region === "nz" && it.why_it_matters) {
    box.append(h("div", { class: "why" }, h("span", { class: "why-label" }, "이민자 관점"), h("p", {}, it.why_it_matters)));
  }
  if (it.timeline?.length) {
    // 이 이슈의 흐름: 지난 브리핑의 같은 이슈 보도 (오래된 순) + 이번에 달라진 점
    box.append(h("details", { class: "thread" },
      h("summary", {}, `🧵 이 이슈의 흐름 ${it.timeline.length + 1}건`, it.changed ? h("span", { class: "tl-changed" }, `달라진 점: ${it.changed}`) : null),
      h("ol", { class: "timeline" },
        ...it.timeline.map((t) => h("li", {}, h("span", { class: "tl-date" }, md(t.date)),
          /^https?:/.test(t.url) ? h("a", { href: safeUrl(t.url), ...ext }, t.title_ko) : t.title_ko)),
        h("li", { class: "tl-now" }, h("span", { class: "tl-date" }, "오늘"), it.title_ko))));
  }
  if (it.original_title && it.original_title !== it.title_ko) box.append(h("p", { class: "orig", lang: region === "nz" ? "en" : "ko" }, it.original_title));
  // 고른 이유: AI 가 매긴 4축(관련·범위·새로움·쓸모) 중 강한 축 — 왜 이 기사가 실렸는지
  if (it.pick) box.append(h("p", { class: "pick" }, h("span", { class: "pick-label" }, "고른 이유"), it.pick));
  if (it.tags.length) box.append(h("ul", { class: "tags", "aria-label": "태그" }, ...it.tags.map((t) => h("li", {}, `#${t}`))));
  return box;
}

/** 치안 기사의 장소 한 마디. 구체적인 장소가 없으면 추측한 동네를 보여 주지 않는다 */
function placeOf(h: H, it: Item): HTMLElement | null {
  const inc = it.incident;
  if (!inc || !(inc.suburb || inc.location || inc.precision)) return null;
  const el = (text: string, title: string, sure = true) => h("span", { class: `nc-place${sure ? "" : " muted"}`, title }, `📍 ${text}`);
  if (inc.precision) return el(placeLabel(inc, true), inc.precision === "exact" ? inc.location : `${placeLabel(inc)}${inc.location ? ` · ${inc.location}` : ""}`, inc.precision === "exact");
  if (!vaguePlace(inc.location)) return el(inc.suburb || inc.location, inc.location);
  if (!/^(auckland( central)?)?$/i.test(inc.suburb)) return el(inc.suburb, inc.location);
  return el("위치 미공개", "기사에 구체적인 장소가 없어요", false);
}

export interface CardOpts {
  region: Region;
  date: string;          // 지금 보는 브리핑 날짜 (저장·팔로우에 적음)
  label?: string;        // 섹션 이름 (검색 결과·여러 탭이 섞인 목록에서만)
  alert?: boolean;       // 오늘의 이민 알림에 오른 기사
  edu?: boolean;         // 교육 기사면 주제 배지
  near?: string[];       // 관심 동네·학교가 나온 기사
  open?: boolean;        // 처음부터 펼침 (보기 설정 '자세히')
}
export function articleCard(h: H, it: Item, o: CardOpts): HTMLElement {
  const meta = h("div", { class: "nc-mt" });
  const badge = impactBadge(h, it);
  if (badge) meta.append(badge);
  if (o.alert) meta.append(h("span", { class: "nc-tag" }, "🚨 알림"));
  if (o.label) meta.append(h("span", { class: "sec-label" }, o.label));
  if (o.edu) { const t = eduTopic(it); meta.append(h("span", { class: "edu-badge", style: `--c:${t.color}` }, `${t.icon} ${t.label}`)); }
  const when = it.carried_from ? "" : relTime(it.published_at);
  if (it.carried_from) meta.append(h("span", { class: "carried", title: "오늘은 새 소식이 없어 최근 소식을 보여줍니다" }, `지난 소식 ${md(it.carried_from)}`));
  else if (when) meta.append(h("span", {}, when));
  if (o.region === "nz" && it.tone === "positive") meta.append(h("span", { title: "개장·개통·성과·지원 확대처럼 반가운 소식" }, h("span", { "aria-hidden": "true" }, "🌱"), h("span", { class: "sr-only" }, "좋은 소식")));
  // 장소는 맨 뒤에서 남은 자리만 쓴다 (길면 …)
  if (o.near?.length) meta.append(h("span", { class: "nc-place near", title: o.near.join(", ") }, `📍 ${o.near.join(", ")}`));
  else { const pl = placeOf(h, it); if (pl) meta.append(pl); }
  const undo = h("button", { type: "button", class: "nc-rd", title: "누르면 읽음 표시를 지워요" }, "✓ 읽음");
  meta.append(undo, h("span", { class: "nc-chev", "aria-hidden": "true" }, icon("down")));

  // 접힌 카드는 높이가 모두 같다: 제목과 요약을 합쳐 정해진 줄 수만 보여 준다(.nc-x). <button> 안의 글은 줄 수를 세지 못해 span 으로 둔다
  const btn = h("span", { role: "button", tabindex: "0", class: "nc-tb", "aria-expanded": "false" }, it.title_ko);
  btn.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); btn.click(); } });
  const top = h("div", { class: "nc-top" }, meta, h("div", { class: "nc-x" }, h("h3", { class: "nc-t" }, btn), it.summary_ko[0] ? h("p", { class: "nc-s" }, it.summary_ko[0]) : null));
  const art = h("article", { class: `nc${it.impact && it.impact.level !== "none" ? ` imp-${it.impact.level}` : ""}` }, top);
  const paintRead = () => { const on = isRead(it.id); art.classList.toggle("read", on); undo.hidden = !on; };
  const seen = () => { setRead(it.id, true); paintRead(); };
  undo.addEventListener("click", () => { setRead(it.id, false); paintRead(); });

  const { row, after } = toolRow(h, it, { region: o.region, date: o.date, label: o.label, onOpen: seen });
  let more: HTMLElement | null = null;   // 처음 펼칠 때 만든다 (한 탭에 기사가 20건 안팎이라 미리 만들면 무거움)
  const setOpen = (on: boolean) => {
    if (on && !more) { more = articleDetails(h, it, o.region); top.after(more); }
    if (more) more.hidden = !on;
    art.classList.toggle("open", on);
    btn.setAttribute("aria-expanded", String(on));
  };
  top.addEventListener("click", (e) => {
    if ((e.target as HTMLElement).closest(".nc-rd")) return;
    const sel = getSelection();
    if (sel && !sel.isCollapsed && top.contains(sel.anchorNode)) return;   // 글자를 드래그해 고르는 중
    const on = !art.classList.contains("open");
    setOpen(on);
    if (on) seen();
  });
  art.append(row, after);
  if (o.open) setOpen(true);
  paintRead();
  return art;
}
