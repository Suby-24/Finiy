import { type ReactNode, useState } from "react";
import { type ApiFailure, api } from "../api/client";
import { formatUsd, n } from "../lib/format";
import { Badge, Notice } from "./ui";

type Opinion = "sell_review" | "trim_review" | "check_financials" | "pending" | "none";

export interface SellReview {
  status: "ok";
  ticker: string;
  opinion: Opinion;
  label: string;
  headline: string;
  // stage and handled are missing when the profit rate is unknown.
  checks: { profit: { state: "hit" | "clear" | "unknown"; stage?: number; handled?: number } };
  reasons: string[];
  clear: string[];
  situation: string[];
  changes_if: string[];
  unchecked: string[];
  left_out: string[];
  close: string | null;
  dates: { close: string | null; weight_price: string | null; annual_end: string | null };
  warnings: string[];
}

/** Chat result of review_sell. The sentences come from the backend; nothing here goes to Gemini. */
export interface SellReviewToolResult {
  tool: string;
  kind: "sell_review";
  data:
    | { status: "demo" | "no_balance" | "not_held"; ticker: string }
    | { status: "all"; ticker: ""; items: { ticker: string; opinion: Opinion; label: string; hits: string[]; unchecked: string[] }[] }
    | SellReview;
}

const TONE = { sell_review: "bad", trim_review: "warn", check_financials: "warn", pending: "neutral", none: "neutral" } as const;
const analysis = <a href="#/analysis">종목 분석 화면</a>;
const disclaimer = "내가 정한 기준에 따른 결과이며 수익을 보장하지 않습니다. 결정은 직접 하세요. 이 내용은 Gemini로 보내지 않습니다.";

function Lines({ title, items }: { title: string; items: ReactNode[] }) {
  if (items.length === 0) return null;
  return (
    <>
      <div className="small"><strong>{title}</strong></div>
      <ul className="review-lines">{items.map((item, i) => <li key={i}>{item}</li>)}</ul>
    </>
  );
}

export function SellReviewCard({ data, onAsk }: { data: SellReviewToolResult["data"]; onAsk: (text: string) => void }) {
  switch (data.status) {
    case "demo":
      return <p>데모 모드에서는 종목 분석을 쓸 수 없습니다.</p>;
    case "no_balance":
      return <p>저장된 보유 종목이 없습니다. <a href="#/balance">잔고 입력하기</a></p>;
    case "not_held":
      return <p>{data.ticker}: 보유하지 않은 종목이라 매도 검토 대상이 아닙니다. 자료는 {analysis}에서 볼 수 있습니다.</p>;
    case "all":
      return (
        <div className="result-card">
          <strong>보유 종목 매도 검토</strong>
          <table className="table compact">
            <thead><tr><th>종목</th><th>의견</th><th>걸린 기준</th><th>확인 못 함</th></tr></thead>
            <tbody>
              {data.items.map((item) => (
                <tr key={item.ticker}>
                  <td><button className="chip" onClick={() => onAsk(`${item.ticker} 팔아야 할까?`)}>{item.ticker}</button></td>
                  <td><Badge tone={TONE[item.opinion]}>{item.label}</Badge></td>
                  <td className="small">{item.hits.join(", ") || "—"}</td>
                  <td className="small muted">{item.unchecked.join(", ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="muted small">종목을 누르면 자세한 이유를 봅니다. 무엇을 먼저 팔지 추천하는 순위가 아닙니다. {disclaimer}</div>
        </div>
      );
    case "ok":
      return <Review initial={data} />;
  }
}

function Review({ initial }: { initial: SellReview }) {
  const [data, setData] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const { state, stage = 0, handled = 0 } = data.checks.profit;

  const change = async (request: Promise<{ review: SellReview }>) => {
    setBusy(true);
    setError(undefined);
    try {
      setData((await request).review);
    } catch (e) {
      setError((e as ApiFailure).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="result-card">
      <strong>{data.ticker} 매도 검토</strong> <Badge tone={TONE[data.opinion]}>{data.label}</Badge>
      <p><strong>{data.headline}</strong></p>
      <Lines title="이유" items={data.reasons} />
      <Lines title="확인하지 못한 기준" items={data.unchecked} />
      <Lines title="걸리지 않은 기준" items={data.clear} />
      <Lines title="내 상황" items={data.situation} />
      <Lines title="의견이 바뀌는 조건" items={data.changes_if} />
      {data.warnings.map((w) => <Notice key={w} tone="info">{w}</Notice>)}
      {state === "hit" && (
        <div className="review-mark">
          <button className="btn btn-small" disabled={busy} onClick={() => void change(api.markStep(data.ticker, stage))}>+{stage * 50}% 단계 처리함</button>
          <span className="muted small">팔았거나 팔지 않기로 정했을 때 누르세요. 팔았다면 잔고를 먼저 고친 뒤 누르세요.</span>
        </div>
      )}
      {handled > 0 && (
        <div className="review-mark">
          <button className="btn btn-small" disabled={busy} onClick={() => void change(api.unmarkStep(data.ticker, handled))}>+{handled * 50}% 단계 처리 취소</button>
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="muted small">반영하지 않은 것: {data.left_out.join(", ")}</div>
      <div className="muted small">
        종가 {data.close ? `${formatUsd(n(data.close))} (${data.dates.close})` : "없음"} · 비중 계산 가격 {data.dates.weight_price ?? "없음"} · 재무 {data.dates.annual_end ? `${data.dates.annual_end} 결산` : "없음"}
      </div>
      <div className="muted small">{disclaimer} 일봉과 재무는 {analysis}에서 받을 수 있습니다.</div>
    </div>
  );
}
