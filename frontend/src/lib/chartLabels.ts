import type { ChartPeriod } from "../api/types";

// Shared by the analysis screen and the chat chart card.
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
