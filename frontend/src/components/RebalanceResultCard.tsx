import type { RebalancePlan } from "../api/types";
import { formatPct, formatUsd, n } from "../lib/format";
import { ACTION_LABEL, REASON_LABEL, warningText } from "../lib/rebalanceLabels";
import { Badge, Notice } from "./ui";

/** Chat result of get_rebalance_plan: the dashboard's plan, trades only. */
export interface RebalanceToolResult {
  tool: string;
  kind: "rebalance";
  data: { plan: RebalancePlan; missing_prices: string[]; configured: boolean };
}

export function RebalanceResultCard({ data }: { data: RebalanceToolResult["data"] }) {
  const { plan, missing_prices, configured } = data;
  if (plan.status === "no_balance") return <p>저장된 잔고가 없습니다. <a href="#/balance">잔고 입력하기</a></p>;
  if (plan.status !== "ok") return <p>가격이 없는 종목이 있어 계산하지 않았습니다: {missing_prices.join(", ")} <a href="#/market">가격 화면</a></p>;
  if (!configured) return <p>설정한 비중 상한이나 목표가 없습니다. <a href="#/dashboard">대시보드</a>에서 정하면 계산합니다.</p>;
  const trades = plan.actions.filter((a) => a.action !== "none");
  // Over the cap or off target, but no whole-share trade was possible.
  const skipped = plan.actions.filter((a) => a.action === "none" && a.reason !== "within_band" && a.reason !== "no_target");
  return (
    <div className="result-card">
      <strong>비중 조절안</strong>
      {plan.warnings.map((w) => <Notice key={w} tone="warn">{warningText(w)}</Notice>)}
      {plan.buy_scale_pct !== null && (
        <Notice tone="info">현금이 부족해 매수 금액을 원하는 금액의 {formatPct(n(plan.buy_scale_pct))}로 줄였습니다.</Notice>
      )}
      {trades.length === 0 ? <p>조절할 종목이 없습니다.</p> : (
        <table className="table compact">
          <thead>
            <tr><th>종목</th><th>조절</th><th className="num">수량</th><th className="num">금액</th><th className="num">비중</th><th>이유</th></tr>
          </thead>
          <tbody>
            {trades.map((a) => (
              <tr key={a.ticker}>
                <td className="ticker">{a.ticker}</td>
                <td><Badge tone={ACTION_LABEL[a.action][1]}>{ACTION_LABEL[a.action][0]}</Badge></td>
                <td className="num">{a.quantity}주</td>
                <td className="num">{formatUsd(n(a.amount))}</td>
                <td className="num">{formatPct(n(a.weight_before))} → {formatPct(n(a.weight_after))}</td>
                <td className="small">{REASON_LABEL[a.reason]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {skipped.length > 0 && <div className="small">조절하지 못한 종목: {skipped.map((a) => `${a.ticker} (${REASON_LABEL[a.reason]})`).join(", ")}</div>}
      <div className="small">현금 {formatUsd(n(plan.cash_before!))} → {formatUsd(n(plan.cash_after!))}</div>
      <div className="muted small">
        내가 정한 상한과 목표에 맞춘 계산이며 주문하지 않습니다. 수수료·세금 미반영 · 가격 기준일 {plan.as_of} · <a href="#/dashboard">대시보드에서 자세히</a>
      </div>
    </div>
  );
}
