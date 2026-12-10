// 🔖 저장한 기사 — 사람별 숫자 4자리 코드로 따로 저장 (기기 사이에도 이어짐).
// 저장·삭제·보기 때마다 코드를 물어본다. 서버(English Trainer 의 appstate, app=dailybrief)에는 코드 원문이 아니라
// 암호화한 값(해시)만 키로 남고, 목록에는 기사 제목·링크·날짜만 담는다. 코드는 이 기기에 남기지 않는다(화면을 닫으면 다시 물어봄).
import type { Item } from "./types";
import { loadSaved, type Saved } from "./news-tools";

const ET = "https://english-trainer.gundog0109.workers.dev";
const LOCAL_KEY = "daily-brief:saved";   // 예전(코드 없이 이 기기에만) 저장 목록
const CODE_RE = /^\d{4}$/;
const MAX = 200;

/** 지금 화면에서 보고 있는 사람(코드)과 그 목록 — 메모리에만 */
let viewing: { code: string; list: Saved[] } | null = null;
export const savedViewing = (): { code: string; list: Saved[] } | null => viewing;
export const closeSavedView = (): void => { viewing = null; };
/** 지금 열어 둔 코드 목록에 있는 기사인가 (목록을 안 열었으면 이번 화면에서 저장한 기사만) */
const justSaved = new Set<string>();
export const isSavedNow = (id: string): boolean => (viewing ? viewing.list.some((x) => x.id === id) : justSaved.has(id));

async function call(code: string, method: "GET" | "PUT", list?: Saved[]): Promise<Saved[]> {
  const r = await fetch(`${ET}/api/appstate?app=dailybrief`, {
    method, cache: "no-store",
    headers: { "x-code": code, ...(list ? { "content-type": "application/json" } : {}) },
    body: list ? JSON.stringify({ v: 1, saved: list.slice(0, MAX) }) : undefined,
  });
  const d = (await r.json().catch(() => ({}))) as { state?: { saved?: Saved[] } | null; error?: string };
  if (!r.ok) throw new Error(r.status === 429 ? "잠시 뒤 다시 시도해 주세요 (시도가 많아요)" : d.error || `서버 ${r.status}`);
  return method === "GET" ? (Array.isArray(d.state?.saved) ? d.state!.saved! : []) : list!;
}

/** 숫자 4자리 코드 입력 창. 취소하면 null */
export function askCode(title: string, note = ""): Promise<string | null> {
  return new Promise((resolve) => {
    const dlg = document.createElement("dialog");
    dlg.className = "code-dlg";
    dlg.innerHTML = `<form method="dialog"><h2></h2><p class="muted code-note"></p>
      <input class="code-in" type="password" inputmode="numeric" pattern="[0-9]*" maxlength="4" autocomplete="off" aria-label="숫자 4자리 코드" placeholder="••••">
      <p class="code-err" role="alert"></p>
      <div class="code-row"><button type="button" class="code-cancel">취소</button><button type="submit" class="code-ok">확인</button></div></form>`;
    dlg.querySelector("h2")!.textContent = title;
    dlg.querySelector(".code-note")!.textContent = note || "내 숫자 4자리 코드를 넣어 주세요. 코드마다 저장 목록이 따로예요.";
    const inp = dlg.querySelector<HTMLInputElement>(".code-in")!, err = dlg.querySelector<HTMLElement>(".code-err")!;
    let done = false;
    const finish = (v: string | null) => { if (done) return; done = true; dlg.close(); dlg.remove(); resolve(v); };
    inp.addEventListener("input", () => { inp.value = inp.value.replace(/\D/g, "").slice(0, 4); err.textContent = ""; });
    dlg.querySelector("form")!.addEventListener("submit", (e) => {
      e.preventDefault();
      if (!CODE_RE.test(inp.value)) { err.textContent = "숫자 4자리를 넣어 주세요"; inp.focus(); return; }
      finish(inp.value);
    });
    dlg.querySelector(".code-cancel")!.addEventListener("click", () => finish(null));
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); finish(null); });
    document.body.append(dlg);
    dlg.showModal();
    inp.focus();
  });
}

