import { Fragment, useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { ForwardSummary, Horizon, SpreadInterval, SplitMethod, SplitSide, ValidationRun } from "../api/types";
import { useApi } from "../api/useApi";
import { Badge, ErrorBox, Loading, Notice } from "../components/ui";
import { formatDateTime } from "../lib/format";
import { BUCKETS, HORIZONS, VERDICT_LABEL, VERDICT_TONE, intervalText, pctP, weightsText } from "../lib/signalFormat";

// Display only: splits, intervals and verdicts are computed by the Python backend
// (docs/backtest-validation-draft.md).
const METHODS: { id: SplitMethod; label: string }[] = [
  { id: "tickers", label: "종목 분할" },
  { id: "time", label: "시간 분할" },
];
const REASON: Record<string, string> = {
  too_few_tickers: "일봉이 있는 종목이 10개 미만이라 종목 분할을 하지 않았습니다.",
  no_samples: "점수를 계산한 표본이 없습니다.",
};
const setName = (index: number) => (index === 0 ? "현재안" : `비교안 ${index}`);

export function Verdict({ interval }: { interval: SpreadInterval }) {
  return <Badge tone={VERDICT_TONE[interval.verdict]}>{VERDICT_LABEL[interval.verdict]}</Badge>;
}

export function SpreadCells({ interval }: { interval: SpreadInterval | undefined }) {
  if (!interval) return <td className="num muted" colSpan={3}>—</td>;
  return (
    <>
      <td className="num">{pctP(interval.spread)}</td>
      <td className="num small">{intervalText(interval)}</td>
      <td><Verdict interval={interval} /></td>
    </>
  );
}

function SideCells({ side, horizon }: { side: SplitSide | null | undefined; horizon: Horizon }) {
  if (!side) return <td className="num muted" colSpan={5}>—</td>;
  const { high, low } = side.stats[horizon];
  return (
    <>
      <td className="num">{pctP(high.mean)} <span className="muted small">({high.samples})</span></td>
      <td className="num">{pctP(low.mean)} <span className="muted small">({low.samples})</span></td>
      <SpreadCells interval={side.spread[horizon]} />
    </>
  );
}

export function ValidationView({ run, onChange }: { run: ValidationRun; onChange: (run: ValidationRun) => void }) {
  const [error, setError] = useState<ApiFailure>();
  const [busy, setBusy] = useState(false);
  const confirmed = run.confirmed_index;

  const confirm = async (index: number) => {
    const text = `${setName(index)} (${weightsText(run.results[index].weights)})을 확정합니다. 이 실행에서는 한 번만 확정할 수 있고, 다른 안의 확인용 결과는 공개되지 않습니다. 확정할까요?`;
    if (!window.confirm(text)) return;
    setBusy(true);
    setError(undefined);
    try {
      onChange((await api.confirmValidation(run.id, index)).run);
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <p className="small">
        종목 {run.tickers.length}개 · 표본 {run.scored_samples}개 (계산 불가로 제외 {run.skipped_samples}개)
        {run.sample_from && <> · 표본 기간 {run.sample_from} ~ {run.sample_to}</>}
        {run.missing.length > 0 && <span className="tone-bad"> · 일봉 없음: {run.missing.join(", ")}</span>}
      </p>
      {confirmed === null ? (
        <Notice tone="info">
          지금은 고르기용 결과만 보입니다. 아래에서 안 하나를 확정하면 그 안의 확인용 결과가 공개됩니다. 실행마다 한 번만 확정할 수 있습니다.
        </Notice>
      ) : (
        <p className="small">
          확정: <strong>{setName(confirmed)} ({weightsText(run.results[confirmed].weights)})</strong>
          {run.confirmed_at && <span className="muted"> · {formatDateTime(run.confirmed_at)}</span>}
        </p>
      )}
      {error && <ErrorBox error={error} />}
      {METHODS.map((m) => {
        const info = run.splits[m.id];
        return (
          <div key={m.id} className="table-wrap">
            <h4>{m.label}</h4>
            {!info.available ? (
              <p className="muted small">{REASON[info.reason ?? ""] ?? info.reason}</p>
            ) : (
              <>
                <p className="muted small">
                  {m.id === "tickers"
                    ? <>고르기 {info.choose_tickers.length}개: {info.choose_tickers.join(", ")} · 확인 {info.confirm_tickers.length}개: {info.confirm_tickers.join(", ")}</>
                    : <>경계일 {info.boundary}. 고르기 = 경계일 전 표본 중 보는 기간이 경계일을 넘지 않는 것, 확인 = 경계일부터.</>}
                </p>
                {HORIZONS.map((h) => (
                  <table key={h.id} className="table">
                    <thead>
                      <tr>
                        <th>{h.label}</th>
                        <th className="num small" colSpan={5}>고르기용</th>
                        <th className="num small" colSpan={3}>확인용</th>
                      </tr>
                      <tr>
                        <th>안 (A1·A3·B1·B2·C1)</th>
                        <th className="num small">70 이상 평균</th>
                        <th className="num small">50 미만 평균</th>
                        <th className="num small">차이</th>
                        <th className="num small">95% 구간</th>
                        <th className="small">판정</th>
                        <th className="num small">차이</th>
                        <th className="num small">95% 구간</th>
                        <th className="small">판정</th>
                      </tr>
                    </thead>
                    <tbody>
                      {run.results.map((set, index) => (
                        <tr key={index}>
                          <td>{setName(index)} ({weightsText(set.weights)})</td>
                          <SideCells side={set.choose[m.id]} horizon={h.id} />
                          {set.confirm ? (
                            <SpreadCells interval={set.confirm[m.id]?.spread[h.id]} />
                          ) : (
                            <td className="muted small" colSpan={3}>비공개</td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ))}
              </>
            )}
          </div>
        );
      })}
      {confirmed === null && (
        <div className="toolbar">
          <span className="small">확정할 안:</span>
          {run.results.map((set, index) => (
            <button key={index} className="btn btn-small" disabled={busy} onClick={() => confirm(index)}>
              {setName(index)} ({weightsText(set.weights)})
            </button>
          ))}
        </div>
      )}
      <p className="muted small">
        차이 = 70 이상 평균 − 50 미만 평균(SPY 대비 초과수익률, %p). 95% 구간은 종목 단위로 다시 뽑아 2,000번 계산했습니다. 구간이 0을 포함하면 "구분 안 됨", 70 이상이나 50 미만 구간이 30표본 또는 3종목보다 적으면 "표본 부족"입니다. 같은 주에 시장 전체가 함께 움직이는 영향은 구간에 반영되지 않습니다.
      </p>
    </>
  );
}

export function ValidationHistory({ runs, onChange }: { runs: ValidationRun[]; onChange: () => void }) {
  const [open, setOpen] = useState<number>();
  const [error, setError] = useState<ApiFailure>();
  if (!runs.length) return <p className="muted">저장된 검증 실행이 없습니다.</p>;

  const remove = async (run: ValidationRun) => {
    if (!window.confirm(`${formatDateTime(run.run_at)}에 실행한 검증을 지웁니다. 확정 기록도 함께 지워지고 되돌릴 수 없습니다. 지울까요?`)) return;
    setError(undefined);
    try {
      await api.deleteValidation(run.id);
      if (open === run.id) setOpen(undefined);
      onChange();
    } catch (e) {
      setError(e as ApiFailure);
    }
  };

  return (
    <>
      {error && <ErrorBox error={error} />}
      <table className="table">
        <thead>
          <tr>
            <th>실행 시각</th>
            <th className="num">종목 수</th>
            <th className="num">표본</th>
            <th>가중치 안</th>
            <th>확정</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <Fragment key={run.id}>
              <tr className={`row-pick${open === run.id ? " picked" : ""}`} onClick={() => setOpen(open === run.id ? undefined : run.id)} aria-expanded={open === run.id}>
                <td>{formatDateTime(run.run_at)}</td>
                <td className="num">{run.tickers.length}</td>
                <td className="num">{run.scored_samples}</td>
                <td className="small">{run.results.map((s) => weightsText(s.weights)).join(" / ")}</td>
                <td className="small">{run.confirmed_index === null ? "미확정" : setName(run.confirmed_index)}</td>
                <td>
                  <button className="btn btn-small" onClick={(e) => { e.stopPropagation(); void remove(run); }}>지우기</button>
                </td>
              </tr>
              {open === run.id && (
                <tr>
                  <td colSpan={6}>
                    <ValidationView run={run} onChange={onChange} />
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </>
  );
}

export function ForwardCardBody() {
  const forward = useApi(api.forward);
  if (forward.loading && !forward.data) return <Loading />;
  if (forward.error) return <ErrorBox error={forward.error} onRetry={forward.reload} />;
  const f: ForwardSummary | undefined = forward.data?.forward;
  if (!f || f.records === 0) {
    return <p className="muted">아직 기록이 없습니다. 일봉을 받을 때마다 받은 종목의 그 주 점수가 하나씩 기록됩니다(SPY 제외).</p>;
  }
  return (
    <>
      <p className="small">
        기록 {f.records}개 (점수 있음 {f.scored}개) · 기간 {f.first_as_of} ~ {f.last_as_of} · 기록 당시 가중치: {f.weights_used.map(weightsText).join(" / ") || "—"}
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>기간</th>
            <th className="num small">평가</th>
            <th className="num small">대기</th>
            {BUCKETS.map((b) => <th key={b.id} className="num small">{b.label} 평균</th>)}
            <th className="num small">차이</th>
            <th className="num small">95% 구간</th>
            <th className="small">판정</th>
          </tr>
        </thead>
        <tbody>
          {HORIZONS.map((h) => {
            const row = f.horizons[h.id];
            return (
              <tr key={h.id}>
                <td>{h.label}</td>
                <td className="num">{row.evaluated}</td>
                <td className="num">{row.pending}</td>
                {BUCKETS.map((b) => (
                  <td key={b.id} className="num">{pctP(row.stats[b.id].mean)} <span className="muted small">({row.stats[b.id].samples})</span></td>
                ))}
                <SpreadCells interval={row.spread} />
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="muted small">
        기록할 때의 점수로만 평가합니다. 기준일에서 4주·13주가 지나고 그 날짜까지 일봉(종목과 SPY)을 받아야 평가됩니다. 일봉을 받지 않은 주는 기록이 없습니다.
      </p>
    </>
  );
}
