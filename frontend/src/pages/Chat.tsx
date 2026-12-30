import { BuyScoreResultCard, type BuyScoreToolResult } from "../components/BuyScoreResultCard";
import { ChartResultCard, type ChartToolResult } from "../components/ChartResultCard";
import { CombinedResultCard, type CombinedToolResult } from "../components/CombinedResultCard";
import { RebalanceResultCard, type RebalanceToolResult } from "../components/RebalanceResultCard";
import { StockPriceCard } from "../components/StockPriceCard";
import { SellReviewCard, type SellReviewToolResult } from "../components/SellReviewCard";
import { FinancialView } from "../components/FinancialAnalysis";
import { type ReactNode, useState } from "react";
import { ApiFailure, api } from "../api/client";
import type { ChatAnswer, ChatResponse, ChatResult, ChatStep, ChatStopReason, Job } from "../api/types";
import { runJob, useApi } from "../api/useApi";
import { Badge, Card, Notice, PageHeader } from "../components/ui";
import { formatDateTime, formatPct, formatSignedPct, formatSignedUsd, formatUsd, n, pnlTone } from "../lib/format";

type Message =
  | { role: "user"; text: string }
  | { role: "assistant"; response: ChatResponse }
  | { role: "error"; text: string };

const SCREEN_LABEL = { dashboard: "자산 대시보드", balance: "잔고 · CSV 가져오기", market: "가격 · 뉴스", analysis: "종목 분석" } as const;
const REASON_LABEL: Record<string, string> = {
  edit_balance: "잔고 변경은 채팅에서 하지 않습니다. 잔고 화면에서 미리보기 후 저장하세요.",
  edit_limits: "비중 상한 변경은 대시보드 아래 '비중 상한 설정'에서 확인 후 저장하세요.",
  manual_price: "가격 직접 입력은 가격 화면에서 할 수 있습니다.",
  view: "",
};
// Why there are cards but no AI answer. Other reasons need no explanation.
const NO_ANSWER: Partial<Record<ChatStopReason, string>> = {
  no_answer: "AI가 답변을 쓰지 않았습니다.",
  call_limit: "이번 요청의 AI 호출 한도에 도달해 답변을 받지 못했습니다.",
  daily_limit: "오늘의 AI 호출 한도에 도달해 답변을 받지 못했습니다.",
  time_limit: "시간이 오래 걸려 답변을 받기 전에 멈췄습니다.",
};

export default function Chat() {
  const status = useApi(api.chatStatus);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const s = status.data;
  const quick = s?.quick_requests ?? [];
  // Without Gemini the fixed requests still work, so the input stays open.
  const aiOff = !s
    ? null
    : !s.configured
      ? "GEMINI_API_KEY가 설정되지 않았습니다. 무료 키를 발급해 환경변수로 지정한 뒤 다시 실행하세요."
      : s.used_today >= s.daily_limit
        ? `오늘의 AI 호출 한도(${s.daily_limit}회)에 도달했습니다.`
        : null;

  const send = async (text: string) => {
    const message = text.trim();
    if (!message || busy) return;
    setMessages((m) => [...m, { role: "user", text: message }]);
    setInput("");
    setBusy(true);
    try {
      const response = await api.chat(message);
      setMessages((m) => [...m, { role: "assistant", response }]);
      if (response.error) setInput(message); // ready to send again
    } catch (e) {
      setInput(message);
      setMessages((m) => [...m, { role: "error", text: (e as ApiFailure).message }]);
    } finally {
      setBusy(false);
      void status.reload();
    }
  };

  const chips = (items: string[]) => (
    <div className="chips">
      {items.map((e) => (
        <button key={e} className="chip" disabled={busy} onClick={() => void send(e)}>{e}</button>
      ))}
    </div>
  );
  const withoutAi = quick.length > 0 && <><p className="muted small">아래 요청은 AI 없이 바로 됩니다.</p>{chips(quick)}</>;

  return (
    <>
      <PageHeader
        title="채팅"
        subtitle="정해진 요청은 AI 없이 바로 처리하고, 나머지는 Gemini(무료)가 기능을 고릅니다. 회사 재무 질문에는 공개된 SEC 연간 재무를 Gemini에 보내 답을 받습니다. 저장된 자산, 뉴스, 주가, 차트는 보내지 않습니다."
        actions={s && <Badge tone="info">{s.model} · 오늘 {s.used_today}/{s.daily_limit}</Badge>}
      />
      {aiOff && <Notice tone="warn">{aiOff} 정해진 요청은 계속 쓸 수 있습니다.</Notice>}
      <Card className="chat-card">
        <div className="messages">
          {messages.length === 0 && (
            <div className="muted">
              <p>예시 요청</p>
              {chips(aiOff ? quick : [...quick, "HHI가 뭐야?"])}
              <p className="small">문장 속 금액·수량 숫자는 자동으로 [금액]·[수량]으로 가려서 보냅니다. 보낸 내용은 답변 아래 ‘실행 과정’에서 볼 수 있습니다. Gemini 무료 등급의 입력은 Google이 서비스 개선에 쓰고 사람이 검토할 수 있습니다.</p>
            </div>
          )}
          {messages.map((m, i) =>
            m.role === "user" ? (
              <div key={i} className="msg msg-user">{m.text}</div>
            ) : m.role === "error" ? (
              <div key={i} className="msg msg-confirm">{m.text}{i === messages.length - 1 && withoutAi}</div>
            ) : (
              <Answer key={i} response={m.response} retry={i === messages.length - 1 && withoutAi} onAsk={(text) => void send(text)} />
            ),
          )}
          {busy && <div className="msg msg-bot muted">요청을 처리하는 중…</div>}
        </div>
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            void send(input);
          }}
        >
          <input
            type="text"
            value={input}
            maxLength={s?.max_chars ?? 500}
            placeholder={s ? "예: 내 포트폴리오 평가해줘" : "연결 확인 중"}
            disabled={!s || busy}
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="btn btn-primary" disabled={!s || busy || !input.trim()}>보내기</button>
        </form>
      </Card>
    </>
  );
}