function toast(msg: string): void {
  const t = document.createElement("div");
  t.className = "code-toast"; t.setAttribute("role", "status"); t.textContent = msg;
  document.body.append(t);
  setTimeout(() => t.remove(), 2600);
}

/** 기사 카드의 저장 버튼: 코드를 받아 그 사람 목록에 넣거나(없으면) 뺀다(있으면). 돌려주는 값: 저장됨 true / 삭제됨 false / 취소·실패 null */
export async function toggleSavedByCode(item: Item, date: string, section: string): Promise<boolean | null> {
  const code = await askCode(isSavedNow(item.id) ? "🔖 저장 삭제" : "🔖 기사 저장");
  if (!code) return null;
  try {
    const list = await call(code, "GET");
    const has = list.some((x) => x.id === item.id);
    const next = has ? list.filter((x) => x.id !== item.id)
      : [{ id: item.id, title: item.title_ko, url: item.sources[0]?.url ?? "", date, section, at: new Date().toISOString() }, ...list];
    await call(code, "PUT", next);
    if (has) justSaved.delete(item.id); else justSaved.add(item.id);
    if (viewing?.code === code) viewing = { code, list: next };   // 저장만 했으면 목록은 열지 않는다(같은 기기를 쓰는 다른 사람에게 안 보이게)
    toast(has ? "저장한 기사에서 삭제했어요" : "저장했어요 · 홈의 '저장한 기사'에서 코드로 볼 수 있어요");
    return !has;
  } catch (e) {
    toast(`저장하지 못했어요 — ${(e as Error).message}`);
    return null;
  }
}

/** 홈 카드: 코드를 받아 그 사람 목록을 불러온다 */
export async function openSavedByCode(): Promise<boolean> {
  const code = await askCode("🔖 저장한 기사 보기");
  if (!code) return false;
  try {
    viewing = { code, list: await call(code, "GET") };
    return true;
  } catch (e) {
    toast(`불러오지 못했어요 — ${(e as Error).message}`);
    return false;
  }
}

/** 홈 카드의 삭제: 다시 코드를 확인하고 그 코드 목록에서 뺀다 */
export async function removeSavedByCode(id: string): Promise<boolean> {
  const code = await askCode("🔖 저장 삭제", "삭제하려면 이 목록의 숫자 4자리 코드를 다시 넣어 주세요.");
  if (!code) return false;
  try {
    const list = await call(code, "GET");
    if (!list.some((x) => x.id === id)) { toast("이 코드에 저장된 기사가 아니에요"); return false; }
    const next = list.filter((x) => x.id !== id);
    await call(code, "PUT", next);
    viewing = { code, list: next };
    toast("삭제했어요");
    return true;
  } catch (e) {
    toast(`삭제하지 못했어요 — ${(e as Error).message}`);
    return false;
  }
}

/** 예전에 이 기기에만(코드 없이) 저장한 기사 */
export const localSaved = (): Saved[] => loadSaved();
/** 이 기기의 예전 저장 목록을 코드로 옮기고 이 기기에서는 지운다 */
export async function moveLocalToCode(): Promise<boolean> {
  const local = loadSaved();
  if (!local.length) return false;
  const code = await askCode("🔖 이 기기 저장 기사 옮기기", `이 기기에만 저장된 기사 ${local.length}개를 내 숫자 4자리 코드 목록으로 옮겨요.`);
  if (!code) return false;
  try {
    const list = await call(code, "GET");
    const have = new Set(list.map((x) => x.id));
    const next = [...list, ...local.filter((x) => !have.has(x.id))].sort((a, b) => (b.at || "").localeCompare(a.at || ""));
    await call(code, "PUT", next);
    try { localStorage.removeItem(LOCAL_KEY); } catch { /* 무시 */ }
    viewing = { code, list: next };
    toast(`${local.length}개를 옮겼어요`);
    return true;
  } catch (e) {
    toast(`옮기지 못했어요 — ${(e as Error).message}`);
    return false;
  }
}
