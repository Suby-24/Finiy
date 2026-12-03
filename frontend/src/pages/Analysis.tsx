import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiFailure, api } from "../api/client";
import type { ChartPeriod, ChartResponse, Job, Status, SwingLevel, VolumeLevel } from "../api/types";
import { runJob, useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, Loading, Notice, PageHeader } from "../components/ui";
import { formatDateTime, formatSignedPct, formatUsd, n } from "../lib/format";

// Display only: every number below was calculated and rounded by the Python backend.
const PERIODS: { id: ChartPeriod; label: string }[] = [
  { id: "3m", label: "3개월" },
  { id: "6m", label: "6개월" },
  { id: "1y", label: "1년" },
  { id: "2y", label: "2년" },
];
const RETURN_LABEL = { "1w": "1주", "1m": "1개월", "3m": "3개월", "6m": "6개월", "1y": "1년" } as const;
const WARNING_LABEL: Record<string, string> = {
  fewer_than_200_bars: "일봉이 200개 미만이라 200일 이동평균 등 일부 값이 없습니다.",
  stale_bars: "마지막 일봉이 1주일보다 오래됐습니다. 일봉을 다시 받으세요.",
  zero_volume_days: "계산 기간에 거래량 0인 날이 있습니다.",
  flat_range: "계산 기간의 최고가와 최저가가 같아 매물대를 나눌 수 없습니다.",
};
const TICKER = /^[A-Za-z][A-Za-z0-9.-]{0,9}$/;

function blockedReason(status?: Status): string | null {
  if (!status) return "연결 확인 중";
  if (!status.massive_key_configured) return "MASSIVE_API_KEY가 설정되지 않아 일봉을 받을 수 없습니다.";
  return null;
}

const pct = (value: string | null) => formatSignedPct(value === null ? null : n(value));

export default function Analysis({ status }: { status?: Status }) {
  const balance = useApi(api.balance);
  const [input, setInput] = useState("");
  const [ticker, setTicker] = useState<string>();
  const [period, setPeriod] = useState<ChartPeriod>("1y");
  const chart = useApi<ChartResponse | null>(() => (ticker ? api.chart(ticker, period) : Promise.resolve(null)), `${ticker}|${period}`);
  const [job, setJob] = useState<Job>();
  const [jobError, setJobError] = useState<ApiFailure>();
  const [showLevels, setShowLevels] = useState(false);
  const blocked = blockedReason(status);
  const held = balance.data?.balance?.holdings.map((h) => h.ticker) ?? [];

  if (status?.demo) {
    return (
      <>
        <PageHeader title="종목 분석" />
        <Notice tone="info">데모 모드에서는 종목 분석을 쓸 수 없습니다.</Notice>
      </>
    );
  }

  const choose = (value: string) => {
    const t = value.trim().toUpperCase();
    if (!TICKER.test(t)) return;
    setTicker(t);
    setInput(t);
    setJob(undefined);
    setJobError(undefined);
  };

  const fetchBars = async () => {
    if (!ticker) return;
    if (!window.confirm(`Massive에 티커 ${ticker}와 조회 기간(최근 2년)만 보냅니다. 일봉을 받을까요?`)) return;
    setJobError(undefined);
    try {
      const finished = await runJob(() => api.refreshChart(ticker), api.job, setJob);
      if (finished.status === "failed") setJobError(new ApiFailure(0, "job_failed", finished.error ?? "일봉 조회 실패"));
    } catch (e) {
      setJobError(e as ApiFailure);
    } finally {
      void chart.reload();
    }
  };

  const running = job?.status === "running";
  const noBars = chart.error?.code === "no_bars";
  const data = chart.data ?? undefined;

  return (
    <>
      <PageHeader
        title="종목 분석"
        subtitle="저장된 일봉으로 계산합니다. '일봉 받기'를 누를 때만 Massive에 티커와 조회 기간을 보냅니다."
        actions={
          <button className="btn" disabled={!ticker || !!blocked || running} title={blocked ?? undefined} onClick={fetchBars}>
            일봉 받기 (외부 연결)
          </button>
        }
      />
      <Notice tone="warn">과거 가격·거래량 통계이며 매수·매도 권고가 아닙니다.</Notice>

      <Card>
        <div className="toolbar">
          <form
            className="inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              choose(input);
            }}
          >
            <input type="text" placeholder="티커 (예: AAPL)" value={input} onChange={(e) => setInput(e.target.value)} aria-label="티커" />
            <button className="btn btn-small btn-primary" disabled={!TICKER.test(input.trim())}>분석</button>
          </form>
          <select value={period} onChange={(e) => setPeriod(e.target.value as ChartPeriod)} aria-label="계산 기간">
            {PERIODS.map((p) => (
              <option key={p.id} value={p.id}>계산 기간 {p.label}</option>
            ))}
          </select>
        </div>
        {held.length > 0 && (
          <div className="chips">
            {held.map((t) => (
              <button key={t} className={`chip${ticker === t ? " active" : ""}`} onClick={() => choose(t)}>{t}</button>
            ))}
          </div>
        )}
        {job && (
          <p className="small">
            {job.status === "running" ? "일봉 받는 중…" : job.status === "failed" ? "일봉 조회 실패" : jobResultText(job)}
          </p>
        )}
      </Card>
      {jobError && <ErrorBox error={jobError} />}

      {!ticker ? (
        <p className="muted">보유 종목을 누르거나 티커를 입력하세요.</p>
      ) : chart.loading && !data ? (
        <Loading />
      ) : noBars ? (
        <Notice tone="info">{ticker}의 일봉이 아직 없습니다. '일봉 받기'를 누르세요.</Notice>
      ) : chart.error ? (
        <ErrorBox error={chart.error} onRetry={chart.reload} />
      ) : data ? (
        <Result data={data} showLevels={showLevels} setShowLevels={setShowLevels} />
      ) : null}
    </>
  );
}

