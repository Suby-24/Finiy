import type { Bucket, Horizon, IntervalMethod, IntervalVerdict, SignalVariable, SpreadInterval, Weights } from "../api/types";
import { formatSignedPct, n } from "./format";

// Display only: scores, returns and statistics are calculated and rounded by the Python backend.
export const KEYS: SignalVariable[] = ["A1", "A3", "B1", "B2", "C1"];
export const KEY_LABEL: Record<SignalVariable, string> = {
  A1: "A1 52주 위치",
  A3: "A3 200일 평균",
  B1: "B1 SPY 대비",
  B2: "B2 거래량",
  C1: "C1 지지선",
};
export const DEFAULT: Weights = { A1: 0, A3: 0, B1: 0, B2: 30, C1: 70 };
export const MAX_TICKERS = 30;
export const MAX_ALTERNATIVES = 3;
export const SECONDS_PER_CALL = 12; // Massive free plan: 5 requests per minute
export const HORIZONS: { id: Horizon; label: string }[] = [
  { id: "4w", label: "4주 뒤" },
  { id: "13w", label: "13주 뒤" },
];
export const BUCKETS: { id: Bucket; label: string }[] = [
  { id: "high", label: "70 이상" },
  { id: "mid", label: "50~70" },
  { id: "low", label: "50 미만" },
];
export const TICKER = /^[A-Za-z][A-Za-z0-9.-]{0,9}$/;

export const weightsText = (w: Weights) => KEYS.map((k) => w[k]).join("·");
export const total = (w: Weights) => KEYS.reduce((sum, k) => sum + (Number.isFinite(w[k]) ? w[k] : 0), 0);
export const pctP = (value: string | null) => (value === null ? "—" : formatSignedPct(n(value)).replace("%", "%p"));

export const VERDICT_LABEL: Record<IntervalVerdict, string> = {
  positive: "정방향",
  negative: "역방향",
  unclear: "구분 안 됨",
  few_samples: "표본 부족",
  not_computable: "계산 불가",
};
export const VERDICT_TONE: Record<IntervalVerdict, "good" | "bad" | "neutral" | "warn"> = {
  positive: "good",
  negative: "bad",
  unclear: "neutral",
  few_samples: "warn",
  not_computable: "warn",
};
export const METHOD_LABEL: Record<IntervalMethod, string> = {
  ticker_and_time: "종목·기간",
  ticker_only: "종목만(기간 검증 안 됨)",
  ticker: "이전 방식(종목만)",
};
export const methodText = (i: SpreadInterval) => METHOD_LABEL[i.method ?? "ticker"];

export const intervalText = (i: SpreadInterval) =>
  i.low === null || i.high === null ? "구간 없음" : `[${pctP(i.low)}, ${pctP(i.high)}]`;
