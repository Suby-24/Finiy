import type { ChartPeriod, SignalVariable } from "../api/types";

// Shared by the analysis screen and the chat chart and buy score cards.
export const PERIODS: { id: ChartPeriod; label: string }[] = [
  { id: "3m", label: "3개월" },
  { id: "6m", label: "6개월" },
  { id: "1y", label: "1년" },
  { id: "2y", label: "2년" },
];
export const RETURN_LABEL = { "1w": "1주", "1m": "1개월", "3m": "3개월", "6m": "6개월", "1y": "1년" } as const;
export const WARNING_LABEL: Record<string, string> = {
  fewer_than_200_bars: "일봉이 200개 미만이라 200일 이동평균 등 일부 값이 없습니다.",
  stale_bars: "마지막 일봉이 1주일보다 오래됐습니다. 일봉을 다시 받으세요.",
  zero_volume_days: "계산 기간에 거래량 0인 날이 있습니다.",
  flat_range: "계산 기간의 최고가와 최저가가 같아 매물대를 나눌 수 없습니다.",
};
export const VAR_LABEL: Record<SignalVariable, string> = {
  A1: "A1 52주 범위 위치",
  A3: "A3 200일 평균 대비",
  B1: "B1 SPY 대비 12개월 수익률",
  B2: "B2 거래량 (20일 ÷ 1년 평균)",
  C1: "C1 아래 지지선까지 거리",
};
export const REASON_LABEL: Record<string, string> = {
  short_history: "일봉 부족",
  flat_range: "52주 최고가 = 최저가",
  zero_volume: "1년 평균 거래량 0",
  no_support: "현재가 아래 지지선 없음",
  no_benchmark: "SPY 일봉 없음",
  benchmark_not_aligned: "SPY 마지막 일봉 날짜가 다름",
  benchmark_short_history: "SPY 일봉 부족",
};
export const BUY_LABEL = { buy_candidate: ["매수 후보", "good"], watch: ["관찰", "info"], none: ["해당 없음", "neutral"] } as const;
