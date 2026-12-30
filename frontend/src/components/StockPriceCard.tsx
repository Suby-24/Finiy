import { useState } from "react";
import { api } from "../api/client";
import type { Job, StockPrice } from "../api/types";
import { runJob } from "../api/useApi";
import { formatSignedPct, formatSignedUsd, formatUsd, n, pnlTone, PRICE_SOURCE } from "../lib/format";
import { Badge, Notice } from "./ui";

/** Price shown above a company analysis in chat. Only the button contacts Massive (ticker only). */
export function StockPriceCard({ initial }: { initial: StockPrice }) {
  const [p, setPrice] = useState(initial);
  const [state, setState] = useState<"idle" | "running" | "done">("idle");
  const [error, setError] = useState<string>();

  const refresh = async () => {
    setState("running");
    setError(undefined);
    try {
      const job = await runJob(() => api.refreshPrices([p.ticker]), api.job, () => {});
      const { price } = await api.stockPrice(p.ticker);
      setPrice(price);
      const items = (job as Job & { items?: { status: string; error: string | null }[] }).items ?? [];
      const failed = items.find((i) => i.status === "failed");
      if (job.status === "failed" || failed) throw new Error(failed?.error ?? job.error ?? "갱신 실패");
      setState("done");
    } catch (e) {
      setState("idle");
      setError((e as Error).message);
    }
  };

  return (
    <div className="result-card" style={{ marginBottom: 8 }}>
      <strong>{p.ticker} 주가</strong> <Badge>실시간 아님</Badge>
      {p.price === null ? (
        <p>저장된 가격이 없습니다.</p>
      ) : (
        <>
          <p style={{ margin: "4px 0" }}>
            <strong>{formatUsd(n(p.price))}</strong>{" "}
            {p.change !== null && p.change_pct !== null ? (
              <span className={`tone-${pnlTone(n(p.change)) ?? "neutral"}`}>{formatSignedUsd(n(p.change))} ({formatSignedPct(n(p.change_pct))})</span>
            ) : (
              <span className="muted small">직전 거래일 가격이 없어 등락을 계산하지 않았습니다.</span>
            )}
          </p>
          <div className="muted small">
            {p.price_date} · {p.source && PRICE_SOURCE[p.source]}{p.previous_date && ` · ${p.previous_date} 종가 대비`}
          </div>
        </>
      )}
      {p.stale && state === "done" && <p className="muted small">더 최근 종가가 아직 없습니다. 휴장일이었거나 아직 나오지 않았을 수 있습니다.</p>}
      {p.stale && state !== "done" && (
        <p>
          {p.price !== null && <span className="small">{p.expected_date} 종가보다 오래된 가격입니다. </span>}
          <button className="btn btn-small" disabled={state === "running"} onClick={() => void refresh()}>
            {state === "running" ? "받는 중…" : "최신 종가 받기 (Massive에 티커만 전송)"}
          </button>
        </p>
      )}
      {p.price_date !== initial.price_date && <p className="muted small">재무 분석을 새 가격으로 보려면 다시 질문하세요.</p>}
      {error && <Notice tone="bad">가격을 받지 못했습니다: {error}</Notice>}
      {p.bar_date && p.price_date && p.bar_date < p.price_date && (
        <div className="muted small">차트, 매수 점수, 종합 분석은 {p.bar_date} 일봉 기준입니다. <a href="#/analysis">종목 분석 화면</a>에서 일봉을 받으면 최신으로 바뀝니다.</div>
      )}
    </div>
  );
}
