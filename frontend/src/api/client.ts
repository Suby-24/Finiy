import type { SellReview } from "../components/SellReviewCard";
import type {
  CombinedReport,
  DailyReport,
  FinancialReport,
  ChartPeriod,
  ChartResponse,
  SignalResponse,
  ChatResponse,
  ChatStatus,
  ImportPreview,
  Job,
  Dec,
  Limits,
  RebalancePlan,
  RecommendedLimit,
  LogEntry,
  NewsResponse,
  PriceQuote,
  PriceRow,
  Report,
  Status,
  StockPrice,
  StoredBalance,
} from "./types";

/** Error body from the backend: {"error": {code, message, issues?}}. */
export class ApiFailure extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public issues: { row: number | null; field: string | null; message: string }[] = [],
  ) {
    super(message);
  }
}

async function request<T>(method: "GET" | "POST" | "DELETE", path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiFailure(0, "network", "백엔드에 연결할 수 없습니다. scripts/dev.sh로 실행했는지 확인하세요.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = data?.error;
    throw new ApiFailure(response.status, error?.code ?? "http_error", error?.message ?? `HTTP ${response.status}`, error?.issues ?? []);
  }
  return data as T;
}

export const api = {
  markStep: (ticker: string, stage: number) => request<{ review: SellReview }>("POST", "/api/profit-marks", { ticker, stage, confirm: true }),
  unmarkStep: (ticker: string, stage: number) =>
    request<{ review: SellReview }>("DELETE", `/api/profit-marks/${encodeURIComponent(ticker)}/${stage}`, { confirm: true }),
  combined: (ticker: string) => request<CombinedReport>("GET", "/api/financials/" + encodeURIComponent(ticker) + "/combined"),
  financials: (ticker:string) => request<FinancialReport|null>("GET","/api/financials/"+encodeURIComponent(ticker)),
  refreshFinancials:(ticker:string)=>request<{job:Job}>("POST","/api/financials/refresh",{ticker}),
  status: () => request<Status>("GET", "/api/status"),
  balance: () => request<{ balance: StoredBalance | null }>("GET", "/api/balance"),
  previewCsv: (csv_text: string, cash: string, balance_date: string) =>
    request<{ preview: ImportPreview; preview_id: string | null }>("POST", "/api/balance/preview/csv", { csv_text, cash, balance_date }),
  previewManual: (cash: string, balance_date: string, holdings: { ticker: string; quantity: string; average_cost: string }[]) =>
    request<{ preview: ImportPreview; preview_id: string | null }>("POST", "/api/balance/preview/manual", { cash, balance_date, holdings }),
  commitBalance: (preview_id: string) =>
    request<{ balance: StoredBalance }>("POST", "/api/balance/commit", { preview_id, confirm: true }),
  report: () => request<{ report: Report; limits: Limits }>("GET", "/api/report"),
  limits: () => request<{ limits: Limits }>("GET", "/api/limits"),
  previewLimits: (default_pct: string | null, per_ticker: Record<string, string>) =>
    request<{ preview_id: string | null; limits: Limits; changes: { scope: string; old: string | null; new: string | null }[] }>(
      "POST",
      "/api/limits/preview",
      { default_pct, per_ticker },
    ),
  commitLimits: (preview_id: string) => request<{ limits: Limits }>("POST", "/api/limits/commit", { preview_id, confirm: true }),
  recommendedLimits: () => request<{ recommended: RecommendedLimit[] }>("GET", "/api/limits/recommended"),
  rebalance: () => request<{ plan: RebalancePlan; missing_prices: string[] }>("GET", "/api/rebalance"),
  targets: () => request<{ targets: Record<string, Dec> }>("GET", "/api/targets"),
  previewTargets: (per_ticker: Record<string, string>) =>
    request<{ preview_id: string | null; targets: Record<string, Dec>; changes: { scope: string; old: string | null; new: string | null }[] }>(
      "POST",
      "/api/targets/preview",
      { per_ticker },
    ),
  commitTargets: (preview_id: string) => request<{ targets: Record<string, Dec> }>("POST", "/api/targets/commit", { preview_id, confirm: true }),
  prices: () => request<{ prices: PriceRow[] }>("GET", "/api/prices"),
  manualPrice: (ticker: string, price: string, price_date: string) =>
    request<{ quote: PriceQuote }>("POST", "/api/prices/manual", { ticker, price, price_date }),
  news: (days: number) => request<NewsResponse>("GET", `/api/news?days=${days}`),
  refreshLog: () => request<{ entries: LogEntry[] }>("GET", "/api/refresh-log?limit=10"),
  refreshPrices: (tickers?: string[]) => request<{ job: Job }>("POST", "/api/prices/refresh", tickers ? { tickers } : {}),
  stockPrice: (ticker: string) => request<{ price: StockPrice }>("GET", `/api/prices/${encodeURIComponent(ticker)}`),
  refreshNews: (days: number, force: boolean) => request<{ job: Job }>("POST", "/api/news/refresh", { days, force }),
  chatStatus: () => request<ChatStatus>("GET", "/api/chat/status"),
  chat: (message: string) => request<ChatResponse>("POST", "/api/chat", { message }),
  confirmChat: (action_id: string) => request<{ job: Job }>("POST", "/api/chat/confirm", { action_id, confirm: true }),
  chart: (ticker: string, period: ChartPeriod) =>
    request<ChartResponse>("GET", `/api/chart/${encodeURIComponent(ticker)}?period=${period}`),
  refreshChart: (ticker: string) => request<{ job: Job }>("POST", `/api/chart/${encodeURIComponent(ticker)}/refresh`, {}),
  signal: (ticker: string) => request<SignalResponse>("GET", `/api/signal/${encodeURIComponent(ticker)}`),
  refreshManyBars: (tickers: string[]) => request<{ job: Job }>("POST", "/api/signal/bars/refresh", { tickers }),
  dailyReports: () => request<{ reports: { report_date: string; status: DailyReport["status"]; updated_at: string }[] }>("GET", "/api/reports/daily"),
  dailyReport: (day: string) => request<{ report: DailyReport }>("GET", `/api/reports/daily/${encodeURIComponent(day)}`),
  publishDailyReport: () => request<{ job: Job }>("POST", "/api/reports/daily", {}),
  job: (id: string) => request<{ job: Job }>("GET", `/api/jobs/${encodeURIComponent(id)}`),
};
