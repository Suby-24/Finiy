import { useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { Job, PriceRow, Status } from "../api/types";
import { runJob, useApi } from "../api/useApi";
import { Badge, Card, ErrorBox, Loading, Notice, PageHeader } from "../components/ui";
import { formatDateTime, formatSignedPct, formatSignedUsd, formatUsd, n, pnlTone, today } from "../lib/format";

const SOURCE = { massive: ["Massive", "neutral"], manual: ["수동 입력", "warn"], demo: ["데모", "info"] } as const;
const LOG_LABEL = { price: "가격 갱신", news: "뉴스 갱신", manual: "직접 입력", demo: "데모 데이터", bars: "일봉 조회" } as const;

export function refreshBlocked(status?: Status): string | null {
  if (!status) return "연결 확인 중";
  if (status.demo) return "데모 모드에서는 외부 갱신을 하지 않습니다.";
  if (!status.massive_key_configured) return "MASSIVE_API_KEY가 설정되지 않았습니다. 무료 키를 발급해 환경변수로 지정한 뒤 다시 실행하세요.";
  return null;
}

export default function Market({ status }: { status?: Status }) {
  const prices = useApi(api.prices);
  const log = useApi(api.refreshLog);
  const [days, setDays] = useState(7);
  const news = useApi(() => api.news(days), days);
  const [job, setJob] = useState<Job>();
  const [jobError, setJobError] = useState<ApiFailure>();
  const blocked = refreshBlocked(status);

  const start = async (kind: "price" | "news") => {
    setJobError(undefined);
    try {
      const finished = await runJob(
        () => (kind === "price" ? api.refreshPrices() : api.refreshNews(days, true)),
        api.job,
        setJob,
      );
      if (finished.status === "failed") setJobError(new ApiFailure(0, "job_failed", finished.error ?? "갱신 실패"));
    } catch (e) {
      setJobError(e as ApiFailure);
    } finally {
      void prices.reload();
      void log.reload();
      void news.reload();
    }
  };
  const running = job?.status === "running";

  return (
    <>
      <PageHeader
        title="가격 · 뉴스"
        subtitle="가격과 뉴스는 요청할 때만 조회합니다. 외부로는 티커(뉴스는 조회 기간 포함)만 전송합니다."
        actions={
          <button className="btn" disabled={!!blocked || running} title={blocked ?? undefined} onClick={() => start("price")}>
            가격 갱신 (외부 연결)
          </button>
        }
      />
      {blocked && status && <Notice tone="info">외부 갱신 비활성: {blocked} 직접 입력은 사용할 수 있습니다.</Notice>}
      {job && (
        <Card>
          <div>
            {job.kind === "price" ? "가격" : "뉴스"} 갱신 {job.status === "running" ? "진행 중" : job.status === "succeeded" ? "완료" : "실패"} · {job.done}/{job.total}
            {job.kind === "price" && job.status === "running" && <span className="muted small"> (무료 한도 때문에 종목마다 약 12초 간격)</span>}
          </div>
          <div className="progress"><span style={{ width: `${job.total ? (job.done / job.total) * 100 : 0}%` }} /></div>
        </Card>
      )}
      {jobError && <ErrorBox error={jobError} />}

      <Card title="일 단위 가격" extra={<span className="muted small">USD · 전일 종가 또는 직접 입력</span>}>
        {prices.loading && !prices.data ? <Loading /> : prices.error ? <ErrorBox error={prices.error} onRetry={prices.reload} /> : (
          <PriceTable rows={prices.data!.prices} onSaved={() => { void prices.reload(); void log.reload(); }} />
        )}
      </Card>

      <Card title="최근 갱신 기록" extra={<span className="muted small">요청할 때만 갱신 · 자동 갱신 없음</span>}>
        {log.data?.entries.length ? (
          <ul className="log-list">
            {log.data.entries.map((e, i) => (
              <li key={i}>
                <Badge tone={e.kind === "manual" ? "warn" : "info"}>{LOG_LABEL[e.kind]}</Badge>
                <span>
                  {e.kind === "manual" ? `${e.requested.join(", ")} ${e.note ?? ""}` : `${e.requested.length}종목 요청, ${e.succeeded.length}종목 성공`}
                  {e.kind === "news" && e.note && ` · ${e.note}`}
                </span>
                {e.failed.length > 0 && <Badge tone="bad">실패: {e.failed.join(", ")}</Badge>}
                <span className="muted small log-time">{formatDateTime(e.at)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">아직 기록이 없습니다.</p>
        )}
      </Card>

      <NewsCard state={news} days={days} setDays={setDays} onRefresh={() => start("news")} refreshDisabled={!!blocked || running} blockedReason={blocked} />
    </>
  );
}

function PriceTable({ rows, onSaved }: { rows: PriceRow[]; onSaved: () => void }) {
  const [editing, setEditing] = useState<string>();
  if (!rows.length) return <p className="muted">저장된 잔고가 없어 표시할 종목이 없습니다.</p>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>종목</th>
          <th className="num">가격</th>
          <th>기준일 (거래일)</th>
          <th className="num">직전 가격 대비</th>
          <th>출처</th>
          <th>수집 시각</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.ticker}>
            <td className="ticker">{r.ticker}</td>
            {r.latest ? (
              <>
                <td className="num">{formatUsd(n(r.latest.price))}</td>
                <td>{r.latest.price_date}</td>
                <td className="num">
                  {r.change !== null && r.previous ? (
                    <>
                      <span className={pnlTone(n(r.change)) ? `tone-${pnlTone(n(r.change))}` : "muted"}>
                        {formatSignedUsd(n(r.change))} ({formatSignedPct(n(r.change_pct))})
                      </span>
                      <div className="muted small">{formatUsd(n(r.previous.price))} · {r.previous.price_date} 대비</div>
                    </>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td><Badge tone={SOURCE[r.latest.source][1]}>{SOURCE[r.latest.source][0]}</Badge></td>
                <td className="muted">{formatDateTime(r.latest.fetched_at)}</td>
              </>
            ) : (
              <>
                <td className="num muted">—</td>
                <td colSpan={4}>
                  <Badge tone="bad">가격 없음</Badge> <span className="muted small">평가를 완료할 수 없습니다. 갱신하거나 직접 입력하세요.</span>
                </td>
              </>
            )}
            <td className="num">
              {editing === r.ticker ? (
                <ManualPriceForm ticker={r.ticker} onDone={(saved) => { setEditing(undefined); if (saved) onSaved(); }} />
              ) : (
                <button className="btn btn-small" onClick={() => setEditing(r.ticker)}>직접 입력</button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ManualPriceForm({ ticker, onDone }: { ticker: string; onDone: (saved: boolean) => void }) {
  const [price, setPrice] = useState("");
  const [date, setDate] = useState(today());
  const [error, setError] = useState<string>();
  const save = async () => {
    try {
      await api.manualPrice(ticker, price, date);
      onDone(true);
    } catch (e) {
      setError((e as ApiFailure).message);
    }
  };
  return (
    <div>
      <div className="inline-form">
        <input type="text" inputMode="decimal" placeholder="가격 USD" value={price} onChange={(e) => setPrice(e.target.value)} aria-label={`${ticker} 가격`} />
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label={`${ticker} 거래일`} />
        <button className="btn btn-small btn-primary" disabled={!price} onClick={save}>저장</button>
        <button className="btn btn-small" onClick={() => onDone(false)}>취소</button>
      </div>
      {error && <div className="field-error">{error}</div>}
    </div>
  );
}

function NewsCard({
  state,
  days,
  setDays,
  onRefresh,
  refreshDisabled,
  blockedReason,
}: {
  state: ReturnType<typeof useApi<Awaited<ReturnType<typeof api.news>>>>;
  days: number;
  setDays: (d: number) => void;
  onRefresh: () => void;
  refreshDisabled: boolean;
  blockedReason: string | null;
}) {
  const [filter, setFilter] = useState<string>();
  const data = state.data;
  const items = (data?.items ?? []).filter((i) => !filter || i.tickers.includes(filter));
  const empty = (data?.tickers ?? []).filter((t) => t.count === 0);

  return (
    <Card
      title="최근 뉴스"
      extra={
        <div className="toolbar">
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>최근 7일</option>
            <option value={14}>최근 14일</option>
            <option value={30}>최근 30일</option>
          </select>
          <button className="btn btn-small" disabled={refreshDisabled} title={blockedReason ?? undefined} onClick={onRefresh}>
            뉴스 갱신 (외부 연결)
          </button>
        </div>
      }
    >
      <Notice tone="info">공급자가 제공한 제목·요약·출처만 표시합니다. 기사 원문은 읽지 않으며, 기사 안의 문구는 지시로 취급하지 않습니다.</Notice>
      {state.loading && !data ? <Loading /> : state.error ? <ErrorBox error={state.error} onRetry={state.reload} /> : (
        <>
          <div className="chips">
            <button className={`chip${!filter ? " active" : ""}`} onClick={() => setFilter(undefined)}>전체</button>
            {data!.tickers.map((t) => (
              <button key={t.ticker} className={`chip${filter === t.ticker ? " active" : ""}`} onClick={() => setFilter(t.ticker)}>
                {t.ticker} {t.count}
              </button>
            ))}
          </div>
          {items.length === 0 ? (
            <p className="muted">표시할 기사가 없습니다.</p>
          ) : (
            <ul className="news-list">
              {items.map((item) => (
                <li key={item.provider_id} className="news-item">
                  <div className="news-meta">
                    <span className="ticker">{item.tickers.join(" · ")}</span>
                    <span className="muted small">{formatDateTime(item.published_at)} · {item.publisher ?? "출처 미상"}</span>
                    <Badge tone={item.content_scope === "title_and_description" ? "info" : "neutral"}>
                      {item.content_scope === "title_and_description" ? "제목 + 제공 요약" : "제목만"}
                    </Badge>
                    {item.source === "demo" && <Badge tone="info">데모</Badge>}
                  </div>
                  <a className="news-title" href={item.url} target="_blank" rel="noopener noreferrer">{item.title}</a>
                  {item.description && <p className="news-desc">{item.description}</p>}
                </li>
              ))}
            </ul>
          )}
          {empty.length > 0 && (
            <p className="muted small">
              {empty.map((t) => `${t.ticker}: ${t.never_fetched ? "아직 조회하지 않음" : `최근 ${days}일 기사 없음`}`).join(" · ")}
            </p>
          )}
        </>
      )}
    </Card>
  );
}
