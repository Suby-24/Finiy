import { Fragment, useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { ForwardSummary, SpreadInterval, SplitMethod, ValidationRun } from "../api/types";
import { useApi } from "../api/useApi";
import { Badge, ErrorBox, Loading } from "../components/ui";
import { formatDateTime } from "../lib/format";
import { HORIZONS, VERDICT_LABEL, VERDICT_TONE, intervalText, methodText, pctP, weightsText } from "../lib/signalFormat";

// Display only: splits, intervals and verdicts are computed by the Python backend
// (docs/backtest-validation-draft.md).
const METHODS: { id: SplitMethod; label: string }[] = [
  { id: "tickers", label: "종목 분할" },
  { id: "time", label: "시간 분할" },
];
const REASON_SHORT: Record<string, string> = {
  too_few_tickers: "종목 10개 미만",
  no_samples: "표본 없음",
};
const setName = (index: number) => (index === 0 ? "현재안" : `비교안 ${index}`);

export function Verdict({ interval }: { interval: SpreadInterval }) {
  return <Badge tone={VERDICT_TONE[interval.verdict]}>{VERDICT_LABEL[interval.verdict]}</Badge>;
}

/** One cell: spread [95% interval] verdict. Only the verdict when it could not be judged. */
export function SpreadCell({ interval }: { interval: SpreadInterval | null | undefined }) {
  if (!interval) return <td className="num muted">—</td>;
  const judged = interval.verdict === "positive" || interval.verdict === "negative" || interval.verdict === "unclear";
  return (
    <td className="num">
      {judged && <>{pctP(interval.spread)} <span className="muted small">{intervalText(interval)}</span> </>}
      <Verdict interval={interval} />
      {interval.low !== null && <span className="muted small"> {methodText(interval)}</span>}
    </td>
  );
}

export const SPREAD_NOTE = "차이 = 70 이상 평균 − 50 미만 평균(SPY 대비 초과수익률, %p). 95% 구간은 종목 단위와 반기 단위 재표본 중 넓은 쪽(반기 8개 미만이면 종목만)이며, 0을 포함하면 구분 안 됨. 자세한 수치는 명령줄 출력·결과 파일에서 봅니다.";

/** readOnly: runs made by app.history_cli; confirming happens only on the command line. */
export function ValidationView({ run, onChange, readOnly = false }: { run: ValidationRun; onChange?: (run: ValidationRun) => void; readOnly?: boolean }) {
  const [error, setError] = useState<ApiFailure>();
  const [busy, setBusy] = useState(false);
  const confirmed = run.confirmed_index;

  const confirm = async (index: number) => {
    const text = `${setName(index)} (${weightsText(run.results[index].weights)})을 확정합니다. 이 실행에서는 한 번만 확정할 수 있고, 다른 안의 확인용 결과는 공개되지 않습니다. 확정할까요?`;
    if (!window.confirm(text)) return;
    setBusy(true);
    setError(undefined);
    try {
      onChange?.((await api.confirmValidation(run.id, index)).run);
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <p className="small">
        {run.sample_from && <>표본 기간 {run.sample_from} ~ {run.sample_to} · </>}
        {confirmed === null ? (
          readOnly ? (
            <>미확정: 확인용 결과는 확정 후 공개 · <code>../.venv/bin/python -m app.history_cli confirm {run.id} 안번호</code> (현재안 0)</>
          ) : (
            "미확정: 확인용 결과는 확정 후 공개"
          )
        ) : (
          <>확정 <strong>{setName(confirmed)}</strong>{run.confirmed_at && <span className="muted"> · {formatDateTime(run.confirmed_at)}</span>}</>
        )}
      </p>
      {error && <ErrorBox error={error} />}
      <table className="table">
        <thead>
          <tr>
            <th rowSpan={2}>안 (A1·A3·B1·B2·C1)</th>
            {METHODS.map((m) => <th key={m.id} className="num small" colSpan={HORIZONS.length}>{m.label}</th>)}
          </tr>
          <tr>
            {METHODS.flatMap((m) => HORIZONS.map((h) => <th key={`${m.id}${h.id}`} className="num small">{h.label}</th>))}
          </tr>
        </thead>
        <tbody>
          {run.results.map((set, index) => (
            <Fragment key={index}>
              <tr>
                <td>{setName(index)} {weightsText(set.weights)}{set.confirm && <span className="muted small"> · 고르기용</span>}</td>
                {METHODS.flatMap((m) =>
                  HORIZONS.map((h) =>
                    run.splits[m.id].available ? (
                      <SpreadCell key={`${m.id}${h.id}`} interval={set.choose[m.id]?.spread[h.id]} />
                    ) : (
                      <td key={`${m.id}${h.id}`} className="muted small">{REASON_SHORT[run.splits[m.id].reason ?? ""] ?? "—"}</td>
                    ),
                  ),
                )}
              </tr>
              {set.confirm && (
                <tr>
                  <td className="small">└ 확인용</td>
                  {METHODS.flatMap((m) => HORIZONS.map((h) => <SpreadCell key={`${m.id}${h.id}`} interval={set.confirm?.[m.id]?.spread[h.id]} />))}
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
      {confirmed === null && !readOnly && (
        <div className="toolbar">
          <span className="small">확정할 안:</span>
          {run.results.map((set, index) => (
            <button key={index} className="btn btn-small" disabled={busy} onClick={() => confirm(index)}>
              {setName(index)} ({weightsText(set.weights)})
            </button>
          ))}
        </div>
      )}
    </>
  );
}

export function ValidationHistory({ runs, onChange, readOnly = false }: { runs: ValidationRun[]; onChange?: () => void; readOnly?: boolean }) {
  const [open, setOpen] = useState<number>();
  const [error, setError] = useState<ApiFailure>();
  if (!runs.length) return <p className="muted">저장된 검증 실행이 없습니다.</p>;

  const remove = async (run: ValidationRun) => {
    if (!window.confirm(`${formatDateTime(run.run_at)}에 실행한 검증을 지웁니다. 확정 기록도 함께 지워지고 되돌릴 수 없습니다. 지울까요?`)) return;
    setError(undefined);
    try {
      await api.deleteValidation(run.id);
      if (open === run.id) setOpen(undefined);
      onChange?.();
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
                  {!readOnly && <button className="btn btn-small" onClick={(e) => { e.stopPropagation(); void remove(run); }}>지우기</button>}
                </td>
              </tr>
              {open === run.id && (
                <tr>
                  <td colSpan={6}>
                    <ValidationView run={run} onChange={() => onChange?.()} readOnly={readOnly} />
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
        기록 {f.records}개 · {f.first_as_of} ~ {f.last_as_of} · 가중치 {f.weights_used.map(weightsText).join(" / ") || "—"}
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>기간</th>
            <th className="num small">평가 수</th>
            <th className="num small">차이</th>
          </tr>
        </thead>
        <tbody>
          {HORIZONS.map((h) => {
            const row = f.horizons[h.id];
            return (
              <tr key={h.id}>
                <td>{h.label}</td>
                <td className="num">{row.evaluated}</td>
                <SpreadCell interval={row.spread} />
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="muted small">{SPREAD_NOTE}</p>
    </>
  );
}
