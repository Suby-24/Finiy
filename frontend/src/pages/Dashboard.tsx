import { type ReactNode, useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiFailure, api } from "../api/client";
import type { Limits, Report } from "../api/types";
import { useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, Loading, Notice, PageHeader, Stat } from "../components/ui";
import { formatDateTime, formatPct, formatSignedPct, formatSignedUsd, formatUsd, n, pnlTone } from "../lib/format";
import { RebalanceSection } from "./Rebalance";

// Neutral categorical palette: avoids pure red/blue so it never reads as gain/loss.
const COLORS = ["#4f46e5", "#14a39a", "#e0a020", "#a855f7", "#64748b", "#0ea5e9", "#84cc16", "#f472b6", "#94a3b8", "#22d3ee"];
const CASH_COLOR = "var(--cash)";
const SOURCE_LABEL = { massive: "Massive", manual: "수동", demo: "데모" } as const;

export default function Dashboard() {
  const state = useApi(api.report);

  if (state.loading && !state.data) return <><PageHeader title="자산 대시보드" /><Loading /></>;
  if (state.error) return <><PageHeader title="자산 대시보드" /><ErrorBox error={state.error} onRetry={state.reload} /></>;
  const { report, limits } = state.data!;

  const header = (
    <PageHeader
      title="자산 대시보드"
      subtitle={report.balance_date ? `잔고 기준일 ${report.balance_date} · 가격은 저장된 캐시 기준` : undefined}
      actions={<button className="btn" onClick={state.reload}>평가 새로고침</button>}
    />
  );

  if (report.status === "no_balance") {
    return (
      <>
        {header}
        <Card>
          <p>저장된 잔고가 없습니다.</p>
          <a className="btn btn-primary" href="#/balance">잔고 입력하러 가기</a>
        </Card>
      </>
    );
  }
  if (report.status === "incomplete" || !report.valuation) {
    return (
      <>
        {header}
        <Notice tone="warn">
          가격이 없는 종목이 있어 평가를 완료하지 않았습니다: <strong>{report.missing_prices.join(", ")}</strong>
          <a className="link-btn" style={{ marginLeft: 8 }} href="#/market">가격 입력·갱신하러 가기</a>
        </Notice>
        <LimitsCard limits={limits} tickers={[...report.prices.map((p) => p.ticker), ...report.missing_prices]} onSaved={state.reload} />
      </>
    );
  }
  return <Complete report={report} limits={limits} header={header} reload={state.reload} />;
}

