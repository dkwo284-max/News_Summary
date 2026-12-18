// 한국 탭 '부동산' 칩 위: 서울 25개 구 아파트 매매·전세·월세가 오르는지 내리는지 (자료: seoul-housing.json, scripts/seoul_housing.py)
// 국토교통부 실거래가 → 구·월별 전용 84㎡ 환산 중간값 → 최근 3개월 vs 직전 3개월 / 1년 전 같은 3개월. 화면은 regionmap.ts
// 단기 보기(quick, 매일 갱신): 최근 4주 거래를 같은 단지·같은 면적형의 직전 12주와 비교 + 서울 전체 주간 흐름
import { md, regionMap, ym, ymFull, type H, type KindCfg, type QVal, type QuickCfg, type Trend } from "./regionmap";

type Kind = "trade" | "jeonse" | "wolse";
interface Gu { code: string; ko: string; trade: Trend; jeonse: Trend; wolse: Trend }
interface Quick {
  asof: string; recent: [string, string]; base: [string, string]; min_n: number; ci: number;
  gu: Record<string, Record<Kind, QVal>>; seoul: Record<Kind, QVal>;
  weeks: { s: string; e: string; prov: boolean }[]; wbase: [string, string]; line: Record<Kind, QVal[]>;
}
export interface Seoul {
  updated: string; months: string[]; recent: string[]; prev: string[]; provisional: string; flat_band: number; min_n: number; area?: [number, number]; conv?: number;
  gu: Gu[]; summary: Record<Kind, { up: number; down: number; flat: number }>; sources: { label: string; url: string }[]; warnings?: string[];
  quick?: Quick;
}

// 서울 지도 모양 타일 배치 [열, 행] — 한강 위 0~2행, 아래 3~4행
const POS: Record<string, [number, number]> = {
  은평구: [1, 0], 강북구: [3, 0], 도봉구: [4, 0], 노원구: [5, 0],
  서대문구: [1, 1], 종로구: [2, 1], 성북구: [3, 1], 동대문구: [4, 1], 중랑구: [5, 1],
  강서구: [0, 2], 마포구: [1, 2], 중구: [2, 2], 용산구: [3, 2], 성동구: [4, 2], 광진구: [5, 2], 강동구: [6, 2],
  양천구: [0, 3], 영등포구: [1, 3], 동작구: [2, 3], 서초구: [3, 3], 강남구: [4, 3], 송파구: [5, 3],
  구로구: [0, 4], 금천구: [1, 4], 관악구: [2, 4],
};

let cache: Promise<Seoul | null> | null = null;
export function loadSeoul(): Promise<Seoul | null> {
  cache ??= fetch("./data/seoul-housing.json", { cache: "no-cache" }).then((r) => (r.ok ? (r.json() as Promise<Seoul>) : null)).catch(() => null);
  return cache;
}

const won = (k: Kind) => (v: number | null) =>
  v == null ? "–" : k === "wolse" ? `${Math.round(v)}만 원` : v >= 10000 ? `${(v / 10000).toFixed(v >= 100000 ? 1 : 2)}억` : `${Math.round(v).toLocaleString()}만`;

