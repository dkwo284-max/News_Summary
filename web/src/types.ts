export interface Source {
  name: string;
  url: string;
}

export interface Item {
  id: string;
  title_ko: string;
  summary_ko: string[];
  why_it_matters?: string;
  tags: string[];
  importance: number;
  sources: Source[];
  original_title?: string;
  published_at?: string | null;
  radar?: number;
  incident?: { severity: string; crime: string; location: string; suburb: string; precision?: "exact" | "suburb" | "region" | "none"; region?: string }; // 오클랜드 사건 위치(AI 가 기사에서 뽑음)
  impact?: { level: "high" | "medium" | "low" | "none"; reason: string; actions: string[]; watch: string }; // 내게 미치는 영향
  timeline?: { date: string; title_ko: string; url: string; id?: string }[]; // 이 이슈의 지난 보도 (오래된 순)
  changed?: string; // 지난 보도와 달라진 점
  figure?: { v: string; l: string }; // 오늘의 숫자: 기사 핵심 수치와 그 뜻
  carried_from?: string; // 그날 새 소식이 없어 최근 브리핑에서 이어 온 기사
  tone?: "positive" | "neutral" | "negative"; // AI 논조 — positive 면 '좋은 소식' 표시 (2026-12-09~)
  axes?: number[]; // AI 4축 [관련, 범위, 새로움, 쓸모] 각 0~3 (2026-12-10~)
  pick?: string; // 카드의 '고른 이유' 한 줄 (4축에서 강한 축, 영어 화면은 pick_en)
}

/** 날씨 특보: 뉴스 목록 대신 날씨 카드에 한 줄 (2026-12-09~). auckland = 오클랜드 지역 특보 */
export interface WeatherAlert {
  id?: string;
  title_ko: string;
  summary_ko?: string[];
  sources: Source[];
  original_title?: string;
  published_at?: string | null;
  auckland?: boolean;
  rule?: boolean;      // AI 번역이 실패해 규칙으로 옮긴 제목 (영어 원문을 함께 보여 준다)
  title_en?: string;
}

export interface Section {
  label: string;
  briefing: string;
  items: Item[];
  error?: string; // 이 탭의 AI 요약이 실패해 원문으로 표시 중 (자동 복구 대상)
}

export type SectionKey =
  | "kr_society"
  | "kr_economy"
  | "kr_realestate" // 한국 부동산: 정책 변화·가격 동향 (2026-12-13~)
  | "kr_entertainment"
  | "kr_politics"
  | "kr_world" // 세계 탭: 국제 (2026-12-08~)
  | "kr_tech" // 세계 탭: 기술·과학 (2026-12-08~)
  | "nz_national" // 이전 브리핑(10/19 이전) 호환
  | "nz_society"
  | "nz_education"
  | "nz_economy"
  | "nz_politics"
  | "nz_auckland" // 이전 브리핑(10/27 이전) 호환
  | "akl_life"
  | "akl_local" // 동네: 시의회·교통 변경·행사·한인 커뮤니티 (2026-11-26~)
  | "akl_health"
  | "akl_education"
  | "akl_safety"
  | "akl_property"
  | "nz_immigration";

export interface Brief {
  date: string;
  generated_at: string;
  timezone: string;
  sections: Record<SectionKey, Section>;
  extras: {
    nzd_krw: number | null;
    auckland_weather: {
      max: number; min: number; desc: string; code?: number; rain_chance?: number; uv?: number | null; wind?: number | null; rain_hours?: number[];
      days?: { date: string; max: number; min: number; code: number; desc: string; rain_chance?: number | null; uv?: number | null; wind?: number | null; uv_hours?: (number | null)[] }[];
    } | null;
    weather_alerts?: WeatherAlert[];
    processing_times?: { updated_at: string; items: ProcessingItem[] };
    living_costs?: LivingCosts;
    usd_krw?: number | null;
    aud_krw?: number | null;
    jpy100_krw?: number | null;
    btc_usd?: number | null;
    policy_rates?: PolicyRates | null;
  };
  /** 🎧 오늘의 오클랜드·뉴질랜드 5분 브리핑 대본(1인 앵커). source: ai | template */
  podcast?: { date: string; title: string; intro: string; segments: { id: string; region: "akl" | "nz"; title: string; text: string }[]; outro: string; source?: string };
  meta?: {
    mode?: string; failed_feeds?: { id: string; name?: string; error: string }[]; alerts?: Alert[];
    degraded?: boolean; degraded_reason?: string; retries?: number; // AI 요약·선별 실패 → 같은 날 자동 재시도
  };
}

export interface ArchiveIndex {
  dates: string[];
}

export interface ProcessingItem {
  key: string;
  name: string;
  group: string;
  p50: string;
  p90: string;
  pct: number | null;
  sub: string;
  note: string;
  url: string;
  as_of: string;
  status: "ok" | "stale" | "missing";
  trend?: { since: string; prev_p90: string; delta_days: number };
}

export interface Alert {
  kind: "processing" | "radar" | "smc" | "inz";
  text: string;
  url: string;
  points?: string[];   // INZ 규정 변경: 바뀐 내용 핵심 2~3개
  ai?: boolean;        // text 가 AI 요약인지
}

export interface FuelPrice {
  date: string;
  nzd_per_l: number;
  wow_cents?: number;
}

export interface LivingCosts {
  updated_at: string;
  rent?: { month: string; median: number; lower: number | null; upper: number | null; yoy_pct?: number; source: string; url: string } | null;
  fuel?: { source: string; url: string; petrol91?: FuelPrice; petrol95?: FuelPrice; diesel?: FuelPrice } | null;
}

export interface PolicyRate {
  name: string;
  label: string;
  value: number;
  as_of: string;
  changed_on?: string;
  previous?: number;
  year_ago?: number;
  range?: [number, number];
  source: string;
  stale?: boolean;      // 오늘 값을 못 받아 지난 값을 그대로 둔 것 (as_of 기준)
}
export interface PolicyRates {
  updated_at: string;
  rates: Partial<Record<"NZ" | "KR" | "US", PolicyRate>>;
}
