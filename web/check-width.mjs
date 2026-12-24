// 폰에서 화면 크기가 변하지 않는지 확인: 모든 탭·칩을 열고, 접힌 것을 펴고, 버튼을 하나씩 눌러 보며
// ① 화면 폭보다 넓어지는 조각(폰 브라우저가 화면 전체를 줄여 보여 줌) ② 누르면 크기가 달라지는 버튼 ③ 16px 보다 작은 입력·선택 칸(아이폰이 누를 때 확대)을 적는다.
// 쓰는 법: npm run build && node check-width.mjs [폭 390] [ko|en] [글자 배율 1] [/ 또는 /leisure.html]   (playwright 가 깔린 곳에서. 밖으로 요청하지 않음)
import { createRequire } from "node:module";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const HERE = dirname(fileURLToPath(import.meta.url)), ORG = "https://check.invalid";
const [W = "390", LANG = "ko", FS = "1", PAGE = "/"] = process.argv.slice(2);
const MIME = { html: "text/html", js: "text/javascript", css: "text/css", json: "application/json", svg: "image/svg+xml", png: "image/png" };
const b = await chromium.launch(), wide = new Map(), sized = new Map(), small = new Set();
let clicks = 0;

/** 지금 화면에서 버튼을 하나씩 누르며 재는 일 (브라우저 안에서 돈다) */
const sweep = async (limit) => {
  const d = document.documentElement, out = [], size = [], tiny = [], done = new Set(), per = {}, wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const nm = (e) => String((e.className?.baseVal ?? e.className) || e.tagName).slice(0, 30), txt = (e) => (e.getAttribute("aria-label") || e.textContent).trim().slice(0, 24);
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const over = () => {
    const w = [];
    for (const e of document.querySelectorAll("main *, header *")) {
      if ((e.children.length && !(e instanceof SVGSVGElement)) || e.ownerSVGElement || e.closest(".sr-only,.leaflet-container")) continue;
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height || (r.right <= d.clientWidth + 1 && r.left >= -1)) continue;
      let inside = false;   // 옆으로 미는 줄 안의 조각은 괜찮다 (main 이 자르는 것은 문제로 본다)
      for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) { const c = getComputedStyle(p); if ((p.tagName !== "MAIN" && c.overflowX !== "visible") || c.position === "fixed") { inside = true; break; } }
      if (!inside) w.push(`${nm(e)} ${Math.round(r.left)}~${Math.round(r.right)}`);
    }
    const o = d.scrollWidth - d.clientWidth;
    return (o > 0 ? `화면 +${o}px ` : "") + [...new Set(w)].slice(0, 3).join(" ; ");
  };
  const next = () => {
    for (const e of document.querySelectorAll("main button:not([disabled]), main [role=button], main select")) {
      if (!seen(e) || e.closest(".tabchips")) continue;
      const c = `${nm(e)}|${nm(e.parentElement)}`, k = `${c}|${txt(e)}`;
      if (done.has(k) || (per[c] || 0) >= 4) continue;
      done.add(k); per[c] = (per[c] || 0) + 1; return e;
    }
    return null;
  };
  let last = over(), n = 0;
  if (last) out.push(["열었을 때", last]);
  document.querySelectorAll("main details:not([open])").forEach((x) => { x.open = true; }); await wait(200);
  let o = over(); if (o && o !== last) out.push(["접힌 것을 펴면", o]); last = o;
  if (matchMedia("(pointer: coarse)").matches) for (const e of document.querySelectorAll('select, textarea, input:not([type="checkbox"]):not([type="radio"]):not([type="range"])')) if (seen(e) && parseFloat(getComputedStyle(e).fontSize) < 16) tiny.push(`${e.tagName.toLowerCase()} ${e.id || nm(e)} ${getComputedStyle(e).fontSize}`);
  for (let e; n < limit && (e = next()); n++) {
    const t = txt(e), k = nm(e), a = e.getBoundingClientRect();
    if (e.tagName === "SELECT") for (const x of [...e.options].slice(0, 6)) { e.value = x.value; e.dispatchEvent(new Event("change", { bubbles: true })); await wait(40); } else if (e.click) e.click(); else e.dispatchEvent(new MouseEvent("click", { bubbles: true }));   // 지도 조각(SVG)은 click() 이 없음
    await wait(70); o = over(); if (o && o !== last) out.push([`'${t}' 누르면`, o]); last = o;
    if (e.isConnected && seen(e) && e.tagName !== "SELECT" && txt(e) === t) { const z = e.getBoundingClientRect(), dw = Math.abs(z.width - a.width), dh = Math.abs(z.height - a.height); if ((dw > .3 && dw < 12) || (dh > .3 && dh < 6)) size.push([k, `'${t}' 폭 ${(z.width - a.width).toFixed(1)} 높이 ${(z.height - a.height).toFixed(1)}`]); }
    document.querySelector("dialog[open]")?.close();
  }
  return { out, size, tiny, n };
};

