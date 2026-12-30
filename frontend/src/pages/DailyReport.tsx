import { useEffect, useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { DailyReport as Report, DailyReportCheck, DailyReportHolding, Job, Status } from "../api/types";
import { runJob, useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, Loading, Notice, PageHeader, Stat } from "../components/ui";
import { formatDateTime, formatPct, formatSignedPct, formatSignedUsd, formatUsd, n, pnlTone } from "../lib/format";
import { refreshBlocked } from "./Market";

const SECONDS_PER_CALL = 15; // free-plan spacing, measured 13.5 to 15.6 seconds
const NEWS_CALLS = 3;

// The job keeps running on the server when this page is left, so coming back can show it again.
let activeJob: string | undefined;

const koDate = (iso: string) => `${Number(iso.slice(5, 7))}월 ${Number(iso.slice(8, 10))}일`;
const points = (value: string | null) => (value === null ? "—" : formatSignedPct(n(value)).replace("%", "%p"));
const tone = (value: string | null) => (value === null ? undefined : pnlTone(n(value)));

function duration(calls: number): string {
  const seconds = calls * SECONDS_PER_CALL;
  return seconds < 60 ? `${seconds}초` : `${Math.floor(seconds / 60)}분${seconds % 60 ? ` ${seconds % 60}초` : ""}`;
}

export default function DailyReport({ status }: { status?: Status }) {
  const list = useApi(api.dailyReports);
  const balance = useApi(api.balance);
  const [chosen, setChosen] = useState<string>();
  const [job, setJob] = useState<Job>();
  const [error, setError] = useState<ApiFailure>();
  const [version, setVersion] = useState(0);

  const reports = list.data?.reports ?? [];
  const day = chosen ?? reports[0]?.report_date;
  const report = useApi(async () => (day ? (await api.dailyReport(day)).report : undefined), `${day}:${version}`);
  const running = job?.status === "running";
  const held = balance.data?.balance?.holdings.map((h) => h.ticker) ?? [];
  const tickers = ["SPY", ...held.filter((t) => t !== "SPY")];
  const blocked = refreshBlocked(status);

  const follow = async (start: () => Promise<{ job: { id: string } }>) => {
    setError(undefined);
    try {
      const finished = await runJob(
        async () => {
          const started = await start();
          activeJob = started.job.id;
          return started;
        },
        api.job,
        setJob,
      );
      if (finished.status === "failed") {
        setError(new ApiFailure(0, "job_failed", `리포트를 발행하지 못했습니다. 지난 리포트는 그대로입니다. (${finished.error ?? "알 수 없는 오류"})`));
      } else {
        await list.reload();
        setChosen(finished.result?.report_date);
        setVersion((v) => v + 1);
      }
    } catch (e) {
      setError(e as ApiFailure);
    } finally {
      activeJob = undefined;
      setJob(undefined);
    }
  };

  useEffect(() => {
    if (activeJob) {
      const id = activeJob;
      void follow(async () => ({ job: { id } }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <>
      <PageHeader
        title="데일리 리포트"
        subtitle="가장 최근 미국 장 마감일의 내 포트폴리오 변화 · 일 종가 기준"
        actions={
          <>
            {reports.length > 0 && (
              <select aria-label="지난 리포트" value={day} onChange={(e) => setChosen(e.target.value)}>
                {reports.map((r) => (
                  <option key={r.report_date} value={r.report_date}>
                    {r.report_date}{r.status === "partial" ? " (일부)" : ""}
                  </option>
                ))}
              </select>
            )}
            <button className="btn btn-primary" disabled={!!blocked || running || held.length === 0} onClick={() => void follow(api.publishDailyReport)}>
              리포트 발행 (외부 연결)
            </button>
          </>
        }
      />
      {blocked && status && <Notice tone="info">리포트 발행 비활성: {blocked}</Notice>}
      {balance.data && held.length === 0 && (
        <Notice tone="info">
          저장된 보유 종목이 없습니다. <a className="link-btn" href="#/balance">잔고 입력하러 가기</a>
        </Notice>
      )}
      {!blocked && held.length > 0 && !running && (
        <p className="muted small">
          누르면 Massive에 티커와 조회 기간만 보냅니다: {tickers.join(", ")}. 최대 약 {duration(tickers.length + NEWS_CALLS)} 걸리며, 이미 받은 종목은 건너뜁니다.
        </p>
      )}
      {job && running && (
        <Card>
          <div>
            {job.done < job.total - 1 ? `일봉 ${job.done}/${job.total - 1}` : "뉴스 받는 중"}{" "}
            <span className="muted small">(무료 한도 때문에 종목마다 약 15초 간격. 다른 화면으로 가도 계속됩니다.)</span>
          </div>
          <div className="progress"><span style={{ width: `${(job.done / job.total) * 100}%` }} /></div>
        </Card>
      )}
      {error && <ErrorBox error={error} />}
      {list.error ? <ErrorBox error={list.error} onRetry={list.reload} /> : list.data && reports.length === 0 && !running ? (
        <Card><p className="muted">아직 발행한 리포트가 없습니다.</p></Card>
      ) : null}
      {report.error ? <ErrorBox error={report.error} onRetry={report.reload} /> : report.data ? <Body report={report.data} /> : report.loading && day ? <Loading /> : null}
    </>
  );
}

function Body({ report }: { report: Report }) {
  const c = report.change;
  const partial = c.covered < c.holdings;
  return (
    <>
      <Card title={koDate(report.report_date)} extra={partial ? <Badge tone="warn">일부 종목 기준</Badge> : undefined}>
        <p className="conclusion-head">{report.summary}</p>
        <p className="muted small">
          거래일 {report.report_date}
          {report.previous_date ? `, 직전 거래일 ${report.previous_date} 종가와 비교` : ", 비교할 직전 거래일 자료 없음"}
          {" "}· 총자산은 이 날의 종가 기준이라 대시보드와 다를 수 있습니다.
        </p>
      </Card>

      {report.notes.includes("before_expected") && <Notice tone="info">더 최근 거래일의 자료가 없습니다. 휴장일이거나 아직 자료가 올라오지 않았습니다.</Notice>}
      {report.notes.includes("balance_newer") && (
        <Notice tone="warn">잔고 기준일({report.balance_date})이 직전 거래일보다 늦습니다. 그 사이의 매매나 입출금 때문에 실제 변화와 다를 수 있습니다.</Notice>
      )}
      {report.split_tickers.length > 0 && (
        <Notice tone="warn">{report.split_tickers.join(", ")}: 과거 가격이 바뀌었습니다. 주식 분할일 수 있으니 잔고의 수량과 평단가를 확인하세요.</Notice>
      )}

      <div className="stat-grid" style={{ marginBottom: 16 }}>
        <Stat label="총자산" value={c.total === null ? "—" : formatUsd(n(c.total))} hint={c.total === null ? "가격이 없는 종목이 있어 계산하지 않음" : "현금 포함"} />
        <Stat
          label={partial ? `증감액 (${c.holdings}개 중 ${c.covered}개 종목)` : "증감액 · 증감률"}
          value={c.amount === null ? "—" : formatSignedUsd(n(c.amount))}
          tone={tone(c.amount)}
          aside={c.pct !== null ? <Badge tone={tone(c.pct) ?? "neutral"}>{formatSignedPct(n(c.pct))}</Badge> : undefined}
          hint={c.pct === null ? "일부 종목이 빠져 증감률은 계산하지 않음" : "직전 거래일 총자산 대비"}
        />
        <Stat label="SPY와의 차이" value={points(c.vs_spy)} tone={tone(c.vs_spy)} hint={c.spy_pct === null ? "비교하지 않음" : `SPY ${formatSignedPct(n(c.spy_pct))}`} />
      </div>

      <Impact holdings={report.holdings} />
      <Profit holdings={report.holdings} />
      <Checks checks={report.checks} day={report.report_date} />
      <News report={report} />
      <p className="muted small">지금 저장된 잔고를 직전 거래일에도 갖고 있었다고 가정했습니다. 배당금은 반영하지 않습니다.</p>
    </>
  );
}

const REASON = { no_report_bar: "이 날의 일봉 없음", no_previous_bar: "직전 거래일 일봉 없음" } as const;

function Impact({ holdings }: { holdings: DailyReportHolding[] }) {
  return (
    <Card title="종목별 영향" extra={<span className="muted small">금액이 큰 순서</span>}>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr><th>종목</th><th className="num">등락률</th><th className="num">내 자산에 준 금액</th><th className="num">총자산에 준 영향</th></tr>
          </thead>
          <tbody>
            {holdings.map((h) => (
              <tr key={h.ticker}>
                <td className="ticker">{h.ticker}</td>
                {h.reason ? (
                  <td className="muted" colSpan={3}>확인 못 함 · {REASON[h.reason]}</td>
                ) : (
                  <>
                    <td className={`num tone-${tone(h.change_pct) ?? "neutral"}`}>{formatSignedPct(h.change_pct === null ? null : n(h.change_pct))}</td>
                    <td className={`num tone-${tone(h.impact) ?? "neutral"}`}>{h.impact === null ? "—" : formatSignedUsd(n(h.impact))}</td>
                    <td className="num">{points(h.impact_pct)}</td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Profit({ holdings }: { holdings: DailyReportHolding[] }) {
  const givenBack = (h: DailyReportHolding) => (h.pnl_pct === null || h.peak_pnl_pct === null ? -1 : n(h.peak_pnl_pct) - n(h.pnl_pct));
  const rows = holdings
    .filter((h) => h.close !== null)
    .sort((a, b) => Number(b.stage_new) - Number(a.stage_new) || givenBack(b) - givenBack(a) || a.ticker.localeCompare(b.ticker));
  const missing = holdings.filter((h) => h.close === null);
  const pct = (value: string | null) => formatSignedPct(value === null ? null : n(value));
  return (
    <Card title="수익 지키기" extra={<span className="muted small">최근 252거래일 최고 종가 기준</span>}>
      {rows.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>종목</th>
                <th className="num">지금 수익률</th>
                <th className="num">고점 때 수익률</th>
                <th className="num">고점 대비 하락</th>
                <th>고점 날짜</th>
                <th>익절 기준</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((h) => (
                <tr key={h.ticker}>
                  <td className="ticker">{h.ticker}</td>
                  <td className={`num tone-${tone(h.pnl_pct) ?? "neutral"}`}>{pct(h.pnl_pct)}</td>
                  <td className="num">{pct(h.peak_pnl_pct)}</td>
                  <td className="num">{pct(h.from_peak_pct)}</td>
                  <td>
                    {h.peak_date}
                    {h.peak_bars < 252 && <div className="muted small">최근 {h.peak_bars}거래일 기준</div>}
                  </td>
                  <td>
                    {!h.stage ? "—" : h.stage_new ? (
                      <><Badge tone="warn">+{h.stage * 50}% 단계에 새로 도달</Badge> 남은 주식의 1/3 매도 검토</>
                    ) : (
                      `+${h.stage * 50}% 단계`
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {missing.length > 0 && <p className="muted small">확인 못 함(이 날의 일봉 없음): {missing.map((h) => h.ticker).join(", ")}</p>}
      <p className="muted small">고점은 이 종목을 사기 전일 수도 있습니다. 매도 지시가 아니라 내가 정한 기준에 따른 표시입니다. 이미 판 단계는 채팅의 매도 검토에서 '처리함'을 누르면 다음 리포트부터 새 단계로 나오지 않습니다.</p>
    </Card>
  );
}

const FETCH_ERROR = { rate_limited: "호출 한도 초과", provider_error: "받기 실패" } as const;

function checkText(c: DailyReportCheck, day: string): string {
  if (c.kind === "limit") {
    return c.state === "hit"
      ? `비중 ${formatPct(n(c.weight_pct))}, 내가 정한 상한 ${n(c.limit_pct)}% 초과`
      : "비중 상한을 확인하지 못했습니다. 가격이 없는 종목이 있습니다.";
  }
  if (c.kind === "support") {
    if (c.state === "hit") return `${c.break_date === day ? "이 날" : koDate(c.break_date!)} 지지선 ${formatUsd(n(c.support))} 아래로 마감 (${formatUsd(n(c.close))})`;
    return c.reason === "short_history" ? "지지선 이탈을 확인하지 못했습니다. 일봉이 부족합니다." : "지지선 이탈을 확인하지 못했습니다. 아래에 지지선이 없습니다.";
  }
  const why = [c.last_bar ? `마지막 일봉 ${c.last_bar}` : "저장된 일봉 없음", c.fetch_error && FETCH_ERROR[c.fetch_error]].filter(Boolean).join(", ");
  return c.reason === "no_previous_bar"
    ? `직전 거래일 일봉이 없어 하루 변화를 확인하지 못했습니다.`
    : `이 날의 일봉이 없어 변화, 수익률, 비중, 지지선을 확인하지 못했습니다. (${why})`;
}

function Checks({ checks, day }: { checks: DailyReportCheck[]; day: string }) {
  return (
    <Card title="확인할 것">
      {checks.length === 0 ? (
        <p className="muted">확인할 것이 없습니다.</p>
      ) : (
        <ul className="log-list">
          {[...checks].sort((a, b) => Number(a.state === "unknown") - Number(b.state === "unknown")).map((c, i) => (
            <li key={i}>
              <Badge tone={c.state === "hit" ? "warn" : "neutral"}>{c.state === "hit" ? "확인 필요" : "확인 못 함"}</Badge>
              <span>{c.ticker && <strong>{c.ticker} </strong>}{checkText(c, day)}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function News({ report }: { report: Report }) {
  if (report.news.length === 0) return null;
  return (
    <Card title="관련 뉴스" extra={<span className="muted small">하루 3% 이상 움직인 종목 · 최근 7일</span>}>
      <Notice tone="info">등락의 원인이라는 뜻은 아닙니다. 제목만 표시하며 기사 원문은 읽지 않습니다.</Notice>
      {report.news.map((group) => (
        <div key={group.ticker}>
          <p style={{ margin: "8px 0 0" }}>
            <strong className="ticker">{group.ticker}</strong>
            {group.failed && <span className="muted small"> 새 뉴스를 받지 못했습니다.</span>}
            {group.items.length === 0 && <span className="muted small"> 표시할 기사가 없습니다.</span>}
          </p>
          <ul className="news-list">
            {group.items.map((item) => (
              <li key={item.url} className="news-item">
                <a className="news-title" href={item.url} target="_blank" rel="noopener noreferrer">{item.title}</a>
                <span className="muted small">{formatDateTime(item.published_at)} · {item.publisher ?? "출처 미상"}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </Card>
  );
}
