import CombinedAnalysis from "../components/CombinedAnalysis";
import FinancialAnalysis from "../components/FinancialAnalysis";
import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ApiFailure, api } from "../api/client";
import type { ChartPeriod, ChartResponse, Job, SellPriceKey, SellPrices, SignalResponse, SignalVariable, Status, SwingLevel, VolumeBucket, VariableScore } from "../api/types";
import { runJob, useApi } from "../api/useApi";
import { Conclusion, MoreNumbers } from "../components/Conclusion";
import { Badge, Card, ErrorBox, Loading, Notice, PageHeader } from "../components/ui";
import { PERIODS, RETURN_LABEL, WARNING_LABEL } from "../lib/chartLabels";
import { formatDateTime, formatPct, formatSignedPct, formatUsd, n } from "../lib/format";

// Display only: every number below was calculated and rounded by the Python backend.
const TICKER = /^[A-Za-z][A-Za-z0-9.-]{0,9}$/;

function blockedReason(status?: Status): string | null {
  if (!status) return "연결 확인 중";
  if (!status.massive_key_configured) return "MASSIVE_API_KEY가 설정되지 않아 일봉을 받을 수 없습니다.";
  return null;
}

const pct = (value: string | null) => formatSignedPct(value === null ? null : n(value));

export default function Analysis({ status }: { status?: Status }) {
  const [tab, setTab] = useState<"technical" | "financial" | "combined">("technical");
  const financial = tab === "financial";
  const combined = tab === "combined";
  const balance = useApi(api.balance);
  const [input, setInput] = useState("");
  const [ticker, setTicker] = useState<string>();
  const [period, setPeriod] = useState<ChartPeriod>("1y");
  const chart = useApi<ChartResponse | null>(() => (ticker ? api.chart(ticker, period) : Promise.resolve(null)), `${ticker}|${period}`);
  const signal = useApi<SignalResponse | null>(() => (ticker ? api.signal(ticker) : Promise.resolve(null)), ticker ?? "");
  const [job, setJob] = useState<Job>();
  const [jobError, setJobError] = useState<ApiFailure>();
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

  const fetchBars = async (target = ticker) => {
    if (!target) return;
    if (!window.confirm(`Massive에 티커 ${target}와 조회 기간(최근 2년)만 보냅니다. 일봉을 받을까요?`)) return;
    setJobError(undefined);
    try {
      const finished = await runJob(() => api.refreshChart(target), api.job, setJob);
      if (finished.status === "failed") setJobError(new ApiFailure(0, "job_failed", finished.error ?? "일봉 조회 실패"));
    } catch (e) {
      setJobError(e as ApiFailure);
    } finally {
      void chart.reload();
      void signal.reload();
    }
  };

  const running = job?.status === "running";
  const noBars = chart.error?.code === "no_bars";
  const data = chart.data ?? undefined;

  return (
    <>
      <PageHeader
        title="종목 분석"
        subtitle={combined ? "저장된 공시와 기술 신호 기준일의 종가를 비교합니다." : financial ? "로컬에 저장한 연간 공시를 조회합니다." : "저장된 일봉으로 계산합니다. '일봉 받기'를 누를 때만 Massive에 티커와 조회 기간을 보냅니다."}
        actions={tab === "technical" &&
          <button className="btn" disabled={!ticker || !!blocked || running} title={blocked ?? undefined} onClick={() => fetchBars()}>
            일봉 받기 (외부 연결)
          </button>
        }
      />
      <div className="chips">
        <button className={"chip"+(tab === "technical" ? " active" : "")} onClick={()=>setTab("technical")}>기술적 분석</button>
        <button className={"chip"+(financial?" active":"")} onClick={()=>setTab("financial")}>재무 분석</button>
        <button className={"chip" + (combined ? " active" : "")} onClick={() => setTab("combined")}>종합 분석</button>
      </div>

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
          <select hidden={tab !== "technical"} value={period} onChange={(e) => setPeriod(e.target.value as ChartPeriod)} aria-label="계산 기간">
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
      ) : combined ? <CombinedAnalysis key={ticker} ticker={ticker} /> : financial ? <FinancialAnalysis key={ticker} ticker={ticker}/> : chart.loading && !data ? (
        <Loading />
      ) : noBars ? (
        <Notice tone="info">{ticker}의 일봉이 아직 없습니다. '일봉 받기'를 누르세요.</Notice>
      ) : chart.error ? (
        <ErrorBox error={chart.error} onRetry={chart.reload} />
      ) : data ? (
        <>
          {signal.error && <ErrorBox error={signal.error} onRetry={signal.reload} />}
          <Result
            key={`${data.analysis.ticker}|${data.analysis.period}`}
            data={data}
            signal={signal.data ?? undefined}
            fetchSpy={blocked || running ? undefined : () => fetchBars(signal.data!.benchmark.ticker)}
            averageCost={balance.data?.balance?.holdings.find((h) => h.ticker === data.analysis.ticker)?.average_cost}
          />
        </>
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

const VAR_LABEL: Record<SignalVariable, string> = {
  A1: "A1 52주 범위 위치",
  A3: "A3 200일 평균 대비",
  B1: "B1 SPY 대비 12개월 수익률",
  B2: "B2 거래량 (20일 ÷ 1년 평균)",
  C1: "C1 아래 지지선까지 거리",
};
const VAR_RULE: Record<SignalVariable, string> = {
  A1: "최저 0% → 100점, 최고 100% → 0점",
  A3: "−20% 이하 100점, +20% 이상 0점",
  B1: "−30%p 이하 100점, +30%p 이상 0점",
  B2: "0.5배 이하 100점, 1.5배 이상 0점",
  C1: "0% 100점, 10% 이상 0점, 지지선 없으면 0점",
};
const REASON_LABEL: Record<string, string> = {
  short_history: "일봉 부족",
  flat_range: "52주 최고가 = 최저가",
  zero_volume: "1년 평균 거래량 0",
  no_support: "현재가 아래 지지선 없음",
  no_benchmark: "SPY 일봉 없음",
  benchmark_not_aligned: "SPY 마지막 일봉 날짜가 다름",
  benchmark_short_history: "SPY 일봉 부족",
};
const BUY_LABEL = { buy_candidate: ["매수 후보", "good"], watch: ["관찰", "info"], none: ["해당 없음", "neutral"] } as const;
const SPY_REASONS = ["no_benchmark", "benchmark_not_aligned", "benchmark_short_history"];

function rawText(v: VariableScore): string {
  if (v.raw === null) return "—";
  if (v.key === "B2") return `${n(v.raw).toFixed(4)}배`;
  if (v.key === "A1" || v.key === "C1") return `${n(v.raw).toFixed(2)}%`;
  return v.key === "B1" ? `${pct(v.raw).replace("%", "%p")}` : pct(v.raw);
}

function TechnicalSummary({ value }: { value: SignalResponse["technical"] }) {
  const price = (v: number | null) => v === null ? "—" : formatUsd(v);
  const trends = { up: "고점·저점 상승", down: "고점·저점 하락", mixed: "혼재 또는 보합" };
  return (
    <section aria-label="기술적 분석">
      <h3>기술적 분석</h3>
      <table className="table">
        <tbody>
          <tr><th>예상 손익비</th><td>{value.ratio === null ? "산출 불가" : value.ratio.toFixed(2) + "배"}</td></tr>
          <tr><th>가장 가까운 저항선</th><td>{price(value.resistance)}</td></tr>
          <tr><th>지지선 − 1 ATR</th><td>{price(value.stop)} <span className="muted small">· 14일 ATR {price(value.atr)}</span></td></tr>
          <tr><th>종가의 전일 고가 돌파</th><td>{value.breakout === null ? "데이터 부족" : value.breakout ? "돌파" : "미돌파"}</td></tr>
          <tr><th>최근 스윙 추세</th><td>{value.trend ? trends[value.trend] : "확정 고점·저점 부족"}</td></tr>
          <tr><th>SPY 대비 63거래일 수익률</th><td>{value.relative === null ? "비교 일봉 부족" : value.relative.toFixed(2) + "%p"}</td></tr>
        </tbody>
      </table>
      <p className="muted small">손익비는 종가에서 저항선까지의 거리와 손절 기준까지의 거리의 비율입니다. 실제 체결가와 손익은 달라질 수 있습니다. 위 지표는 매수 점수에 반영되지 않습니다.</p>
    </section>
  );
}

function SignalCard({ data }: { data: SignalResponse }) {
  const s = data.signal;
  const limit = data.weight_limit;
  const brk = data.support_break;
  const strength = data.support_strength;
  return (
    <Card title="매수·매도 규칙 점수" extra={<span className="muted small">기준일 {s.as_of} · 사용자가 정한 규칙의 결과</span>}>
      <p className="muted small">이 규칙은 과거 모의실험에서 SPY 보유보다 수익이 낮았습니다.</p>
      <p>
        매수 점수{" "}
        {s.buy_score === null ? (
          <span className="muted">계산 불가 (아래 사유)</span>
        ) : (
          <>
            <strong>{s.buy_score}</strong> → <Badge tone={BUY_LABEL[s.buy_verdict!][1]}>{BUY_LABEL[s.buy_verdict!][0]}</Badge>
          </>
        )}
        {data.held && (
          <>
            {" · "}지지선 이탈{" "}
            {brk ? (
              <>
                <Badge tone="warn">지지선 이탈</Badge>{" "}
                <span className="small">
                  {brk.break_date} 종가 {formatUsd(n(brk.close))} &lt; 지지 {formatUsd(n(brk.support))} ({formatSignedPct(n(brk.below_pct))})
                </span>
              </>
            ) : (
              <Badge>해당 없음</Badge>
            )}
            {" · "}
            <span className="muted">매도 점수 {s.sell_score ?? "계산 불가"} (참고)</span>
          </>
        )}
        {limit?.status === "exceeded" && (
          <>
            {" · "}
            <Badge tone="warn">비중 조절</Badge> <span className="small">비중 {formatPct(n(limit.weight_pct))} &gt; 상한 {formatPct(n(limit.limit_pct))}</span>
          </>
        )}
      </p>
      <p className="muted small">
        판정: 매수 70 이상 매수 후보, 50~70 관찰. {data.held
          ? "지지선 이탈: 최근 5거래일 안에 종가가 전날 기준 가장 가까운 지지선 아래로 내려감. 매도 점수(A1·A3 뒤집은 값의 평균)는 참고값이며 모의실험에서 매도 기준으로 쓴 성적이 낮았습니다. "
          : "지지선 이탈과 매도 점수는 보유 종목에만 표시합니다. "}
        {limit?.status === "unknown" && "비중 상한 확인에는 모든 보유 종목의 가격이 필요합니다. "}
      </p>
      <table className="table">
        <thead>
          <tr><th>변수</th><th className="num">값</th><th className="num">점수</th><th className="num">가중치</th><th>점수 기준</th></tr>
        </thead>
        <tbody>
          {s.variables.map((v) => (
            <tr key={v.key}>
              <td>{VAR_LABEL[v.key]}</td>
              <td className="num">
                {rawText(v)}
                {v.key === "C1" && s.support_price && <span className="muted small"> (지지 {formatUsd(n(s.support_price))})</span>}
              </td>
              <td className="num">{v.score ?? <span className="muted">—</span>}</td>
              <td className="num">{v.weight}</td>
              <td className="small">
                {v.reason ? <span className="muted">{REASON_LABEL[v.reason] ?? v.reason}</span> : VAR_RULE[v.key]}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {s.benchmark_as_of && <p className="muted small">SPY 기준일 {s.benchmark_as_of}</p>}
      {s.support_price && (strength ? (
        <details>
          <summary>지지선 신뢰도 {strength.score} / 100 · {strength.contacts}회 중 {strength.wins}회 반등
            {strength.contacts < 3 ? " · 관찰 이력 적음" : ""}
          </summary>
          <p>지지선 {formatUsd(n(s.support_price))} · 성공률 {strength.scores.rate.toFixed(1)}% ·
            반등폭 중앙값 {strength.median_atr} ATR · {strength.age === null ? "반등 성공 이력 없음" : `마지막 반등 ${strength.age}거래일 전`}</p>
          <p className="muted small">횟수 {strength.scores.count}점 · 성공률 {strength.scores.rate.toFixed(1)}점 · 강도 {strength.scores.strength.toFixed(1)}점 · 최근성 {strength.scores.recent.toFixed(1)}점</p>
          <p className="muted small">최근 252거래일 내 유사 가격대에서 접촉 후 10거래일 안에 1 ATR 반등한 기록을 평가합니다. 네 점수의 평균은 참고용입니다. 실제 반등 확률을 뜻하지 않으며 매수 점수에는 반영하지 않습니다.</p>
        </details>
      ) : <p className="muted small">지지선 신뢰도 · 평가가 끝난 접촉 이력이 없습니다.</p>)}
      <TechnicalSummary value={data.technical} />
      {data.sell_prices && <SellPriceTable prices={data.sell_prices} />}
    </Card>
  );
}

const SELL_PRICE_LABEL: Record<SellPriceKey, [string, string]> = {
  review: ["매도 검토 가격", "매도 점수가 70에 닿는 가격 (52주 범위·200일 평균은 오늘 값 고정)"],
  resistance: ["가까운 저항선", "현재가 위 가장 가까운 스윙 고점 묶음"],
  year_high: ["52주 고가", "최근 252거래일 최고가"],
  support: ["지지선 이탈 점검", "현재가 아래 가장 가까운 지지선. 이 아래로 내려가면 다시 점검"],
};

function SellPriceTable({ prices }: { prices: SellPrices }) {
  return (
    <>
      <h3 className="small">매도 가격 기준</h3>
      {prices.reason ? (
        <p className="muted small">계산 불가: {REASON_LABEL[prices.reason] ?? prices.reason}</p>
      ) : (
        <table className="table">
          <thead>
            <tr><th>항목</th><th className="num">가격</th><th className="num">현재가 대비</th><th className="num">평단가 대비</th><th>기준</th></tr>
          </thead>
          <tbody>
            {prices.levels.map((lv) => (
              <tr key={lv.key}>
                <td>
                  {lv.key === "support" && lv.basis === "year_low" ? "지지선 이탈 점검 (52주 저가)" : SELL_PRICE_LABEL[lv.key][0]}
                  {prices.primary === lv.key && <> <Badge tone="info">주 기준</Badge></>}
                  {lv.reached && <> <Badge tone="warn">도달</Badge></>}
                </td>
                <td className="num">{lv.price === null ? <span className="muted">없음</span> : formatUsd(n(lv.price))}</td>
                <td className="num">{lv.distance_pct === null ? "—" : formatSignedPct(n(lv.distance_pct))}</td>
                <td className="num">{lv.vs_cost_pct === null ? "—" : formatSignedPct(n(lv.vs_cost_pct))}</td>
                <td className="small muted">
                  {lv.key === "support" && lv.basis === "year_low" ? "아래 지지선이 없어 52주 저가를 점검 가격으로 표시" : SELL_PRICE_LABEL[lv.key][1]}
                  {lv.key === "review" && prices.primary === "resistance" && " · 현재가보다 50% 넘게 멀어 저항선을 주 기준으로 봅니다"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="muted small">현재가 {formatUsd(n(prices.close))} · 기준일 {prices.as_of}. 사용자 규칙의 계산값이며 매도 지시가 아닙니다. 수수료·세금 미반영.</p>
    </>
  );
}

// A level the user picked from a table. Swing levels are lines; volume buckets are bands.
type Picked =
  | { key: string; kind: "support" | "resistance"; type: "line"; y: number }
  | { key: string; kind: "support" | "resistance" | "current"; type: "band"; y1: number; y2: number };

const MAX_PICKED = 2;
const COLOR = { support: "var(--good)", resistance: "var(--bad)", current: "var(--accent)" } as const;

const NEAR_PCT = 3; // display wording only: how close counts as "right at" a level
const BUY_HEADLINE = { buy_candidate: "매수 후보입니다.", watch: "지켜볼 구간입니다.", none: "매수 신호 없음." } as const;
const TREND_TEXT = {
  up: "고점과 저점이 함께 오르고 있습니다",
  down: "고점과 저점이 함께 내려가고 있습니다",
  mixed: "뚜렷한 방향이 없습니다",
} as const;

function placeText(support?: SwingLevel, resistance?: SwingLevel): string {
  const near = (level?: SwingLevel) => !!level && Math.abs(n(level.distance_pct)) <= NEAR_PCT;
  if (near(support) && near(resistance)) return "지지선과 저항선 사이 좁은 구간에 있습니다.";
  if (near(support)) return "지지선 바로 위에 있습니다.";
  if (near(resistance)) return "저항선 바로 아래에 있습니다.";
  return support ? "" : "아래에 확인된 지지선이 없습니다.";
}

function levelText(level: SwingLevel | undefined, side: string): string {
  return level ? `${formatUsd(n(level.price))}, 지금보다 ${Math.abs(n(level.distance_pct)).toFixed(1)}% ${side}` : "확인된 가격대가 없습니다";
}

/** Warnings that change how the conclusion should be read; never folded. */
function Alerts({ data, signal, fetchSpy }: { data: ChartResponse; signal?: SignalResponse; fetchSpy?: () => void }) {
  const s = signal?.signal;
  const brk = signal?.support_break;
  const limit = signal?.weight_limit;
  return (
    <>
      {signal?.held && brk && (
        <Notice tone="warn">지지선 이탈: {brk.break_date} 종가 {formatUsd(n(brk.close))}가 지지선 {formatUsd(n(brk.support))} 아래로 내려갔습니다.</Notice>
      )}
      {limit?.status === "exceeded" && (
        <Notice tone="warn">비중 {formatPct(n(limit.weight_pct))}가 상한 {formatPct(n(limit.limit_pct))}를 넘었습니다.</Notice>
      )}
      {s?.new_low && <Notice tone="warn">최근 20거래일 안에 52주 신저가가 나왔습니다.</Notice>}
      {[...new Set([...data.analysis.warnings, ...(s?.warnings ?? [])])].map((w) => (
        <Notice key={w} tone="warn">{WARNING_LABEL[w] ?? w}</Notice>
      ))}
      {s?.variables.some((v) => v.reason && SPY_REASONS.includes(v.reason)) && (
        <Notice tone="info">
          매수 신호를 계산하려면 같은 날짜까지의 SPY 일봉이 필요합니다.{" "}
          <button className="btn btn-small" disabled={!fetchSpy} onClick={fetchSpy}>SPY 일봉 받기 (외부 연결)</button>
        </Notice>
      )}
    </>
  );
}

// averageCost: the user's stored average cost for a held ticker; shown locally, never sent out.
function Result({ data, signal, fetchSpy, averageCost }: { data: ChartResponse; signal?: SignalResponse; fetchSpy?: () => void; averageCost?: string }) {
  const a = data.analysis;
  const series = a.series.map((p) => ({ date: p.date, close: n(p.close) }));
  const current = a.volume_profile.current_bucket === null ? undefined : a.volume_profile.buckets[a.volume_profile.current_bucket];
  const [picked, setPicked] = useState<Picked[]>([]);
  // Same row again removes it; a third pick drops the oldest one.
  const toggle = (item: Picked) =>
    setPicked((list) => (list.some((p) => p.key === item.key) ? list.filter((p) => p.key !== item.key) : [...list, item].slice(-MAX_PICKED)));
  const isPicked = (key: string) => picked.some((p) => p.key === key);
  const support: SwingLevel | undefined = a.swing.supports[0];
  const resistance: SwingLevel | undefined = a.swing.resistances[0];
  const verdict = signal?.signal.buy_verdict;
  const headline = [signal && (verdict ? BUY_HEADLINE[verdict] : "매수 신호를 계산할 수 없습니다."), placeText(support, resistance)].filter(Boolean).join(" ");
  const trend = signal?.technical.trend;

  return (
    <>
      <Card
        title={`${a.ticker} · ${a.as_of} 종가 ${formatUsd(n(a.close))}`}
        extra={picked.length > 0 && <button className="btn btn-small" onClick={() => setPicked([])}>선 지우기</button>}
      >
        <Conclusion
          headline={headline || `${a.ticker} 종가 흐름`}
          rows={[
            ["흐름", trend ? TREND_TEXT[trend] : "판단할 자료가 부족합니다"],
            ["아래 지지선", levelText(support, "아래")],
            ["위 저항선", levelText(resistance, "위")],
          ]}
          note={(verdict === "buy_candidate" ? "이 매수 규칙은 과거 모의실험에서 SPY 보유보다 수익이 낮았습니다. " : "") + "참고용이며 매매 권고가 아닙니다."}
        >
        <Alerts data={data} signal={signal} fetchSpy={fetchSpy} />
        <ResponsiveContainer width="100%" height={260}>
          <LineChart data={series} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
            <CartesianGrid stroke="var(--border)" vertical={false} />
            <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={40} />
            <YAxis domain={["auto", "auto"]} tick={{ fontSize: 11 }} width={60} />
            <Tooltip formatter={(value: number) => [formatUsd(value), "종가"]} labelFormatter={(label: string) => `거래일 ${label}`} />
            {([["지지", support, COLOR.support], ["저항", resistance, COLOR.resistance]] as const).map(([name, level, color]) => level && (
              <ReferenceLine
                key={name}
                y={n(level.price)}
                stroke={color}
                strokeDasharray="4 4"
                ifOverflow="extendDomain"
                label={{ value: `${name} ${formatUsd(n(level.price))}`, position: name === "지지" ? "insideBottomRight" : "insideTopRight", fill: color, fontSize: 11 }}
              />
            ))}
            {picked.map((p) =>
              p.type === "line" ? (
                <ReferenceLine key={p.key} y={p.y} stroke={COLOR[p.kind]} strokeDasharray="4 4" ifOverflow="extendDomain" />
              ) : (
                <ReferenceArea key={p.key} y1={p.y1} y2={p.y2} fill={COLOR[p.kind]} fillOpacity={0.15} stroke={COLOR[p.kind]} strokeOpacity={0.4} ifOverflow="extendDomain" />
              ),
            )}
            {averageCost && (
              <ReferenceLine
                y={n(averageCost)}
                stroke="var(--warn)"
                strokeWidth={1.5}
                ifOverflow="extendDomain"
                label={{ value: `평단 ${formatUsd(n(averageCost))}`, position: "insideTopLeft", fill: "var(--warn)", fontSize: 11 }}
              />
            )}
            <Line type="linear" dataKey="close" stroke="var(--accent)" dot={false} strokeWidth={1.5} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
        </Conclusion>
      </Card>

      <MoreNumbers>
      <p className="muted small">
        계산 기간 일봉 {a.bars_used}개 (저장 {a.bars_stored}개){data.fetch && ` · 마지막 조회 ${formatDateTime(data.fetch.fetched_at)}`} · 지지·저항 표의 행을 누르면 위 그래프에 표시됩니다(최대 {MAX_PICKED}개, 다시 누르면 해제).
      </p>
      {signal && <SignalCard data={signal} />}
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

      <Card title="스윙 고점·저점 지지·저항" extra={<span className="muted small">좌우 5거래일 · 2% 이내 묶음 · 2회 이상 · 행을 누르면 그래프에 표시</span>}>
        <SwingTable levels={a.swing} isPicked={isPicked} onPick={toggle} />
      </Card>

      <Card title="매물대 지지·저항" extra={<span className="muted small">30구간 · 평균의 1.5배 초과 구간 · 행을 누르면 그래프에 표시</span>}>
        <table className="table">
          <thead>
            <tr><th>구분</th><th>가격 구간</th><th className="num">거래량 비중</th><th className="num">현재가 대비 (구간 중앙)</th></tr>
          </thead>
          <tbody>
            {[...a.volume_profile.resistances].reverse().map((l) => (
              <VolumeRow key={l.index} kind="resistance" bucket={l} distance={l.distance_pct} isPicked={isPicked} onPick={toggle} />
            ))}
            {current && <VolumeRow kind="current" bucket={current} distance={null} isPicked={isPicked} onPick={toggle} />}
            {a.volume_profile.supports.map((l) => (
              <VolumeRow key={l.index} kind="support" bucket={l} distance={l.distance_pct} isPicked={isPicked} onPick={toggle} />
            ))}
            {!a.volume_profile.supports.length && !a.volume_profile.resistances.length && (
              <tr><td colSpan={4} className="muted">조건에 맞는 구간이 없습니다.</td></tr>
            )}
          </tbody>
        </table>
      </Card>
      </MoreNumbers>
    </>
  );
}

const share = (value: string) => `${(n(value) * 100).toFixed(2)}%`;
const KIND_LABEL = { support: ["지지", "good"], resistance: ["저항", "bad"], current: ["현재 구간", "info"] } as const;

function SwingTable({
  levels,
  isPicked,
  onPick,
}: {
  levels: { supports: SwingLevel[]; resistances: SwingLevel[] };
  isPicked: (key: string) => boolean;
  onPick: (item: Picked) => void;
}) {
  const rows = [
    ...[...levels.resistances].reverse().map((l) => ({ l, kind: "resistance" as const })),
    ...levels.supports.map((l) => ({ l, kind: "support" as const })),
  ];
  if (!rows.length) return <p className="muted">2회 이상 닿은 가격대가 없습니다.</p>;
  return (
    <table className="table">
      <thead>
        <tr><th>구분</th><th className="num">가격</th><th>범위</th><th className="num">닿은 횟수</th><th>마지막</th><th className="num">현재가 대비</th></tr>
      </thead>
      <tbody>
        {rows.map(({ l, kind }) => {
          const key = `swing-${kind}-${l.price}`;
          return (
            <tr
              key={key}
              className={`row-pick${isPicked(key) ? " picked" : ""}`}
              onClick={() => onPick({ key, kind, type: "line", y: n(l.price) })}
              aria-pressed={isPicked(key)}
            >
              <td><Badge tone={KIND_LABEL[kind][1]}>{KIND_LABEL[kind][0]}</Badge></td>
              <td className="num">{formatUsd(n(l.price))}</td>
              <td>{formatUsd(n(l.low))} ~ {formatUsd(n(l.high))}</td>
              <td className="num">{l.touches}</td>
              <td>{l.last_date}</td>
              <td className="num">{pct(l.distance_pct)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function VolumeRow({
  kind,
  bucket,
  distance,
  isPicked,
  onPick,
}: {
  kind: "support" | "resistance" | "current";
  bucket: VolumeBucket;
  distance: string | null;
  isPicked: (key: string) => boolean;
  onPick: (item: Picked) => void;
}) {
  const key = `volume-${bucket.index}`;
  return (
    <tr
      className={`row-pick${isPicked(key) ? " picked" : ""}`}
      onClick={() => onPick({ key, kind, type: "band", y1: n(bucket.low), y2: n(bucket.high) })}
      aria-pressed={isPicked(key)}
    >
      <td><Badge tone={KIND_LABEL[kind][1]}>{KIND_LABEL[kind][0]}</Badge></td>
      <td>{formatUsd(n(bucket.low))} ~ {formatUsd(n(bucket.high))}</td>
      <td className="num">{share(bucket.share)}</td>
      <td className="num">{distance === null ? <span className="muted">—</span> : pct(distance)}</td>
    </tr>
  );
}