async function run(tabs) {
  const ctx = await b.newContext({ viewport: { width: +W, height: 780 }, isMobile: true, hasTouch: true, serviceWorkers: "block", locale: "ko-KR", timezoneId: "Pacific/Auckland" });
  const page = await ctx.newPage(); let up = false;
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (up && r.request().isNavigationRequest() && r.request().frame() === page.mainFrame()) return r.abort("aborted");
    if (u.origin !== ORG) return r.abort();
    const f = u.pathname.endsWith("/") ? u.pathname + "index.html" : decodeURIComponent(u.pathname), p = [join(HERE, "dist", f), join(HERE, "public", f)].find((x) => existsSync(x));
    return p ? r.fulfill({ status: 200, contentType: MIME[p.split(".").pop()] || "application/octet-stream", body: readFileSync(p) }) : r.fulfill({ status: 404, body: "" });
  });
  await page.addInitScript((s) => { localStorage.setItem("daily-brief:settings", JSON.stringify({ fontScale: +s })); window.open = () => null; }, FS);
  await page.goto(`${ORG}${PAGE}?lang=${LANG}`, { waitUntil: "load" }); await page.waitForTimeout(1300); up = true;
  const TAB = "[role=tablist] [role=tab]", chips = () => page.evaluate(() => [...(document.querySelector("main .chips")?.querySelectorAll(".chip") ?? [])].map((c) => c.textContent.trim()));
  for (const i of tabs) {
    const open = async (j) => { await page.evaluate(([q, i]) => document.querySelectorAll(q)[i]?.click(), [TAB, i]); await page.waitForTimeout(450); if (j != null) { await page.evaluate((j) => document.querySelector("main .chips")?.querySelectorAll(".chip")[j]?.click(), j); await page.waitForTimeout(350); } };
    await open(); const name = await page.evaluate(([q, i]) => document.querySelectorAll(q)[i]?.textContent.trim() ?? "", [TAB, i]), cs = await chips();
    for (let j = 0; j < Math.max(1, cs.length); j++) {
      await open(cs.length ? j : null); const r = await page.evaluate(sweep, 45), at = name + (cs[j] ? `›${cs[j]}` : "");
      clicks += r.n; r.out.forEach(([k, v]) => wide.set(`${at} | ${k}`, v)); r.size.forEach(([k, v]) => sized.has(k) || sized.set(k, `${at} ${v}`)); r.tiny.forEach((x) => small.add(`${at} ${x}`));
    }
  }
  await ctx.close();
}

await Promise.all((PAGE === "/" ? [[0, 7, 6], [1, 5], [2], [3, 4]] : [[0, 1], [2], [3], [4]]).map(run));
await b.close();
const bad = wide.size + sized.size + small.size;
console.log(`${PAGE} 폭 ${W} ${LANG} 글자 ${FS}: 버튼 ${clicks}번 누름 → ${bad ? `문제 ${bad}건` : "문제 없음"}`);
for (const [k, v] of wide) console.log("  넓어짐:", k, "→", v);
for (const [k, v] of sized) console.log("  크기 변함:", k, v);
for (const x of small) console.log("  작은 입력 칸:", x);
process.exitCode = bad ? 1 : 0;
