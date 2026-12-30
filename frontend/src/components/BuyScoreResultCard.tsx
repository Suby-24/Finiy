import type { SignalScore } from "../api/types";
import { BUY_LABEL, REASON_LABEL, VAR_LABEL, WARNING_LABEL } from "../lib/chartLabels";
import { formatUsd, n } from "../lib/format";
import { Badge, Notice } from "./ui";

/** Chat result of get_buy_score. Shown here only; the score is never sent to Gemini. */
export interface BuyScoreToolResult {
  tool: string;
  kind: "buy_score";
  data: {
    status: "ok" | "no_bars" | "demo";
    ticker: string;
    held: boolean;
    signal: Pick<SignalScore, "as_of" | "close" | "variables" | "buy_score" | "buy_verdict" | "new_low" | "warnings"> | null;
  };
}

export function BuyScoreResultCard({ data }: { data: BuyScoreToolResult["data"] }) {
  const s = data.signal;
  const link = <a href="#/analysis">종목 분석 화면</a>;
  if (data.status === "demo") return <p>데모 모드에서는 종목 분석을 쓸 수 없습니다.</p>;
  if (!s) return <p>{data.ticker}: 저장된 일봉이 없습니다. {link}에서 받을 수 있습니다.</p>;
  const missing = s.variables.filter((v) => v.score === null);
  const verdict = s.buy_verdict && BUY_LABEL[s.buy_verdict];
  return (
    <div className="result-card">
      <strong>{data.ticker} 매수 점수</strong> {data.held ? <Badge tone="info">보유</Badge> : <Badge>미보유</Badge>}
      <div className="small">종가 {formatUsd(n(s.close))} · 기준일 {s.as_of}</div>
      {verdict ? (
        <p><strong>{s.buy_score}점</strong> <Badge tone={verdict[1]}>{verdict[0]}</Badge></p>
      ) : (
        <p>점수를 계산할 수 없습니다. {missing.map((v) => `${VAR_LABEL[v.key]}: ${(v.reason && REASON_LABEL[v.reason]) ?? "자료 부족"}`).join(", ")}. 일봉은 {link}에서 받을 수 있습니다.</p>
      )}
      {s.new_low && <Notice tone="warn">최근 20거래일 안에 52주 신저가가 나왔습니다.</Notice>}
      {s.warnings.map((w) => <Notice key={w} tone="warn">{WARNING_LABEL[w] ?? w}</Notice>)}
      {verdict && (
        <table className="table compact">
          <thead><tr><th>변수</th><th className="num">점수</th><th className="num">가중치</th></tr></thead>
          <tbody>
            {s.variables.filter((v) => v.weight > 0).map((v) => (
              <tr key={v.key}><td>{VAR_LABEL[v.key]}</td><td className="num">{v.score}</td><td className="num">{v.weight}%</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <Notice tone="warn">이 규칙은 과거 모의실험에서 SPY 보유보다 수익이 낮았습니다. 참고만 하세요.</Notice>
      <div className="muted small">70점 이상 매수 후보, 50~70점 관찰. 신저가가 있으면 매수 후보도 관찰로 낮춥니다. 매수 권고가 아닙니다. 이 점수는 Gemini로 보내지 않습니다. 자세한 수치는 {link}에 있습니다.</div>
    </div>
  );
}
