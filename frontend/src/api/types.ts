// Shapes returned by the local FastAPI. Money, quantities and percentages are decimal strings.
export type Dec = string;

export interface Status {
  version: string;
  demo: boolean;
  balance_db_exists: boolean;
  market_db_exists: boolean;
  massive_key_configured: boolean;
}

export interface Holding {
  ticker: string;
  quantity: Dec;
  average_cost: Dec;
}

export interface StoredBalance {
  currency: "USD";
  balance_date: string;
  cash: Dec;
  holdings: Holding[];
  updated_at: string;
}

export interface Issue {
  row: number | null;
  field: string | null;
  message: string;
}

export interface HoldingChange {
  ticker: string;
  change: "added" | "removed" | "changed" | "unchanged";
  old_quantity: Dec | null;
  new_quantity: Dec | null;
  old_average_cost: Dec | null;
  new_average_cost: Dec | null;
}

export interface ImportPreview {
  balance: Omit<StoredBalance, "updated_at"> | null;
  errors: Issue[];
  warnings: Issue[];
  base_updated_at: string | null;
  had_existing_balance: boolean;
  old_cash: Dec | null;
  changes: HoldingChange[];
}

export type PriceSource = "massive" | "manual" | "demo";

export interface PriceQuote {
  ticker: string;
  price: Dec;
  currency: "USD";
  price_date: string;
  source: PriceSource;
  fetched_at: string;
}

export interface Position {
  ticker: string;
  quantity: Dec;
  average_cost: Dec;
  price: Dec;
  cost_basis: Dec;
  market_value: Dec;
  unrealized_pnl: Dec;
  weight_pct: Dec;
}

export interface Valuation {
  as_of: string;
  securities_value: Dec;
  cash: Dec;
  total_value: Dec;
  total_cost_basis: Dec;
  unrealized_pnl: Dec;
  cash_weight_pct: Dec;
  positions: Position[];
}

export interface LimitCheck {
  ticker: string;
  weight_pct: Dec;
  limit_pct: Dec | null;
  status: "exceeded" | "within" | "not_set";
}

export interface Report {
  status: "complete" | "incomplete" | "no_balance";
  balance_date: string | null;
  balance_updated_at: string | null;
  prices: PriceQuote[];
  missing_prices: string[];
  price_dates: string[];
  mixed_price_dates: boolean;
  valuation: Valuation | null;
  pnl_rate_pct: Dec | null;
  position_pnl_rates: Record<string, Dec | null>;
  concentration: {
    top_holdings: { ticker: string; weight_pct: Dec }[];
    largest_weight_pct: Dec;
    top3_weight_pct: Dec;
    securities_hhi: Dec | null;
    effective_holdings: Dec | null;
  } | null;
  weight_limits: {
    status: "not_set" | "all_within" | "exceeded";
    checks: LimitCheck[];
    unused_limits: string[];
  } | null;
  notes: string[];
}

export interface Limits {
  default_pct: Dec | null;
  per_ticker: Record<string, Dec>;
}

export interface PriceRow {
  ticker: string;
  latest: PriceQuote | null;
  previous: PriceQuote | null;
  change: Dec | null;
  change_pct: Dec | null;
}

export interface NewsItem {
  provider_id: string;
  tickers: string[];
  title: string;
  description: string | null;
  content_scope: "title_only" | "title_and_description";
  publisher: string | null;
  url: string;
  published_at: string;
  source: "massive" | "demo";
}

export interface NewsResponse {
  days: number;
  window_start: string | null;
  window_end: string | null;
  items: NewsItem[];
  tickers: { ticker: string; count: number; fetched_at: string | null; never_fetched: boolean }[];
}

export interface LogEntry {
  at: string;
  kind: "price" | "news" | "manual" | "demo";
  requested: string[];
  succeeded: string[];
  failed: string[];
  note: string | null;
}

export interface Job {
  id: string;
  kind: "price" | "news";
  status: "running" | "succeeded" | "failed";
  done: number;
  total: number;
  error: string | null;
}

export interface ChatStatus {
  configured: boolean;
  model: string;
  daily_limit: number;
  used_today: number;
  max_chars: number;
}

export interface ChatStep {
  label: string;
  status: "done" | "failed" | "rejected" | "skipped" | "pending";
  detail?: string;
}

export type ChatResult =
  | { tool: string; kind: "report"; data: { report: Report; limits: Limits } }
  | { tool: string; kind: "balance"; data: { balance: StoredBalance | null } }
  | { tool: string; kind: "prices"; data: { prices: PriceRow[]; not_held: string[] } }
  | { tool: string; kind: "news"; data: NewsResponse }
  | { tool: string; kind: "explain"; data: { metric: string; title: string; text: string } }
  | { tool: string; kind: "screen"; data: { screen: "dashboard" | "balance" | "market"; reason: string } };

export interface ChatResponse {
  run_id: string;
  sent_text: string;
  masked_count: number;
  model: string;
  steps: ChatStep[];
  results: ChatResult[];
  pending: { action_id: string; tool: string; args: Record<string, unknown>; label: string }[];
  text: string | null;
  error: string | null;
}