function AiAnswer({ answer, hasCards }: { answer: ChatAnswer; hasCards: boolean }) {
  if (answer.status === "hidden") {
    return (
      <Notice tone="warn">
        자료에서 확인되지 않은 숫자나 단위가 있어 AI 답변을 숨겼습니다.{hasCards && " 아래 카드에서 직접 확인하세요."}
      </Notice>
    );
  }
  const based = answer.sources.length > 0;
  return (
    <div>
      <Badge tone="info">{based ? "AI가 SEC 연간 재무로 쓴 설명 · 투자 권고 아님" : "AI 답변 · 사용한 재무 자료 없음"}</Badge>
      <p className="ai-answer">{answer.text}</p>
      {based && (
        <div className="msg-sources">
          최근 결산일: {answer.sources.map((s) => `${s.ticker} ${s.period_end}`).join(", ")} · 숫자와 단위는 자료와 대조했지만 해석은 틀릴 수 있습니다.
        </div>
      )}
    </div>
  );
}

function Answer({ response, retry, onAsk }: { response: ChatResponse; retry: ReactNode; onAsk: (text: string) => void }) {
  return (
    <div className="msg msg-bot">
      {response.masked_count > 0 && (
        <div className="muted small">Gemini로 보낸 문장: “{response.sent_text}”</div>
      )}
      {response.error && <><Notice tone="bad">{response.error}</Notice>{retry}</>}
      {/* A backend started before this field was added does not send it. */}
      {response.prices?.map((p) => <StockPriceCard key={p.ticker} initial={p} />)}
      {response.answer && <AiAnswer answer={response.answer} hasCards={response.results.length > 0} />}
      {!response.answer && NO_ANSWER[response.stop_reason] && (
        <p className="muted">{NO_ANSWER[response.stop_reason]}{response.results.length > 0 && " 조회한 자료만 표시합니다."}</p>
      )}
      {response.text && (
        <div>
          <Badge tone="neutral">자산 데이터 미포함 · 일반 답변</Badge>
          <p style={{ margin: "6px 0 0" }}>{response.text}</p>
        </div>
      )}
      {response.results.map((r, i) => <ResultCard key={i} result={r} onAsk={onAsk} />)}
      {response.pending.map((p) => <PendingAction key={p.action_id} action={p} />)}
      {!response.error && !response.text && !response.answer && !NO_ANSWER[response.stop_reason] && response.results.length === 0 && response.pending.length === 0 && (
        <p className="muted">맞는 기능을 찾지 못했습니다. 예: “내 포트폴리오 평가해줘”, “최근 뉴스 보여줘”</p>
      )}
      <RunDetails steps={response.steps} />
    </div>
  );
}

