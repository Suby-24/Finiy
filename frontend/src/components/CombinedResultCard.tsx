import type { CombinedReport } from "../api/types";
import { formatUsd, n } from "../lib/format";
import { Badge, Notice } from "./ui";

/** Chat result of get_combined_analysis. The backend leaves out buy, entry and sell signals. */
export interface CombinedToolResult {
  tool: string;
  kind: "combined";
  data:
    | { status: "demo"; ticker: string }
    | ({ status: "ok" | "no_financials"; bars_before_filing: boolean } & Pick<
        CombinedReport,
        "ticker" | "held" | "quality" | "candidate" | "price_range" | "position" | "close" | "as_of" | "annual_end" | "filed" | "warnings"
      >);
}

const PLACE = { above: "재무 범위보다 높음", inside: "재무 범위 안", below: "재무 범위보다 낮음" };

export function CombinedResultCard({ data }: { data: CombinedToolResult["data"] }) {
  if (data.status === "demo") return <p>데모 모드에서는 종목 분석을 쓸 수 없습니다.</p>;
  const link = <a href="#/analysis">종목 분석 화면</a>;
  if (data.status === "no_financials") {
    return <p>{data.ticker}: 저장된 재무 자료가 없습니다. {link}의 재무 분석 탭에서 받을 수 있습니다.</p>;
  }
  const range = data.price_range;
  return (
    <div className="result-card">
      <strong>{data.ticker} 종합 분석</strong> {data.held ? <Badge tone="info">보유</Badge> : <Badge>미보유</Badge>}
      <dl className="kv">
        <dt>재무 품질</dt>
        <dd>{data.quality === null ? "평가 보류" : `${data.quality}점 · ${data.candidate ? "기준 통과" : "기준 미달"} (기준 75점)`}</dd>
        <dt>재무 가격 범위</dt>
        <dd>{range ? `${formatUsd(n(range.low))} ~ ${formatUsd(n(range.high))}` : "계산 보류"}</dd>
        <dt>종가</dt>
        <dd>{data.close === null ? "일봉 없음" : `${formatUsd(n(data.close))} · ${data.position ? PLACE[data.position] : "비교 보류"}`}</dd>
      </dl>
      {data.bars_before_filing && <Notice tone="warn">일봉이 최근 공시보다 앞서 가격을 비교하지 않았습니다.</Notice>}
      {data.warnings.map((w) => <Notice key={w} tone="warn">{w}</Notice>)}
      <div className="muted small">
        일봉 {data.as_of ?? "없음"} · 연간 실적 {data.annual_end ?? "없음"} · 최근 공시 {data.filed ?? "없음"}
      </div>
      <div className="muted small">과거 공시로 계산한 참고값이며 매수·매도 권고가 아닙니다. 자세한 내용은 {link}에 있습니다.</div>
    </div>
  );
}
