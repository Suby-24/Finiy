import { Fragment, type ReactNode, useMemo, useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { BacktestResult, BacktestRun, Horizon, Job, Status, ValidationRun, WeightSetResult, Weights } from "../api/types";
import { runJob, useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, Loading, Notice, PageHeader } from "../components/ui";
import { formatDateTime, n } from "../lib/format";
import { BUCKETS, DEFAULT, HORIZONS, KEYS, KEY_LABEL, MAX_ALTERNATIVES, MAX_TICKERS, SECONDS_PER_CALL, TICKER, pctP, total, weightsText } from "../lib/signalFormat";
import { ForwardCardBody, SpreadCells, ValidationHistory, ValidationView } from "./Validation";

function parseTickers(text: string): string[] {
  const list = text.split(/[\s,]+/).map((t) => t.trim().toUpperCase()).filter(Boolean);
  return [...new Set(list)];
}

export default function Backtest({ status }: { status?: Status }) {
  const balance = useApi(api.balance);
  const history = useApi(api.backtests);
  const validations = useApi(api.validations);
  const [validation, setValidation] = useState<ValidationRun>();
  const [validating, setValidating] = useState(false);
  const [text, setText] = useState("");
  const [alternatives, setAlternatives] = useState<Weights[]>([]);
  const [result, setResult] = useState<BacktestResult>();
  const [error, setError] = useState<ApiFailure>();
  const [running, setRunning] = useState(false);
  const [job, setJob] = useState<Job>();
  const held = balance.data?.balance?.holdings.map((h) => h.ticker) ?? [];
  const tickers = parseTickers(text);
  const invalid = tickers.filter((t) => !TICKER.test(t));
  const tooMany = tickers.length > MAX_TICKERS;
  const badWeights = alternatives.some((w) => total(w) !== 100 || KEYS.some((k) => !Number.isInteger(w[k]) || w[k] < 0 || w[k] > 100));
  const canRun = tickers.length > 0 && !invalid.length && !tooMany && !badWeights && !running && !validating;
  const blocked = !status ? "연결 확인 중" : !status.massive_key_configured ? "MASSIVE_API_KEY가 설정되지 않아 일봉을 받을 수 없습니다." : null;

  if (status?.demo) {
    return (
      <>
        <PageHeader title="점수 백테스트" />
        <Notice tone="info">데모 모드에서는 백테스트를 쓸 수 없습니다.</Notice>
      </>
    );
  }

  const addTickers = (list: string[]) => setText(parseTickers([...tickers, ...list].join(" ")).join(", "));

  const fetchBars = async () => {
    const list = [...new Set([...tickers, "SPY"])];
    const minutes = Math.ceil((list.length * SECONDS_PER_CALL) / 60);
    if (!window.confirm(`Massive에 티커 ${list.length}개(SPY 포함)와 조회 기간(최근 2년)만 보냅니다. 오늘 이미 받은 종목은 건너뜁니다. 최대 약 ${minutes}분 걸립니다. 일봉을 받을까요?`)) return;
    setError(undefined);
    try {
      const finished = await runJob(() => api.refreshManyBars(list), api.job, setJob);
      if (finished.status === "failed") setError(new ApiFailure(0, "job_failed", finished.error ?? "일봉 조회 실패"));
    } catch (e) {
      setError(e as ApiFailure);
    }
  };

  const run = async () => {
    setRunning(true);
    setError(undefined);
    try {
      const response = await api.backtest(tickers, alternatives);
      setResult(response.result);
      void history.reload();
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setRunning(false);
    }
  };

  const runValidation = async () => {
    setValidating(true);
    setError(undefined);
    try {
      setValidation((await api.validate(tickers, alternatives)).run);
      void validations.reload();
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      setValidating(false);
    }
  };

  const jobRunning = job?.status === "running";
  const failedItems = ((job as (Job & { items?: { ticker: string; status: string }[] }) | undefined)?.items)?.filter((i) => i.status === "failed") ?? [];

  return (
    <>
      <PageHeader
        title="점수 백테스트"
        subtitle="저장된 일봉으로 과거 매주 매수 점수를 다시 계산해, 점수 구간별로 이후 SPY 대비 수익률을 비교합니다."
      />
      <Notice tone="warn">
        참고용입니다. 일봉이 2년치라 점수를 계산할 수 있는 기간이 약 1년뿐이고, 한 종목의 주간 표본은 기간이 겹쳐 서로 독립이 아닙니다. 지금까지 남아 있는 종목만 고르므로 결과가 좋게 나오는 편향(생존 편향)이 있습니다. 투자 권고가 아닙니다.
      </Notice>

      <Card title="1. 대상 종목" extra={<span className="muted small">최대 {MAX_TICKERS}개 · 쉼표나 공백으로 구분</span>}>
        <textarea
          className="ticker-list"
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="예: AAPL, MSFT"
          aria-label="대상 종목"
        />
        <div className="toolbar">
          {held.length > 0 && (
            <button className="btn btn-small" onClick={() => addTickers(held)}>보유 종목 추가</button>
          )}
          <span className="small">{tickers.length}개</span>
          {invalid.length > 0 && <span className="small tone-bad">형식이 맞지 않음: {invalid.join(", ")}</span>}
          {tooMany && <span className="small tone-bad">{MAX_TICKERS}개를 넘었습니다.</span>}
          <button className="btn btn-small" disabled={!tickers.length || !!invalid.length || tooMany || !!blocked || jobRunning} title={blocked ?? undefined} onClick={fetchBars}>
            일봉 받기 (외부 연결)
          </button>
        </div>
        {job && (
          <p className="small">
            {jobRunning ? `일봉 받는 중… ${job.done}/${job.total}` : job.status === "failed" ? "일봉 조회 실패" : `일봉 받기 끝 (${job.done}/${job.total})`}
            {failedItems.length > 0 && <span className="tone-bad"> · 실패: {failedItems.map((i) => i.ticker).join(", ")}</span>}
          </p>
        )}
      </Card>

      <Card title="2. 가중치" extra={<span className="muted small">정수, 합계 100 · 비교안 최대 {MAX_ALTERNATIVES}개</span>}>
        <table className="table">
          <thead>
            <tr>
              <th>안</th>
              {KEYS.map((k) => <th key={k} className="num">{KEY_LABEL[k]}</th>)}
              <th className="num">합계</th>
              <th />
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>현재안 (확정)</td>
              {KEYS.map((k) => <td key={k} className="num">{DEFAULT[k]}</td>)}
              <td className="num">100</td>
              <td />
            </tr>
            {alternatives.map((w, index) => (
              <tr key={index}>
                <td>비교안 {index + 1}</td>
                {KEYS.map((k) => (
                  <td key={k} className="num">
                    <input
                      className="weight-input"
                      type="number"
                      min={0}
                      max={100}
                      step={1}
                      value={Number.isFinite(w[k]) ? w[k] : ""}
                      aria-label={`비교안 ${index + 1} ${KEY_LABEL[k]}`}
                      onChange={(e) => setAlternatives((list) => list.map((item, i) => (i === index ? { ...item, [k]: e.target.valueAsNumber } : item)))}
                    />
                  </td>
                ))}
                <td className={`num${total(w) !== 100 ? " tone-bad" : ""}`}>{total(w)}</td>
                <td>
                  <button className="btn btn-small" onClick={() => setAlternatives((list) => list.filter((_, i) => i !== index))}>빼기</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="toolbar">
          <button className="btn btn-small" disabled={alternatives.length >= MAX_ALTERNATIVES} onClick={() => setAlternatives((list) => [...list, { ...DEFAULT }])}>
            비교안 추가
          </button>
          {badWeights && <span className="small tone-bad">비교안의 가중치는 0~100 정수이고 합계가 100이어야 합니다.</span>}
          <button className="btn btn-primary" disabled={!canRun} onClick={runValidation}>{validating ? "계산 중…" : "검증 실행 (분할)"}</button>
          <button className="btn" disabled={!canRun} onClick={run}>{running ? "계산 중…" : "전체 백테스트 (표본 안)"}</button>
        </div>
        <p className="muted small">
          검증 실행은 데이터를 고르기용 70%와 확인용 30%로 나누고(종목 분할·시간 분할), 확인용 결과는 안 하나를 확정한 뒤에만 보여줍니다. 전체 백테스트는 모든 데이터를 한 번에 보므로 확인용 데이터도 미리 보게 됩니다. 둘 다 저장된 일봉만 쓰고(외부 연결 없음) 결과는 자동으로 저장됩니다.
        </p>
      </Card>

      {error && <ErrorBox error={error} />}
      {validation && (
        <Card title="이번 검증 결과">
          <ValidationView run={validation} onChange={(r) => { setValidation(r); void validations.reload(); }} />
        </Card>
      )}
      {result && (
        <Card title="이번 전체 백테스트 결과 (표본 안)">
          <ResultView result={result} />
        </Card>
      )}

      <Card title="전진 기록" extra={<span className="muted small">앞으로 쌓이는 주간 점수를 실제 결과와 비교</span>}>
        <ForwardCardBody />
      </Card>

      <Card title="지난 검증 실행">
        {validations.loading && !validations.data ? <Loading /> : validations.error ? <ErrorBox error={validations.error} onRetry={validations.reload} /> : (
          <ValidationHistory runs={validations.data?.runs ?? []} onChange={validations.reload} />
        )}
      </Card>

      <Card title="지난 전체 백테스트">
        {history.loading && !history.data ? <Loading /> : history.error ? <ErrorBox error={history.error} onRetry={history.reload} /> : (
          <History runs={history.data?.runs ?? []} onChange={history.reload} />
        )}
      </Card>
    </>
  );
}

function Summary({ result }: { result: BacktestResult }) {
  return (
    <p className="small">
      종목 {result.tickers.length}개 · 표본 {result.scored_samples}개 (계산 불가로 제외 {result.skipped_samples}개)
      {result.sample_from && <> · 표본 기간 {result.sample_from} ~ {result.sample_to}</>}
      {result.missing.length > 0 && <span className="tone-bad"> · 일봉 없음: {result.missing.join(", ")}</span>}
    </p>
  );
}

function ResultView({ result }: { result: BacktestResult }) {
  return (
    <>
      <Summary result={result} />
      {HORIZONS.map((h) => (
        <StatsTable key={h.id} horizon={h.id} label={h.label} sets={result.results} />
      ))}
      <p className="muted small">
        초과수익률 = 종목 수익률 − 같은 기간 SPY 수익률(%p). 양수 비율 = 초과수익률이 0보다 큰 표본의 비율. 표본 30개 미만은 "표본 적음"으로 표시합니다.
      </p>
    </>
  );
}

function StatsTable({ horizon, label, sets }: { horizon: Horizon; label: string; sets: WeightSetResult[] }) {
  return (
    <div className="table-wrap">
      <h4>{label} SPY 대비 초과수익률</h4>
      <table className="table">
        <thead>
          <tr>
            <th>점수 구간</th>
            {sets.map((s, i) => (
              <th key={i} className="num" colSpan={4}>{i === 0 ? "현재안" : `비교안 ${i}`} ({weightsText(s.weights)})</th>
            ))}
          </tr>
          <tr>
            <th />
            {sets.map((_, i) => (
              <Cells key={i} values={["표본", "평균", "중앙값", "양수 비율"]} header />
            ))}
          </tr>
        </thead>
        <tbody>
          {BUCKETS.map((b) => (
            <tr key={b.id}>
              <td>{b.label}</td>
              {sets.map((s, i) => {
                const st = s.stats[horizon][b.id];
                return (
                  <Cells
                    key={i}
                    values={[
                      <>{st.samples}{st.few_samples && st.samples > 0 && <> <Badge tone="warn">표본 적음</Badge></>}</>,
                      pctP(st.mean),
                      pctP(st.median),
                      st.positive_pct === null ? "—" : `${n(st.positive_pct).toFixed(2)}%`,
                    ]}
                  />
                );
              })}
            </tr>
          ))}
          {sets.some((s) => s.spread) && (
            <tr>
              <td className="small">차이 (70 이상 − 50 미만)</td>
              {sets.map((s, i) => (
                <Fragment key={i}>
                  <SpreadCells interval={s.spread?.[horizon]} />
                  <td />
                </Fragment>
              ))}
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

function Cells({ values, header = false }: { values: ReactNode[]; header?: boolean }) {
  return <>{values.map((v, i) => (header ? <th key={i} className="num small">{v}</th> : <td key={i} className="num">{v}</td>))}</>;
}

function History({ runs, onChange }: { runs: BacktestRun[]; onChange: () => void }) {
  const [open, setOpen] = useState<number>();
  const [group, setGroup] = useState<string>("");
  const [error, setError] = useState<ApiFailure>();
  const weightOptions = useMemo(() => [...new Set(runs.flatMap((r) => r.results.map((s) => weightsText(s.weights))))], [runs]);

  if (!runs.length) return <p className="muted">저장된 결과가 없습니다.</p>;

  const remove = async (run: BacktestRun) => {
    if (!window.confirm(`${formatDateTime(run.run_at)}에 실행한 결과를 지웁니다. 되돌릴 수 없습니다. 지울까요?`)) return;
    setError(undefined);
    try {
      await api.deleteBacktest(run.id);
      if (open === run.id) setOpen(undefined);
      onChange();
    } catch (e) {
      setError(e as ApiFailure);
    }
  };

  const grouped = group ? runs.flatMap((r) => r.results.filter((s) => weightsText(s.weights) === group).map((s) => ({ run: r, set: s }))) : [];

  return (
    <>
      {error && <ErrorBox error={error} />}
      <div className="toolbar">
        <label className="small">
          같은 가중치끼리 보기{" "}
          <select value={group} onChange={(e) => setGroup(e.target.value)} aria-label="가중치 선택">
            <option value="">전체 실행 목록</option>
            {weightOptions.map((w) => <option key={w} value={w}>{w}</option>)}
          </select>
        </label>
        <span className="muted small">가중치 순서: A1·A3·B1·B2·C1</span>
      </div>
      {group ? (
        <table className="table">
          <thead>
            <tr>
              <th>실행 시각</th>
              <th className="num">종목 수</th>
              {HORIZONS.flatMap((h) => BUCKETS.map((b) => <th key={`${h.id}${b.id}`} className="num small">{h.label} {b.label} 평균</th>))}
            </tr>
          </thead>
          <tbody>
            {grouped.map(({ run, set }) => (
              <tr key={run.id}>
                <td>{formatDateTime(run.run_at)}</td>
                <td className="num">{run.tickers.length}</td>
                {HORIZONS.flatMap((h) => BUCKETS.map((b) => {
                  const st = set.stats[h.id][b.id];
                  return <td key={`${h.id}${b.id}`} className="num">{pctP(st.mean)} <span className="muted small">({st.samples})</span></td>;
                }))}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>실행 시각</th>
              <th className="num">종목 수</th>
              <th className="num">표본</th>
              <th>가중치 안</th>
              <th className="num">13주 70 이상 평균</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <HistoryRow key={run.id} run={run} open={open === run.id} onToggle={() => setOpen(open === run.id ? undefined : run.id)} onDelete={() => remove(run)} />
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function HistoryRow({ run, open, onToggle, onDelete }: { run: BacktestRun; open: boolean; onToggle: () => void; onDelete: () => void }) {
  return (
    <>
      <tr className={`row-pick${open ? " picked" : ""}`} onClick={onToggle} aria-expanded={open}>
        <td>{formatDateTime(run.run_at)}</td>
        <td className="num">{run.tickers.length}</td>
        <td className="num">{run.scored_samples}</td>
        <td className="small">{run.results.map((s) => weightsText(s.weights)).join(" / ")}</td>
        <td className="num small">{run.results.map((s) => pctP(s.stats["13w"].high.mean)).join(" / ")}</td>
        <td>
          <button className="btn btn-small" onClick={(e) => { e.stopPropagation(); onDelete(); }}>지우기</button>
        </td>
      </tr>
      {open && (
        <tr>
          <td colSpan={6}>
            <p className="small">대상: {run.tickers.join(", ")}</p>
            <ResultView result={run} />
          </td>
        </tr>
      )}
    </>
  );
}
