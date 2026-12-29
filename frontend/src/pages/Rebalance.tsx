import { useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { RebalanceAction } from "../api/types";
import { useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, Loading, Notice } from "../components/ui";
import { formatPct, formatUsd, n } from "../lib/format";

// Display only: the plan is calculated and rounded by the Python backend (docs/rebalance-draft.md).
const REASON_LABEL: Record<RebalanceAction["reason"], string> = {
  limit: "상한 초과",
  target: "목표 비중 차이",
  within_band: "허용 폭 안",
  no_target: "목표 없음",
  cash_short: "현금 부족",
  under_one_share: "1주 미만",
  limit_fraction: "상한 초과 · 소수 주는 매도 제외",
  target_fraction: "목표 비중 차이 · 소수 주는 매도 제외",
};
const ACTION_LABEL = { sell: ["매도", "warn"], buy: ["매수", "info"], none: ["없음", "neutral"] } as const;

function warningText(w: string): string {
  const [code, ticker] = w.split(":");
  if (code === "target_above_limit") return `${ticker}: 목표가 상한보다 커서 상한을 목표로 씁니다.`;
  if (code === "unused_target") return `${ticker}: 보유하지 않은 종목의 목표는 계산에서 뺐습니다.`;
  return w;
}

/** Plan card and target editor. `version` changes when the dashboard reloads (caps saved). */
export function RebalanceSection({ tickers, version }: { tickers: string[]; version: string }) {
  const [saved, setSaved] = useState(0);
  const plan = useApi(api.rebalance, `${version}:${saved}`);
  const targets = useApi(api.targets, `${version}:${saved}`);
  return (
    <>
      <RebalanceCard state={plan} />
      {targets.data && <TargetsCard targets={targets.data.targets} tickers={tickers} onSaved={() => setSaved((x) => x + 1)} />}
    </>
  );
}

function RebalanceCard({ state }: { state: ReturnType<typeof useApi<Awaited<ReturnType<typeof api.rebalance>>>> }) {
  if (state.loading && !state.data) return <Card title="비중 조절안"><Loading /></Card>;
  if (state.error) return <Card title="비중 조절안"><ErrorBox error={state.error} onRetry={state.reload} /></Card>;
  const { plan, missing_prices } = state.data!;
  if (plan.status !== "ok") {
    return (
      <Card title="비중 조절안">
        <p className="muted">
          {plan.status === "no_balance" ? "저장된 잔고가 없습니다." : `가격이 없는 종목이 있어 계산하지 않았습니다: ${missing_prices.join(", ")}`}
        </p>
      </Card>
    );
  }
  const trades = plan.actions.filter((a) => a.action !== "none");
  return (
    <Card title="비중 조절안" extra={<span className="muted small">가격 기준일 {plan.as_of} · 허용 폭 ±{n(plan.band_pct)}%p</span>}>
      <Notice tone="warn">계산 결과일 뿐 주문하지 않습니다. 실제 매수·매도는 직접 하세요. 수수료·세금 미반영.</Notice>
      <p>
        {trades.length === 0 ? "조절할 종목이 없습니다." : `조절 ${trades.length}종목`}
        {" · "}매도 {formatUsd(n(plan.sell_total))} · 매수 {formatUsd(n(plan.buy_total))}
        {" · "}현금 {formatUsd(n(plan.cash_before!))} → {formatUsd(n(plan.cash_after!))}
        {plan.target_cash !== null && <span className="muted small"> (목표 현금 {formatUsd(n(plan.target_cash))})</span>}
      </p>
      {plan.buy_scale_pct !== null && (
        <Notice tone="info">현금이 부족해 매수 금액을 원하는 금액의 {formatPct(n(plan.buy_scale_pct))}로 줄였습니다.</Notice>
      )}
      {plan.warnings.map((w) => (
        <Notice key={w} tone="warn">{warningText(w)}</Notice>
      ))}
      <table className="table">
        <thead>
          <tr>
            <th>종목</th><th>조절</th><th className="num">수량</th><th className="num">금액</th>
            <th className="num">비중 전</th><th className="num">비중 후</th><th className="num">목표</th><th className="num">상한</th><th>이유</th>
          </tr>
        </thead>
        <tbody>
          {plan.actions.map((a) => (
            <tr key={a.ticker}>
              <td>{a.ticker}</td>
              <td><Badge tone={ACTION_LABEL[a.action][1]}>{ACTION_LABEL[a.action][0]}</Badge></td>
              <td className="num">{a.quantity ? `${a.quantity}주` : "—"}</td>
              <td className="num">{a.quantity ? formatUsd(n(a.amount)) : "—"}</td>
              <td className="num">{formatPct(n(a.weight_before))}</td>
              <td className="num">{formatPct(n(a.weight_after))}</td>
              <td className="num">{a.target_pct === null ? "—" : `${n(a.target_pct)}%`}</td>
              <td className="num">{a.limit_pct === null ? "—" : `${n(a.limit_pct)}%`}</td>
              <td className="small">{REASON_LABEL[a.reason]}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function TargetsCard({ targets, tickers, onSaved }: { targets: Record<string, string>; tickers: string[]; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState<Record<string, string>>(() => ({ ...targets }));
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof api.previewTargets>>>();
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<ApiFailure>();
  const [busy, setBusy] = useState(false);

  const change = (ticker: string, value: string) => {
    setValues({ ...values, [ticker]: value });
    setPreview(undefined);
    setConfirmed(false);
  };
  const doPreview = async () => {
    setBusy(true);
    setError(undefined);
    try {
      const cleaned = Object.fromEntries(Object.entries(values).filter(([t, v]) => tickers.includes(t) && v.trim() !== ""));
      setPreview(await api.previewTargets(cleaned));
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
      await api.commitTargets(preview.preview_id);
      setEditing(false);
      setPreview(undefined);
      onSaved();
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };
  const entries = Object.entries(targets);
  const sum = entries.reduce((acc, [, v]) => acc + n(v), 0);

  return (
    <Card title="목표 비중 설정" extra={!editing && <button className="btn btn-small" onClick={() => setEditing(true)}>변경</button>}>
      {!editing ? (
        <p className="muted">
          {entries.length === 0
            ? "목표 비중 없음 · 목표가 없으면 상한 초과만 조절합니다."
            : `${entries.map(([t, v]) => `${t} ${v}%`).join(", ")} · 목표 현금 ${(100 - sum).toFixed(2)}%`}
          {" "}· 현금 포함 총자산 대비 비중, 보유 종목만, 합계 100 이하, 상한 이하.
        </p>
      ) : (
        <>
          <div className="limit-grid">
            {tickers.map((t) => (
              <label key={t}>
                {t} 목표 (%)
                <input type="text" value={values[t] ?? ""} placeholder="비워 두면 없음" onChange={(e) => change(t, e.target.value)} />
              </label>
            ))}
          </div>
          {error && <ErrorBox error={error} />}
          {preview &&
            (preview.changes.length === 0 ? (
              <Notice tone="info">바뀌는 내용이 없습니다.</Notice>
            ) : (
              <table className="table compact">
                <thead><tr><th>종목</th><th>현재</th><th>변경 후</th></tr></thead>
                <tbody>
                  {preview.changes.map((c) => (
                    <tr key={c.scope}>
                      <td>{c.scope}</td>
                      <td>{c.old ? `${c.old}%` : "없음"}</td>
                      <td>{c.new ? `${c.new}%` : "없음"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ))}
          <div className="confirm-row" style={{ marginTop: 12 }}>
            {preview?.preview_id && (
              <label className="checkbox">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /> 위 목표 변경을 확인했습니다
              </label>
            )}
            <button className="btn" onClick={() => { setEditing(false); setPreview(undefined); setError(undefined); }}>취소</button>
            <button className="btn" onClick={doPreview} disabled={busy}>변경 미리보기</button>
            <button className="btn btn-primary" onClick={doSave} disabled={busy || !preview?.preview_id || !confirmed}>목표 저장</button>
          </div>
        </>
      )}
    </Card>
  );
}
