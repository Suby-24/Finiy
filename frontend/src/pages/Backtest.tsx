import { useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { BacktestResult, BacktestRun, HistoryReport, Status } from "../api/types";
import { useApi } from "../api/useApi";
import { Card, ErrorBox, Loading, Notice, PageHeader } from "../components/ui";
import { formatDateTime } from "../lib/format";
import { HORIZONS, weightsText } from "../lib/signalFormat";
import { ForwardCardBody, SPREAD_NOTE, SpreadCell, ValidationHistory } from "./Validation";

// Results page (2026-12-13): runs happen only on the command line (app.history_cli, Stooq
// daily bundle). The screen shows the forward record, saved long-history results, and the
// older screen runs (2 years of Massive bars) for reference. Nothing is run here.
export default function Backtest({ status }: { status?: Status }) {
  const reports = useApi(api.historyReports);
  const longRuns = useApi(api.historyValidations);
  const history = useApi(api.backtests);
  const validations = useApi(api.validations);

  if (status?.demo) {
    return (
      <>
        <PageHeader title="검증 결과" />
        <Notice tone="info">데모 모드에서는 검증 결과를 볼 수 없습니다.</Notice>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="검증 결과"
        subtitle="매수 점수가 실제로 SPY보다 나은 종목을 골랐는지 확인한 결과입니다. 실행은 명령줄 app.history_cli로 하고, 이 화면은 보기만 합니다."
      />

      <Card title="전진 기록" extra={<span className="muted small">앞으로 쌓이는 주간 점수를 실제 결과와 비교</span>}>
        <ForwardCardBody />
      </Card>

      <Card title="장기 백테스트 (Stooq)" extra={<span className="muted small">명령줄 backtest 결과</span>}>
        {reports.loading && !reports.data ? <Loading /> : reports.error ? <ErrorBox error={reports.error} onRetry={reports.reload} /> : (
          <ReportList reports={reports.data?.reports ?? []} skipped={reports.data?.skipped ?? 0} />
        )}
      </Card>

      <Card title="장기 검증 (Stooq)" extra={<span className="muted small">명령줄 validate 결과 · 확정은 명령줄 confirm</span>}>
        {longRuns.loading && !longRuns.data ? <Loading /> : longRuns.error ? <ErrorBox error={longRuns.error} onRetry={longRuns.reload} /> : (
          <ValidationHistory runs={longRuns.data?.runs ?? []} readOnly />
        )}
        <p className="muted small">행을 누르면 안별 결과가 펼쳐집니다. {SPREAD_NOTE}</p>
      </Card>

      <Card title="이전 화면 실행 기록 (일봉 2년)">
        <details className="run-details">
          <summary className="small">펼치기 · 화면에서 실행하던 때의 검증과 백테스트. 보기와 지우기만 됩니다.</summary>
          <h4>검증 실행</h4>
          {validations.loading && !validations.data ? <Loading /> : validations.error ? <ErrorBox error={validations.error} onRetry={validations.reload} /> : (
            <ValidationHistory runs={validations.data?.runs ?? []} onChange={validations.reload} />
          )}
          <h4>전체 백테스트</h4>
          {history.loading && !history.data ? <Loading /> : history.error ? <ErrorBox error={history.error} onRetry={history.reload} /> : (
            <History runs={history.data?.runs ?? []} onChange={history.reload} />
          )}
        </details>
      </Card>
    </>
  );
}

type RunRow = { key: string; when: string; who: string; result: BacktestResult; onDelete?: () => void };

/** One row per weight set; the run's columns span its sets. Only the 70+ vs under-50 spread is shown. */
function RunTable({ rows, whoLabel }: { rows: RunRow[]; whoLabel: string }) {
  const del = rows.some((r) => r.onDelete);
  return (
    <table className="table">
      <thead>
        <tr>
          <th>실행 시각</th>
          <th className="num small">{whoLabel}</th>
          <th className="small">표본 기간</th>
          <th className="small">안 (A1·A3·B1·B2·C1)</th>
          {HORIZONS.map((h) => <th key={h.id} className="num small">{h.label} 차이</th>)}
          {del && <th />}
        </tr>
      </thead>
      <tbody>
        {rows.flatMap((row) => {
          const sets = row.result.results;
          const span = Math.max(sets.length, 1);
          return sets.map((set, index) => (
            <tr key={`${row.key}-${index}`}>
              {index === 0 && (
                <>
                  <td rowSpan={span}>{formatDateTime(row.when)}</td>
                  <td rowSpan={span} className="num small">{row.who}</td>
                  <td rowSpan={span} className="small">{row.result.sample_from ? `${row.result.sample_from} ~ ${row.result.sample_to}` : "—"}</td>
                </>
              )}
              <td className="small">{index === 0 ? "현재안" : `비교안 ${index}`} {weightsText(set.weights)}</td>
              {HORIZONS.map((h) => <SpreadCell key={h.id} interval={set.spread?.[h.id]} />)}
              {del && index === 0 && (
                <td rowSpan={span}>
                  {row.onDelete && <button className="btn btn-small" onClick={row.onDelete}>지우기</button>}
                </td>
              )}
            </tr>
          ));
        })}
      </tbody>
    </table>
  );
}

function ReportList({ reports, skipped }: { reports: HistoryReport[]; skipped: number }) {
  return (
    <>
      {skipped > 0 && <Notice tone="warn">읽을 수 없는 결과 파일 {skipped}개는 건너뛰었습니다.</Notice>}
      {!reports.length ? (
        <p className="muted">
          저장된 결과가 없습니다. <code>../.venv/bin/python -m app.history_cli backtest</code>로 실행하면 여기에 나옵니다.
        </p>
      ) : (
        <RunTable
          whoLabel="시드·종목"
          rows={reports.map((r) => ({ key: r.name, when: r.created_at, who: `${r.seed} · ${r.count}`, result: r.result }))}
        />
      )}
      <p className="muted small">{SPREAD_NOTE} 무작위 유동성 종목 기준이며 지금 남은 종목만 들어 있어(생존 편향) 실제보다 좋게 나올 수 있습니다.</p>
    </>
  );
}

function History({ runs, onChange }: { runs: BacktestRun[]; onChange: () => void }) {
  const [error, setError] = useState<ApiFailure>();
  if (!runs.length) return <p className="muted">저장된 결과가 없습니다.</p>;
  const remove = async (run: BacktestRun) => {
    if (!window.confirm(`${formatDateTime(run.run_at)}에 실행한 결과를 지웁니다. 되돌릴 수 없습니다. 지울까요?`)) return;
    setError(undefined);
    try {
      await api.deleteBacktest(run.id);
      onChange();
    } catch (e) {
      setError(e as ApiFailure);
    }
  };
  return (
    <>
      {error && <ErrorBox error={error} />}
      <RunTable
        whoLabel="종목"
        rows={runs.map((run) => ({ key: String(run.id), when: run.run_at, who: String(run.tickers.length), result: run, onDelete: () => void remove(run) }))}
      />
    </>
  );
}
