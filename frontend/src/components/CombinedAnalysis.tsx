import { api } from "../api/client";
import { useApi } from "../api/useApi";
import { formatUsd } from "../lib/format";
import { Conclusion, MoreNumbers } from "./Conclusion";
import { Card, ErrorBox, Loading, Notice } from "./ui";

const headlines = {
  before_filing: "진입 보류 · 일봉이 공시보다 앞섭니다.",
  quality_missing: "판단 보류 · 재무 품질을 확인할 수 없습니다.",
  observe: "관찰 · 재무 품질이 75점 미만입니다.",
  held: "보유 중 · 기존 매도 기준을 유지합니다.",
  conflict: "신호 충돌 · 신규 진입을 보류합니다.",
  signal_missing: "판단 보류 · 기술 신호가 부족합니다.",
  review: "진입 검토 · 품질 기준과 기술 조건을 충족합니다.",
  watch: "관찰 · 기술 신호가 관찰 단계입니다.",
  wait: "신호 대기 · 품질 기준을 통과했습니다.",
};
const places = { above: "상단 초과", inside: "범위 이내", below: "하단 미만" };
const signals = { buy_candidate: "매수 후보", watch: "관찰", none: "신호 없음" };
const usd = (value: string) => formatUsd(Number(value));

export default function CombinedAnalysis({ ticker }: { ticker: string }) {
  const { data, error, loading, reload } = useApi(() => api.combined(ticker), ticker);
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (loading || !data) return <Loading />;
  const range = data.price_range;
  const conflictOnly = data.conflict && !data.held;
  return (
    <Card title={ticker + " · 종합 분석"}>
      <Conclusion
        headline={headlines[data.verdict]}
        rows={[
          ["재무 품질", data.quality === null ? "평가 보류" :
            data.quality + "점 · " + (data.candidate ? "투자 후보" : "관찰") + " (기준 75점)"],
          ["가격 부담", <>
            {data.position ? places[data.position] : "비교 보류"}
            {data.close && " · 종가 " + usd(data.close)}
            {range && " · 재무 범위 " + usd(range.low) + " ~ " + usd(range.high)}
          </>],
          ["기술 신호", conflictOnly ? "신호 충돌" : <>
            {data.buy ? signals[data.buy] : "판단 보류"}
            {data.buy_score !== null && " · " + data.buy_score + "점"}
            {data.sell === "sell_review" && " · 매도 검토"}
          </>],
        ]}
        note={"일봉 " + (data.as_of ?? "없음") + " · 최근 반영 공시 " + (data.filed ?? "없음") +
          " · 가격 부담과 재무 경고는 진입·매도 조건에 반영하지 않습니다."}
      />
      {data.warnings.map(message => <Notice key={message} tone="warn">{message}</Notice>)}
      <MoreNumbers title="실적 기준일과 평가 기준">
        <p>연간 품질 기준일 {data.annual_end ?? "—"} · 가격 산정 실적 기준일 {data.earnings_end ?? "—"}</p>
        <p>가격 매력도 {data.price_score === null ? "평가 보류" : data.price_score + "점"} · 종합 탭은 일봉 종가만 사용합니다. 재무 탭은 저장된 주가가 더 최신이거나 날짜가 같으면 그 주가를 씁니다.</p>
        <p>연간 영업이익이 적자로 전환되거나 잉여현금흐름(FCF)이 2년 연속 음수이면 경고합니다.</p>
      </MoreNumbers>
    </Card>
  );
}
