// 환율·날씨 실시간 새로고침: 브라우저에서 무료 공개 API(키 불필요, CORS 허용)를 직접 호출한다.
export interface LiveData {
  fx: number | null;
  fxSource?: string; // "Coinbase 실시간" | "ECB 고시"
  usd?: number | null; // 1 USD = 원
  aud?: number | null; // 1 AUD = 원
  jpy?: number | null; // 100 JPY = 원
  btc?: number | null; // 1 BTC = USD
  weather: { now: number; max: number; min: number; desc: string; rain?: number; uv?: number; uvNow?: number; uvHours?: Record<string, (number | null)[]> } | null;
  weatherAt?: string; // 날씨를 마지막으로 받은 시각 (ISO)
  at: string; // ISO
}

const KEY = "daily-brief:live";

const WMO_KO: Record<number, string> = {
  0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림", 45: "안개", 48: "서리 안개",
  51: "약한 이슬비", 53: "이슬비", 55: "강한 이슬비", 56: "어는 이슬비", 57: "어는 이슬비",
  61: "약한 비", 63: "비", 65: "강한 비", 66: "어는 비", 67: "어는 비",
  71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
  80: "약한 소나기", 81: "소나기", 82: "강한 소나기", 85: "눈 소나기", 86: "강한 눈 소나기",
  95: "뇌우", 96: "우박 동반 뇌우", 99: "강한 우박 뇌우",
};

async function getJSON(url: string): Promise<any> {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(String(res.status));
  return res.json();
}

// 1순위 Coinbase: 분 단위로 갱신되는 실시간 환율 (키 불필요, CORS 허용, 캐시 없음)
// 2순위 frankfurter: 유럽중앙은행(ECB) 고시 환율 — 평일 하루 1번만 바뀜
const FX_SOURCES: { name: string; url: string; pick: (j: any) => unknown }[] = [
  { name: "Coinbase 실시간", url: "https://api.coinbase.com/v2/exchange-rates?currency=NZD", pick: (j) => j?.data?.rates?.KRW },
  { name: "ECB 고시", url: "https://api.frankfurter.dev/v1/latest?base=NZD&symbols=KRW", pick: (j) => j?.rates?.KRW },
  { name: "ECB 고시", url: "https://api.frankfurter.app/latest?from=NZD&to=KRW", pick: (j) => j?.rates?.KRW },
];

async function fetchFx(): Promise<{ value: number; source: string } | null> {
  for (const s of FX_SOURCES) {
    try {
      const v = Number(s.pick(await getJSON(s.url)));
      if (Number.isFinite(v) && v > 0) return { value: Math.round(v * 100) / 100, source: s.name };
    } catch {
      /* 다음 소스 시도 */
    }
  }
  return null;
}

// 1 USD·1 AUD·100 JPY = 원 (Coinbase, 실패 시 ECB 고시), 1 BTC = USD (Coinbase)
async function fetchKrw(base: "USD" | "AUD" | "JPY", per = 1): Promise<number | null> {
  for (const url of [`https://api.coinbase.com/v2/exchange-rates?currency=${base}`, `https://api.frankfurter.dev/v1/latest?base=${base}&symbols=KRW`]) {
    try {
      const j = await getJSON(url);
      const v = Number(j?.data?.rates?.KRW ?? j?.rates?.KRW) * per;
      if (Number.isFinite(v) && v > 0) return Math.round(v * 100) / 100;
    } catch {
      /* 다음 소스 */
    }
  }
  return null;
}

async function fetchBtc(): Promise<number | null> {
  try {
    const v = Number((await getJSON("https://api.coinbase.com/v2/exchange-rates?currency=BTC"))?.data?.rates?.USD);
    return Number.isFinite(v) && v > 0 ? Math.round(v) : null;
  } catch {
    return null;
  }
}

/** Open-Meteo hourly(time: 'YYYY-MM-DDTHH:00') → { 'YYYY-MM-DD': [0시..23시] } */
function hourlyByDay(time?: string[], vals?: (number | null)[]): Record<string, (number | null)[]> | undefined {
  if (!time?.length || !vals?.length) return undefined;
  const out: Record<string, (number | null)[]> = {};
  time.forEach((t, i) => {
    const d = t.slice(0, 10), hr = +t.slice(11, 13);
    (out[d] ??= Array(24).fill(null))[hr] = vals[i] == null ? null : Math.round(vals[i]! * 10) / 10;
  });
  return out;
}

async function fetchWeather(): Promise<LiveData["weather"]> {
  try {
    const j = await getJSON(
      "https://api.open-meteo.com/v1/forecast?latitude=-36.8485&longitude=174.7633" +
        "&current=temperature_2m,weather_code,uv_index&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max,uv_index_max" +
        "&hourly=uv_index&timezone=Pacific%2FAuckland&forecast_days=7",
    );
    return {
      now: Math.round(j.current.temperature_2m),
      max: Math.round(j.daily.temperature_2m_max[0]),
      min: Math.round(j.daily.temperature_2m_min[0]),
      desc: WMO_KO[j.current.weather_code] ?? "알 수 없음",
      rain: j.daily.precipitation_probability_max?.[0] ?? undefined,
      uv: j.daily.uv_index_max?.[0] ?? undefined,
      uvNow: j.current.uv_index ?? undefined,
      uvHours: hourlyByDay(j.hourly?.time, j.hourly?.uv_index),
    };
  } catch {
    return null;
  }
}

// 날씨는 Open-Meteo 가 15분 단위로 갱신하므로 1분마다 다시 받지 않고, 직전 값이 10분 이내면 재사용한다
const WEATHER_TTL_MS = 10 * 60 * 1000;

export async function fetchLive(prev?: LiveData | null): Promise<LiveData> {
  const reuse = !!prev?.weather && !!prev.weatherAt && Date.now() - new Date(prev.weatherAt).getTime() < WEATHER_TTL_MS;
  const [fx, weather, usd, aud, jpy, btc] = await Promise.all([
    fetchFx(), reuse ? Promise.resolve(prev!.weather) : fetchWeather(), fetchKrw("USD"), fetchKrw("AUD"), fetchKrw("JPY", 100), fetchBtc(),
  ]);
  if (fx == null && weather == null && usd == null && btc == null) throw new Error("live fetch failed");
  const at = new Date().toISOString();
  const data: LiveData = { fx: fx?.value ?? null, fxSource: fx?.source, usd, aud, jpy, btc, weather, weatherAt: reuse ? prev!.weatherAt : weather ? at : undefined, at };
  try {
    localStorage.setItem(KEY, JSON.stringify(data));
  } catch {
    /* ignore */
  }
  return data;
}

/** 마지막으로 새로고침한 값 (6시간 이내만 사용) */
export function loadLive(): LiveData | null {
  try {
    const d = JSON.parse(localStorage.getItem(KEY) || "null") as LiveData | null;
    if (d && Date.now() - new Date(d.at).getTime() < 6 * 3600 * 1000) return d;
  } catch {
    /* ignore */
  }
  return null;
}