/** Tool results are sent as JSON: indent them, and leave plain text as it is. */
function readable(sent: string) {
  try {
    return JSON.stringify(JSON.parse(sent), null, 2);
  } catch {
    return sent;
  }
}

function RunDetails({ steps }: { steps: ChatStep[] }) {
  const sent = steps.filter((s) => s.sent).length;
  const tone = { done: "step-done", pending: "step-running", failed: "step-failed", rejected: "step-failed", skipped: "" } as const;
  return (
    <details className="run-details">
      <summary>실행 과정 {steps.length}단계 · {sent ? `Gemini로 보낸 내용 ${sent}건` : "Gemini로 보낸 내용 없음"}</summary>
      <ol className="steps">
        {steps.map((s, i) => (
          <li key={i} className={`step ${tone[s.status]}`}>
            <span className="step-dot" />
            {s.label}
            {s.detail && <span className="step-meta">{s.detail}</span>}
            {s.sent && (
              <details className="step-sent">
                <summary>보낸 내용 보기</summary>
                <pre>{readable(s.sent)}</pre>
              </details>
            )}
          </li>
        ))}
      </ol>
      {sent > 0 && (
        <p className="muted small">AI를 다시 부를 때는 앞에서 보낸 내용과 AI의 응답도 함께 보냅니다. 고정된 지시문과 기능 목록은 매번 같아서 여기에 표시하지 않습니다.</p>
      )}
    </details>
  );
}

