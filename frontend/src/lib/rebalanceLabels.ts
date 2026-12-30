import type { RebalanceAction } from "../api/types";

export const REASON_LABEL: Record<RebalanceAction["reason"], string> = {
  limit: "상한 초과",
  target: "목표 비중 차이",
  within_band: "허용 폭 안",
  no_target: "목표 없음",
  cash_short: "현금 부족",
  under_one_share: "1주 미만",
  limit_fraction: "상한 초과 · 소수 주는 매도 제외",
  target_fraction: "목표 비중 차이 · 소수 주는 매도 제외",
};
export const ACTION_LABEL = { sell: ["매도", "warn"], buy: ["매수", "info"], none: ["없음", "neutral"] } as const;

export function warningText(w: string): string {
  const [code, ticker] = w.split(":");
  if (code === "target_above_limit") return `${ticker}: 목표가 상한보다 커서 상한을 목표로 씁니다.`;
  if (code === "unused_target") return `${ticker}: 보유하지 않은 종목의 목표는 계산에서 뺐습니다.`;
  return w;
}