function Complete({ report, limits, header, reload }: { report: Report; limits: Limits; header: ReactNode; reload: () => void }) {
  const v = report.valuation!;
  const c = report.concentration!;
  const priceBy = Object.fromEntries(report.prices.map((p) => [p.ticker, p]));
  const checks = Object.fromEntries((report.weight_limits?.checks ?? []).map((x) => [x.ticker, x]));
  const exceeded = (report.weight_limits?.checks ?? []).filter((x) => x.status === "exceeded");
  const limitsSet = report.weight_limits?.status !== "not_set";
  const defaultLimit = limits.default_pct !== null ? n(limits.default_pct) : null;
  const largest = c.top_holdings[0];
  const dates = report.price_dates;
  const pnl = n(v.unrealized_pnl);

  const composition = [
    ...v.positions.map((p) => ({ name: p.ticker, value: n(p.weight_pct) })),
    { name: "현금", value: n(v.cash_weight_pct) },
  ];
  const bars = v.positions.map((p) => ({ ticker: p.ticker, weight: n(p.weight_pct), status: checks[p.ticker]?.status }));
  const color = (name: string, i: number) => (name === "현금" ? CASH_COLOR : COLORS[i % COLORS.length]);

  return (
    <>
      {header}
      <div className="stat-grid">
        <Stat label="총자산" value={formatUsd(n(v.total_value))} hint={`종목 ${formatUsd(n(v.securities_value))} + 현금 ${formatUsd(n(v.cash))}`} />
        <Stat
          label="미실현 평가손익 · 손익률"
          value={formatSignedUsd(pnl)}
          tone={pnlTone(pnl)}
          aside={<Badge tone={pnlTone(pnl) ?? "neutral"}>{formatSignedPct(report.pnl_rate_pct === null ? null : n(report.pnl_rate_pct))}</Badge>}
          hint={`매입원가 ${formatUsd(n(v.total_cost_basis))} 대비 · 현금 제외`}
        />
        <Stat label="현금 비중" value={formatPct(n(v.cash_weight_pct))} hint="총자산 기준" />
        <Stat label="최대 종목 비중" value={largest ? formatPct(n(largest.weight_pct)) : "—"} hint={largest ? `${largest.ticker} · 총자산 기준` : "보유 종목 없음"} />
        <Stat
          label="비중 상한 초과"
          value={limitsSet ? `${exceeded.length}개` : "미설정"}
          tone={exceeded.length > 0 ? "warn" : undefined}
          hint={!limitsSet ? "사용자가 상한을 정하지 않았습니다" : exceeded.length ? exceeded.map((x) => x.ticker).join(", ") : "모든 종목이 상한 이내"}
        />
        <Stat
          label="가격 기준일"
          value={dates.length === 0 ? "—" : report.mixed_price_dates ? `${dates[0]} ~ ${dates[dates.length - 1]}` : dates[0]}
          hint={report.mixed_price_dates ? <Badge tone="warn">기준일 혼재</Badge> : dates.length ? <Badge tone="good">동일 기준일</Badge> : undefined}
        />
      </div>

      {report.notes.filter((note) => !note.startsWith("Valuation not completed")).length > 0 && (
        <Notice tone="warn">
          {report.mixed_price_dates && "종목별 가격 기준일이 서로 다릅니다. 같은 시점의 스냅샷이 아닙니다. "}
          {report.prices.some((p) => p.price_date < (report.balance_date ?? "")) && "잔고 기준일보다 이전 가격을 쓰는 종목이 있습니다. "}
          {report.prices.some((p) => p.source === "manual") && "직접 입력한 가격이 포함되어 있습니다."}
        </Notice>
      )}

      <div className="grid-3">
        <Card title="자산 구성" extra={<span className="muted small">총자산 대비 비중</span>}>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <PieChart>
                <Pie data={composition} dataKey="value" nameKey="name" innerRadius={62} outerRadius={100} paddingAngle={1.5}>
                  {composition.map((x, i) => <Cell key={x.name} fill={color(x.name, i)} />)}
                </Pie>
                <Tooltip formatter={(value: number) => formatPct(value)} />
              </PieChart>
            </ResponsiveContainer>
            <ul className="legend">
              {composition.map((x, i) => (
                <li key={x.name}>
                  <span className="swatch" style={{ background: color(x.name, i) }} />
                  {x.name}
                  <span className="legend-value">{formatPct(x.value)}</span>
                </li>
              ))}
            </ul>
          </div>
        </Card>

        <Card title="종목별 비중과 상한" extra={defaultLimit !== null ? <Badge tone="info">기본 상한 {defaultLimit}%</Badge> : <Badge>기본 상한 없음</Badge>}>
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={bars} margin={{ top: 10, right: 16, left: -10, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--border)" />
              <XAxis dataKey="ticker" tickLine={false} axisLine={false} />
              <YAxis unit="%" tickLine={false} axisLine={false} />
              <Tooltip formatter={(value: number) => formatPct(value)} />
              {defaultLimit !== null && (
                <ReferenceLine y={defaultLimit} stroke="var(--warn)" strokeDasharray="6 4" label={{ value: "상한", position: "right", fill: "var(--warn)", fontSize: 12 }} />
              )}
              <Bar dataKey="weight" radius={[6, 6, 0, 0]}>
                {bars.map((b) => <Cell key={b.ticker} fill={b.status === "exceeded" ? "var(--warn)" : "var(--accent)"} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </Card>

        <Card title="집중도 진단">
          <dl className="kv">
            <dt>최대 종목</dt>
            <dd>{largest ? `${largest.ticker} ${formatPct(n(largest.weight_pct))}` : "—"}</dd>
            <dt>상위 3개 합계</dt>
            <dd>{formatPct(n(c.top3_weight_pct))}</dd>
            <dt>HHI (종목만)</dt>
            <dd>{c.securities_hhi ?? "—"}</dd>
            <dt>유효 종목 수</dt>
            <dd>{c.effective_holdings ?? "—"}</dd>
          </dl>
          <p className="muted small">비중은 현금 포함 총자산 기준입니다. HHI는 종목 평가액만으로 계산합니다(0–10,000).</p>
        </Card>
      </div>

      <Card title="보유 종목" extra={report.balance_updated_at && <span className="muted small">잔고 저장 {formatDateTime(report.balance_updated_at)}</span>}>
        <table className="table">
          <thead>
            <tr>
              <th>종목</th>
              <th className="num">수량</th>
              <th className="num">평균 매수가</th>
              <th className="num">가격</th>
              <th>가격 기준일 · 출처</th>
              <th className="num">매입원가</th>
              <th className="num">평가액</th>
              <th className="num">평가손익</th>
              <th className="num">손익률</th>
              <th className="num">비중</th>
            </tr>
          </thead>
          <tbody>
            {v.positions.map((p) => {
              const quote = priceBy[p.ticker];
              const tone = pnlTone(n(p.unrealized_pnl)) ?? "neutral";
              const rate = report.position_pnl_rates[p.ticker];
              return (
                <tr key={p.ticker}>
                  <td className="ticker">{p.ticker}</td>
                  <td className="num">{p.quantity}</td>
                  <td className="num">{formatUsd(n(p.average_cost))}</td>
                  <td className="num">{formatUsd(n(p.price))}</td>
                  <td>
                    {quote?.price_date} <Badge tone={quote?.source === "massive" ? "neutral" : "warn"}>{quote ? SOURCE_LABEL[quote.source] : "—"}</Badge>
                  </td>
                  <td className="num">{formatUsd(n(p.cost_basis))}</td>
                  <td className="num">{formatUsd(n(p.market_value))}</td>
                  <td className={`num tone-${tone}`}>{formatSignedUsd(n(p.unrealized_pnl))}</td>
                  <td className={`num tone-${tone}`}>{formatSignedPct(rate == null ? null : n(rate))}</td>
                  <td className="num">
                    {formatPct(n(p.weight_pct))} {checks[p.ticker]?.status === "exceeded" && <Badge tone="warn">상한 초과</Badge>}
                  </td>
                </tr>
              );
            })}
            <tr className="row-muted">
              <td>현금 (USD)</td>
              <td colSpan={5} />
              <td className="num">{formatUsd(n(v.cash))}</td>
              <td colSpan={2} />
              <td className="num">{formatPct(n(v.cash_weight_pct))}</td>
            </tr>
          </tbody>
        </table>
      </Card>

      <LimitsCard limits={limits} tickers={v.positions.map((p) => p.ticker)} onSaved={reload} />
      <RebalanceSection tickers={v.positions.map((p) => p.ticker)} version={`${report.balance_updated_at}:${JSON.stringify(limits)}`} />
    </>
  );
}

function LimitsCard({ limits, tickers, onSaved }: { limits: Limits; tickers: string[]; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [defaultPct, setDefaultPct] = useState(limits.default_pct ?? "");
  const [perTicker, setPerTicker] = useState<Record<string, string>>(() => ({ ...limits.per_ticker }));
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof api.previewLimits>>>();
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<ApiFailure>();
  const [busy, setBusy] = useState(false);
  const recommended = useApi(api.recommendedLimits);
  const rec = Object.fromEntries((recommended.data?.recommended ?? []).map((r) => [r.ticker, r]));

  const allTickers = [...new Set([...tickers, ...Object.keys(limits.per_ticker)])];
  const change = (fn: () => void) => {
    fn();
    setPreview(undefined);
    setConfirmed(false);
  };

  const doPreview = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const cleaned = Object.fromEntries(Object.entries(perTicker).filter(([, v]) => v.trim() !== ""));
      setPreview(await api.previewLimits(defaultPct.trim() || null, cleaned));
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };

  const doSave = async () => {
    if (!preview?.preview_id) return;
    setBusy(true);
    try {
      await api.commitLimits(preview.preview_id);
      setEditing(false);
      setPreview(undefined);
      onSaved();
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card
      title="비중 상한 설정"
      extra={!editing && <button className="btn btn-small" onClick={() => setEditing(true)}>변경</button>}
    >
      {!editing ? (
        <p className="muted">
          기본 상한 {limits.default_pct ? `${limits.default_pct}%` : "없음"}
          {Object.keys(limits.per_ticker).length > 0 && ` · 종목별: ${Object.entries(limits.per_ticker).map(([t, v]) => `${t} ${v}%`).join(", ")}`}
          {" "}· 상한은 현금 포함 총자산 대비 비중이며, 정하지 않으면 점검하지 않습니다.
        </p>
      ) : (
        <>
          <div className="limit-grid">
            <label>
              기본 상한 (%)
              <input type="text" value={defaultPct} placeholder="비워 두면 없음" onChange={(e) => change(() => setDefaultPct(e.target.value))} />
            </label>
            {allTickers.map((t) => (
              <label key={t}>
                {t} 상한 (%)
                {rec[t] && (
                  <span className="muted small">
                    {" "}
                    {rec[t].recommended_pct !== null ? `추천 ${rec[t].recommended_pct}% (변동성 ${n(rec[t].sigma_pct!).toFixed(1)}%)` : "추천 불가: 일봉 부족"}
                  </span>
                )}
                <input type="text" value={perTicker[t] ?? ""} placeholder="기본값 사용" onChange={(e) => change(() => setPerTicker({ ...perTicker, [t]: e.target.value }))} />
              </label>
            ))}
          </div>
          <p className="muted small">추천 상한 = 3%p ÷ 연 변동성(최근 252거래일, 2~40%). 참고값이며 저장하려면 직접 입력하세요. 일봉은 종목 분석 화면에서 받습니다.</p>
          {error && <ErrorBox error={error} />}
          {preview && (
            preview.changes.length === 0 ? (
              <Notice tone="info">바뀌는 내용이 없습니다.</Notice>
            ) : (
              <table className="table compact">
                <thead><tr><th>대상</th><th>현재</th><th>변경 후</th></tr></thead>
                <tbody>
                  {preview.changes.map((c) => (
                    <tr key={c.scope}>
                      <td>{c.scope === "default" ? "기본 상한" : c.scope}</td>
                      <td>{c.old ? `${c.old}%` : "없음"}</td>
                      <td>{c.new ? `${c.new}%` : "없음"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          )}
          <div className="confirm-row" style={{ marginTop: 12 }}>
            {preview?.preview_id && (
              <label className="checkbox">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /> 위 상한 변경을 확인했습니다
              </label>
            )}
            <button className="btn" onClick={() => { setEditing(false); setPreview(undefined); setError(undefined); }}>취소</button>
            <button className="btn" onClick={doPreview} disabled={busy}>변경 미리보기</button>
            <button className="btn btn-primary" onClick={doSave} disabled={busy || !preview?.preview_id || !confirmed}>상한 저장</button>
          </div>
        </>
      )}
    </Card>
  );
}