function ResultCard({ result, onAsk }: { result: ChatResult | BuyScoreToolResult | ChartToolResult | CombinedToolResult | RebalanceToolResult | SellReviewToolResult; onAsk: (text: string) => void }) {
  switch (result.kind) {
    case "buy_score":
      return <BuyScoreResultCard data={result.data} />;
    case "chart":
      return <ChartResultCard data={result.data} />;
    case "combined":
      return <CombinedResultCard data={result.data} />;
    case "rebalance":
      return <RebalanceResultCard data={result.data} />;
    case "sell_review":
      return <SellReviewCard data={result.data} onAsk={onAsk} />;
    case "financials":
    case "financial_report":
      return result.data ? <FinancialView data={result.data} raw={result.kind==="financials"} compact/> : <p>저장된 재무 자료가 없습니다. 종목을 지정해 재무 갱신을 요청하세요.</p>;
    case "report": {
      const r = result.data.report;
      if (r.status === "no_balance") return <p>저장된 잔고가 없습니다. <a href="#/balance">잔고 입력하기</a></p>;
      if (!r.valuation) return <p>가격이 없는 종목이 있어 평가를 완료하지 않았습니다: {r.missing_prices.join(", ")} <a href="#/market">가격 화면</a></p>;
      const v = r.valuation;
      const exceeded = (r.weight_limits?.checks ?? []).filter((c) => c.status === "exceeded");
      const top = r.concentration?.top_holdings[0];
      return (
        <div className="result-card">
          <strong>포트폴리오 평가</strong>
          <dl className="kv">
            <dt>총자산</dt><dd>{formatUsd(n(v.total_value))}</dd>
            <dt>평가손익</dt>
            <dd className={`tone-${pnlTone(n(v.unrealized_pnl)) ?? "neutral"}`}>
              {formatSignedUsd(n(v.unrealized_pnl))} ({formatSignedPct(r.pnl_rate_pct === null ? null : n(r.pnl_rate_pct))})
            </dd>
            <dt>현금 비중</dt><dd>{formatPct(n(v.cash_weight_pct))}</dd>
            <dt>최대 종목</dt><dd>{top ? `${top.ticker} ${formatPct(n(top.weight_pct))}` : "—"}</dd>
            <dt>상한 초과</dt>
            <dd>{r.weight_limits?.status === "not_set" ? "상한 미설정" : exceeded.length ? exceeded.map((c) => `${c.ticker}(${formatPct(n(c.weight_pct))} > ${c.limit_pct}%)`).join(", ") : "없음"}</dd>
          </dl>
          <div className="muted small">
            가격 기준일 {r.price_dates.join(" ~ ")}{r.mixed_price_dates && " (종목마다 다름)"} · <a href="#/dashboard">대시보드에서 자세히</a>
          </div>
        </div>
      );
    }
    case "balance": {
      const b = result.data.balance;
      if (!b) return <p>저장된 잔고가 없습니다.</p>;
      return (
        <div className="result-card">
          <strong>저장된 잔고</strong> <span className="muted small">기준일 {b.balance_date}</span>
          <table className="table compact">
            <tbody>
              {b.holdings.map((h) => (
                <tr key={h.ticker}><td className="ticker">{h.ticker}</td><td className="num">{h.quantity}주</td><td className="num">{formatUsd(n(h.average_cost))}</td></tr>
              ))}
              <tr className="row-muted"><td>현금</td><td /><td className="num">{formatUsd(n(b.cash))}</td></tr>
            </tbody>
          </table>
        </div>
      );
    }
    case "prices":
      return (
        <div className="result-card">
          <strong>캐시된 가격</strong>
          <table className="table compact">
            <tbody>
              {result.data.prices.map((p) => (
                <tr key={p.ticker}>
                  <td className="ticker">{p.ticker}</td>
                  <td className="num">{p.latest ? formatUsd(n(p.latest.price)) : "가격 없음"}</td>
                  <td>{p.latest?.price_date ?? ""}</td>
                  <td className={`num tone-${pnlTone(n(p.change)) ?? "neutral"}`}>{p.change_pct !== null ? formatSignedPct(n(p.change_pct)) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.data.not_held.length > 0 && <div className="muted small">보유하지 않은 종목: {result.data.not_held.join(", ")}</div>}
        </div>
      );
    case "news":
      return (
        <div className="result-card">
          <strong>최근 {result.data.days}일 뉴스 (캐시)</strong>
          {result.data.items.length === 0 ? (
            <p className="muted">표시할 기사가 없습니다. 가격·뉴스 화면에서 갱신할 수 있습니다.</p>
          ) : (
            <ul className="news-list">
              {result.data.items.slice(0, 5).map((item) => (
                <li key={item.provider_id} className="news-item">
                  <span className="muted small">{item.tickers.join(" · ")} · {formatDateTime(item.published_at)} · {item.content_scope === "title_only" ? "제목만" : "제목 + 제공 요약"}</span>
                  <a className="news-title" href={item.url} target="_blank" rel="noopener noreferrer">{item.title}</a>
                </li>
              ))}
            </ul>
          )}
        </div>
      );
    case "explain":
      return (
        <div className="result-card">
          <strong>{result.data.title}</strong>
          <p style={{ margin: "4px 0 0" }}>{result.data.text}</p>
        </div>
      );
    case "screen":
      return (
        <div className="result-card">
          {REASON_LABEL[result.data.reason] && <p style={{ margin: "0 0 6px" }}>{REASON_LABEL[result.data.reason]}</p>}
          <a className="btn btn-small" href={`#/${result.data.screen}`}>{SCREEN_LABEL[result.data.screen]} 화면으로 이동</a>
        </div>
      );
  }
}

function PendingAction({ action }: { action: ChatResponse["pending"][number] }) {
  const [state, setState] = useState<"waiting" | "cancelled" | "running" | "done" | "failed">("waiting");
  const [job, setJob] = useState<Job>();
  const [error, setError] = useState<string>();

  const approve = async () => {
    setState("running");
    try {
      const finished = await runJob(() => api.confirmChat(action.action_id), api.job, setJob);
      setState(finished.status === "succeeded" ? "done" : "failed");
      if (finished.error) setError(finished.error);
    } catch (e) {
      setState("failed");
      setError((e as ApiFailure).message);
    }
  };

  return (
    <div className="msg-confirm result-card">
      <strong>확인 필요</strong>
      <p>{action.label}</p>
      {state === "waiting" && (
        <div className="confirm-row">
          <button className="btn" onClick={() => setState("cancelled")}>취소</button>
          <button className="btn btn-primary" onClick={approve}>승인</button>
        </div>
      )}
      {state === "cancelled" && <p className="muted">취소했습니다. 외부로 아무것도 보내지 않았습니다.</p>}
      {(state === "running" || state === "done") && job && (
        <>
          <div className="small">{state === "done" ? "완료" : "진행 중"} · {job.done}/{job.total}</div>
          <div className="progress"><span style={{ width: `${job.total ? (job.done / job.total) * 100 : 0}%` }} /></div>
        </>
      )}
      {state === "failed" && <Notice tone="bad">{error ?? "실행 실패"}</Notice>}
    </div>
  );
}
