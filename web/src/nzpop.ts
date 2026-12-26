// 뉴질랜드 지역 목록은 인구 많은 순서 (Stats NZ 2023 인구총조사, scripts/nz_pop.py 가 만든 nz-pop.json)
import POP from "./nz-pop.json";

const A = POP.areas as Record<string, number>, R = POP.regions as Record<string, number>;
/** 지도 키(ta:…·lb:…)가 있는 목록용 */
export const byPop = (a: { k: string }, b: { k: string }): number => (A[b.k] ?? 0) - (A[a.k] ?? 0);
/** 렌트 자료의 지역 이름("Manawatu-Wanganui Region")용. Stats NZ 는 Whanganui 로 적음 */
export const regionPop = (name: string): number => R[name.toLowerCase().replace(/ region$/, "").replace(/[^a-z]/g, "").replace("wanganui", "whanganui")] ?? 0;
