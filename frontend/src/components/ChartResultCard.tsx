import type { ChartAnalysis, SupportBreak } from "../api/types";
import { PERIODS, RETURN_LABEL, WARNING_LABEL } from "../lib/chartLabels";
import { formatSignedPct, formatUsd, n } from "../lib/format";
import { Badge, Notice } from "./ui";

/** Chat result of get_chart_analysis: the screen's analysis without the graph data. */
export interface ChartToolResult {
  tool: string;
  kind: "chart";
  data: {
    status: "ok" | "no_bars" | "demo";
    ticker: string;
    held: boolean;
    analysis: (Omit<ChartAnalysis, "series" | "volume_profile"> & {
      volume_profile: Omit<ChartAnalysis["volume_profile"], "buckets">;
    }) | null;
    support_break: SupportBreak | null;
  };
}

const pct = (value: string | null) => formatSignedPct(value === null ? null : n(value));
const link = <a href="#/analysis">종목 분석 화면</a>;

function Side({ kind }: { kind: "support" | "resistance" }) {
  return kind === "support" ? <Badge tone="good">지지</Badge> : <Badge tone="bad">저항</Badge>;
}

export function ChartResultCard({ data }: { data: ChartToolResult["data"] }) {
  const a = data.analysis;
  if (data.status === "demo") return <p>데모 모드에서는 종목 분석을 쓸 수 없습니다.</p>;
  if (!a) return <p>{data.ticker}: 저장된 일봉이 없습니다. {link}에서 받을 수 있습니다.</p>;
  const brk = data.support_break;
  // Highest price first, as on the analysis screen.
  const swing = [
    ...[...a.swing.resistances].reverse().map((l) => ({ l, kind: "resistance" as const })),
    ...a.swing.supports.map((l) => ({ l, kind: "support" as const })),
  ];
  const volume = [
    ...[...a.volume_profile.resistances].reverse().map((l) => ({ l, kind: "resistance" as const })),
    ...a.volume_profile.supports.map((l) => ({ l, kind: "support" as const })),
  ];
  return (
    <div className="result-card">
      <strong>{a.ticker} 차트 분석</strong> {data.held ? <Badge tone="info">보유</Badge> : <Badge>미보유</Badge>}
      <div className="small">종가 {formatUsd(n(a.close))} · 기준일 {a.as_of}</div>
      {a.warnings.map((w) => <Notice key={w} tone="warn">{WARNING_LABEL[w] ?? w}</Notice>)}
      {brk && (
        <Notice tone="warn">
          지지선 이탈: {brk.break_date} 종가 {formatUsd(n(brk.close))} &lt; 지지 {formatUsd(n(brk.support))} ({pct(brk.below_pct)})
        </Notice>
      )}
      <table className="table compact">
        <thead><tr><th>기간별 수익률</th><th className="num">수익률</th></tr></thead>
        <tbody>
          {(Object.keys(RETURN_LABEL) as (keyof typeof RETURN_LABEL)[]).map((k) => (
            <tr key={k}><td>{RETURN_LABEL[k]}</td><td className="num">{a.returns[k] ? pct(a.returns[k].pct) : "데이터 부족"}</td></tr>
          ))}
        </tbody>
      </table>
      <table className="table compact">
        <thead><tr><th>이동평균</th><th className="num">값</th><th className="num">괴리</th></tr></thead>
        <tbody>
          {(["50", "200"] as const).map((k) => (
            <tr key={k}>
              <td>{k}일</td>
              <td className="num">{a.sma[k] === null ? "데이터 부족" : formatUsd(n(a.sma[k]))}</td>
              <td className="num">{pct(a.sma_deviation_pct[k])}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">아래 가격대의 계산 기간: {PERIODS.find((p) => p.id === a.period)?.label}</p>
      <table className="table compact">
        <thead><tr><th>지지·저항</th><th className="num">가격</th><th className="num">닿은 횟수</th><th className="num">현재가 대비</th></tr></thead>
        <tbody>
          {swing.map(({ l, kind }) => (
            <tr key={kind + l.price}>
              <td><Side kind={kind} /></td>
              <td className="num">{formatUsd(n(l.price))}</td>
              <td className="num">{l.touches}</td>
              <td className="num">{pct(l.distance_pct)}</td>
            </tr>
          ))}
          {!swing.length && <tr><td colSpan={4} className="muted">2회 이상 닿은 가격대가 없습니다.</td></tr>}
        </tbody>
      </table>
      <table className="table compact">
        <thead><tr><th>매물대</th><th className="num">가격 구간</th><th className="num">현재가 대비 (중앙)</th></tr></thead>
        <tbody>
          {volume.map(({ l, kind }) => (
            <tr key={l.index}>
              <td><Side kind={kind} /></td>
              <td className="num">{formatUsd(n(l.low))} ~ {formatUsd(n(l.high))}</td>
              <td className="num">{pct(l.distance_pct)}</td>
            </tr>
          ))}
          {!volume.length && <tr><td colSpan={3} className="muted">조건에 맞는 구간이 없습니다.</td></tr>}
        </tbody>
      </table>
      <div className="muted small">과거 가격·거래량 통계이며 매수·매도 권고가 아닙니다. 그래프는 {link}에서 볼 수 있습니다.</div>
    </div>
  );
}