export function seoulView(h: H, d: Seoul): HTMLElement {
  const band = d.flat_band ?? 0.5;
  const kind = (key: Kind, label: string, chip: string, unit: string, tileUnit: string): KindCfg =>
    ({ key, label, chip, unit, tileUnit, fmt: won(key), band, steps: [2, 4], nText: (n) => `최근 3개월 거래 ${n}건` });
  const q = d.quick;
  const range = (r: [string, string]) => `${md(r[0])}~${md(r[1])}`;
  const quick: QuickCfg | undefined = q && {
    label: "⚡ 최근 4주", range: range(q.recent), baseRange: range(q.base), steps: [1, 3], minN: q.min_n,
    areas: q.gu, whole: q.seoul, weeks: q.weeks, wbase: range(q.wbase), line: q.line,
    hint: "👆 구를 누르면 매매·전세·월세의 최근 4주 변화와 90% 범위가 나와요.",
    notes: [
      `최근 4주(${range(q.recent)}) 거래 하나하나를 같은 단지·같은 면적형(전용면적 정수 부분이 같은 집)의 직전 12주(${range(q.base)}) 거래 중간값과 비교해요. 단지마다 변화율의 가운데 값을 내고, 구 안에서는 단지들의 20% 절사 평균(위아래 20%씩 빼고 평균)을 보여줘요. 비싼 단지·싼 단지 중 어느 쪽이 많이 거래됐는지에 덜 흔들려요.`,
      `90% 범위가 0을 걸치면 '뚜렷하지 않음'(회색)이에요 — 오르내림이 우연한 흔들림과 구별되지 않는다는 뜻이지 그대로라는 뜻은 아니에요. 비교된 단지가 ${q.min_n}곳 미만이면 판정하지 않아요.`,
      "계약 후 30일 안에 신고하면 되니 최근 4주 숫자는 아직 늘어나는 중인 잠정치예요. 매일 아침(한국 06:41) 다시 계산해요.",
      `직전 12주에 같은 단지·같은 면적형 거래가 없던 단지(신축 첫 거래 등)는 비교에서 빠져요. 매매는 해제·직거래를, 전월세는 갱신 계약을 빼고${d.conv ? `, 월세는 보증금에 연 ${+(d.conv * 100).toFixed(1)}%를 적용해 더한 환산 월세로` : ""} 비교해요.`],
  };
  return regionMap(h, {
    title: "🏙 서울 25개 구 아파트 — 오르나 내리나", meta: `실거래 ${ymFull(d.recent[0])}~${ymFull(d.recent[2])}${q ? ` · 최근 4주 ~${md(q.asof)}` : ""}`,
    place: "서울", noun: "구", deal: "거래", cmp: "chg3",
    kinds: [kind("trade", "매매", "🏠 매매", "84㎡ 환산 매매가", "84㎡ 환산"), kind("jeonse", "전세", "🔑 전세", "84㎡ 환산 전세 보증금", "84㎡ 환산 보증금"),
      kind("wolse", "월세", "💵 월세", d.conv ? "84㎡ 환산 월세(보증금 포함)" : "84㎡ 환산 월세", "84㎡ 환산")],
    areas: d.gu.map((g) => ({ code: g.code, ko: g.ko, t: { trade: g.trade, jeonse: g.jeonse, wolse: g.wolse } })),
    pos: Object.fromEntries(d.gu.map((g) => [g.code, POS[g.ko] ?? [0, 0]])), cols: 7,
    divider: { row: 3, cls: "river" },
    short: (a) => (a.ko === "중구" ? "중구" : a.ko.replace(/구$/, "")),
    recent: d.recent, prev: d.prev, span: "15개월",
    hint: "👆 구를 누르면 매매·전세·월세 15개월 흐름이 나와요.",
    na: ["거래 적음", "거래 적어 판정 없음"],
    quad: { x: "trade", y: "jeonse", title: "🧭 매매와 전세가 같은 방향인가",
      note: "오른쪽 위(빨강 바탕)는 매매·전세가 함께 오르는 구, 왼쪽 아래(파랑 바탕)는 함께 내리는 구예요. 전세만 오르면 매매가 대비 전세 비율이 높아지는 쪽이에요. 점을 누르면 그 구를 자세히 봐요." },
    notes: [
      d.area
        ? `값은 그 구에서 그 기간에 신고된 전용 ${d.area[0]}~${d.area[1]}㎡ 아파트 거래(매매는 해제·직거래 빼고, 전월세는 갱신 계약 빼고)를 84㎡로 환산한 중간값이에요(${d.conv ? `월세는 보증금에 연 ${+(d.conv * 100).toFixed(1)}%를 적용해 더한 환산 월세 — 보증금이 큰 반전세와 같은 잣대로 비교하려는 가정값` : "월세는 보증금 크기와 상관없이 월세 금액만"}). 3개월 묶음은 달마다 낸 중간값의 가운데 값이라 한 달에 몰린 일괄 계약에 덜 흔들려요. 3개월 거래가 ${d.min_n}건 미만이면 판정하지 않아요.`
        : `값은 그 구에서 그 기간에 신고된 아파트 거래를 전용 84㎡로 환산한 중간값이에요(월세는 보증금 크기와 상관없이 월세 금액만). 3개월 거래가 ${d.min_n}건 미만이면 판정하지 않아요.`,
      `±${band}% 안은 보합으로 봐요. 실거래는 어떤 단지가 거래됐는지에 따라 흔들리니, 한두 달보다 3개월 묶음과 1년 비교를 같이 보세요.`,
      `${ym(d.provisional)} 숫자는 잠정이에요 — 계약 후 30일 안에 신고하면 되니 아직 늘어나는 중이에요.`],
    quick, remember: "seoul-housing:cmp",
    updated: d.updated.slice(0, 10), sources: d.sources,
  });
}