function jobResultText(job: Job): string {
  const items = (job as Job & { items?: { status: string; count: number }[] }).items ?? [];
  const item = items[0];
  if (!item) return "완료";
  return item.status === "skipped" ? `오늘 이미 받았습니다 (일봉 ${item.count}개).` : `일봉 ${item.count}개를 받았습니다.`;
}

function Result({ data, showLevels, setShowLevels }: { data: ChartResponse; showLevels: boolean; setShowLevels: (v: boolean) => void }) {
  const a = data.analysis;
  const series = a.series.map((p) => ({ date: p.date, close: n(p.close) }));
  const levels = [
    ...a.swing.supports.map((l) => ({ y: n(l.price), kind: "support" as const })),
    ...a.swing.resistances.map((l) => ({ y: n(l.price), kind: "resistance" as const })),
    ...a.volume_profile.supports.map((l) => ({ y: n(l.mid), kind: "support" as const })),
    ...a.volume_profile.resistances.map((l) => ({ y: n(l.mid), kind: "resistance" as const })),
  ];
  const current = a.volume_profile.current_bucket === null ? undefined : a.volume_profile.buckets[a.volume_profile.current_bucket];

  return (
    <>
      <Card
        title={`${a.ticker} 종가 흐름`}
        extra={
          <label className="small">
            <input type="checkbox" checked={showLevels} onChange={(e) => setShowLevels(e.target.checked)} /> 지지·저항 점선
          </label>
        }
      >
        <p className="small">
          기준일 {a.as_of} · 종가 {formatUsd(n(a.close))} · 계산 기간 일봉 {a.bars_used}개 (저장 {a.bars_stored}개){" "}
          {data.held ? <Badge tone="info">보유</Badge> : <Badge>미보유</Badge>}
          {data.fetch && <span className="muted"> · 마지막 조회 {formatDateTime(data.fetch.fetched_at)}</span>}
        </p>
        {a.warnings.map((w) => (
          <Notice key={w} tone="warn">{WARNING_LABEL[w] ?? w}</Notice>
        ))}
        <ResponsiveContainer width="100%" height={260}>
          <LineChart data={series} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
            <CartesianGrid stroke="var(--border)" vertical={false} />
            <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={40} />
            <YAxis domain={["auto", "auto"]} tick={{ fontSize: 11 }} width={60} />
            <Tooltip formatter={(value: number) => [formatUsd(value), "종가"]} labelFormatter={(label: string) => `거래일 ${label}`} />
            <Line type="linear" dataKey="close" stroke="var(--accent)" dot={false} strokeWidth={1.5} isAnimationActive={false} />
            {showLevels &&
              levels.map((l, i) => (
                <ReferenceLine key={i} y={l.y} stroke={l.kind === "support" ? "var(--good)" : "var(--bad)"} strokeDasharray="4 4" strokeOpacity={0.6} />
              ))}
          </LineChart>
        </ResponsiveContainer>
        <p className="muted small">점 위에 마우스를 올리면 거래일과 종가가 나옵니다. 점선: 초록 지지, 주황 저항.</p>
      </Card>

      <div className="grid-2">
        <Card title="기간별 수익률" extra={<span className="muted small">달력 날짜 기준</span>}>
          <table className="table">
            <thead>
              <tr><th>기간</th><th className="num">수익률</th><th>비교일 (목표일)</th><th className="num">비교 종가</th></tr>
            </thead>
            <tbody>
              {(Object.keys(RETURN_LABEL) as (keyof typeof RETURN_LABEL)[]).map((k) => {
                const r = a.returns[k];
                return (
                  <tr key={k}>
                    <td>{RETURN_LABEL[k]}</td>
                    {r ? (
                      <>
                        <td className="num">{pct(r.pct)}</td>
                        <td>{r.base_date}{r.base_date !== r.target_date && <span className="muted small"> ({r.target_date})</span>}</td>
                        <td className="num">{formatUsd(n(r.base_close))}</td>
                      </>
                    ) : (
                      <td colSpan={3} className="muted">데이터 부족</td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
        <Card title="이동평균 대비" extra={<span className="muted small">(종가 ÷ 이동평균 − 1)</span>}>
          <table className="table">
            <thead>
              <tr><th>이동평균</th><th className="num">값</th><th className="num">괴리</th></tr>
            </thead>
            <tbody>
              {(["50", "200"] as const).map((k) => (
                <tr key={k}>
                  <td>{k}일</td>
                  <td className="num">{a.sma[k] === null ? <span className="muted">데이터 부족</span> : formatUsd(n(a.sma[k]))}</td>
                  <td className="num">{pct(a.sma_deviation_pct[k])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>

      <Card title="스윙 고점·저점 지지·저항" extra={<span className="muted small">좌우 5거래일 · 2% 이내 묶음 · 2회 이상</span>}>
        <SwingTable levels={a.swing} />
      </Card>

      <Card title="매물대 지지·저항" extra={<span className="muted small">30구간 · 평균의 1.5배 초과 구간</span>}>
        <table className="table">
          <thead>
            <tr><th>구분</th><th>가격 구간</th><th className="num">거래량 비중</th><th className="num">현재가 대비 (구간 중앙)</th></tr>
          </thead>
          <tbody>
            {[...a.volume_profile.resistances].reverse().map((l) => <VolumeRow key={l.index} kind="저항" level={l} />)}
            {current && (
              <tr>
                <td><Badge tone="info">현재 구간</Badge></td>
                <td>{formatUsd(n(current.low))} ~ {formatUsd(n(current.high))}</td>
                <td className="num">{share(current.share)}</td>
                <td className="num muted">—</td>
              </tr>
            )}
            {a.volume_profile.supports.map((l) => <VolumeRow key={l.index} kind="지지" level={l} />)}
            {!a.volume_profile.supports.length && !a.volume_profile.resistances.length && (
              <tr><td colSpan={4} className="muted">조건에 맞는 구간이 없습니다.</td></tr>
            )}
          </tbody>
        </table>
      </Card>
    </>
  );
}

const share = (value: string) => `${(n(value) * 100).toFixed(2)}%`;

function SwingTable({ levels }: { levels: { supports: SwingLevel[]; resistances: SwingLevel[] } }) {
  const rows = [...[...levels.resistances].reverse().map((l) => ({ l, kind: "저항" })), ...levels.supports.map((l) => ({ l, kind: "지지" }))];
  if (!rows.length) return <p className="muted">2회 이상 닿은 가격대가 없습니다.</p>;
  return (
    <table className="table">
      <thead>
        <tr><th>구분</th><th className="num">가격</th><th>범위</th><th className="num">닿은 횟수</th><th>마지막</th><th className="num">현재가 대비</th></tr>
      </thead>
      <tbody>
        {rows.map(({ l, kind }) => (
          <tr key={`${kind}${l.price}`}>
            <td><Badge tone={kind === "지지" ? "good" : "bad"}>{kind}</Badge></td>
            <td className="num">{formatUsd(n(l.price))}</td>
            <td>{formatUsd(n(l.low))} ~ {formatUsd(n(l.high))}</td>
            <td className="num">{l.touches}</td>
            <td>{l.last_date}</td>
            <td className="num">{pct(l.distance_pct)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function VolumeRow({ kind, level }: { kind: "지지" | "저항"; level: VolumeLevel }) {
  return (
    <tr>
      <td><Badge tone={kind === "지지" ? "good" : "bad"}>{kind}</Badge></td>
      <td>{formatUsd(n(level.low))} ~ {formatUsd(n(level.high))}</td>
      <td className="num">{share(level.share)}</td>
      <td className="num">{pct(level.distance_pct)}</td>
    </tr>
  );
}
