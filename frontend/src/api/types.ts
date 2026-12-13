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
  kind: "price" | "news" | "manual" | "demo" | "bars";
  requested: string[];
  succeeded: string[];
  failed: string[];
  note: string | null;
}

export interface Job {
  id: string;
  kind: "price" | "news" | "bars";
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

// Stock chart analysis (6b). Decimal values arrive as strings; past statistics only.
export type ChartPeriod = "3m" | "6m" | "1y" | "2y";

export interface PeriodReturn {
  target_date: string;
  base_date: string;
  base_close: string;
  pct: string;
}

export interface SwingLevel {
  price: string;
  low: string;
  high: string;
  touches: number;
  last_date: string;
  distance_pct: string;
}

export interface VolumeBucket {
  index: number;
  low: string;
  high: string;
  mid: string;
  volume: string;
  share: string;
}

export interface VolumeLevel extends VolumeBucket {
  distance_pct: string;
}

export interface ChartAnalysis {
  ticker: string;
  period: ChartPeriod;
  as_of: string;
  bars_used: number;
  bars_stored: number;
  close: string;
  returns: Record<"1w" | "1m" | "3m" | "6m" | "1y", PeriodReturn | null>;
  sma: Record<"50" | "200", string | null>;
  sma_deviation_pct: Record<"50" | "200", string | null>;
  swing: { supports: SwingLevel[]; resistances: SwingLevel[] };
  volume_profile: {
    buckets: VolumeBucket[];
    current_bucket: number | null;
    threshold_volume: string;
    supports: VolumeLevel[];
    resistances: VolumeLevel[];
  };
  series: { date: string; close: string }[];
  warnings: string[];
}

export interface ChartResponse {
  analysis: ChartAnalysis;
  held: boolean;
  fetch: { from_date: string; to_date: string; fetched_at: string } | null;
}

export type SignalVariable = "A1" | "A3" | "B1" | "B2" | "C1";

export interface VariableScore {
  key: SignalVariable;
  raw: string | null;
  score: string | null;
  weight: number;
  reason: string | null;
}

export interface SignalScore {
  ticker: string;
  as_of: string;
  close: string;
  variables: VariableScore[];
  buy_score: string | null;
  buy_verdict: "buy_candidate" | "watch" | "none" | null;
  new_low: boolean | null;
  sell_score: string | null;
  sell_verdict: "sell_review" | "none" | null;
  support_price: string | null;
  benchmark_as_of: string | null;
  warnings: string[];
}

export type SellPriceKey = "review" | "resistance" | "year_high" | "support";

export interface SellPriceLevel {
  key: SellPriceKey;
  price: string | null;
  distance_pct: string | null;
  vs_cost_pct: string | null;
  reached: boolean | null;
  basis: string | null;
}

export interface SellPrices {
  ticker: string;
  as_of: string;
  close: string;
  average_cost: string | null;
  levels: SellPriceLevel[];
  primary: SellPriceKey | null;
  reason: string | null;
}

export interface SupportBreak {
  break_date: string;
  support: string;
  close: string;
  below_pct: string;
}

export interface SignalResponse {
  signal: SignalScore;
  held: boolean;
  sell_prices: SellPrices | null;
  support_break: SupportBreak | null;
  weight_limit: { status: "exceeded" | "within" | "not_set" | "unknown"; weight_pct: string | null; limit_pct: string | null } | null;
  benchmark: { ticker: string; fetch: { from_date: string; to_date: string; fetched_at: string } | null };
}

export type Weights = Record<SignalVariable, number>;
export type Horizon = "4w" | "13w";
export type Bucket = "high" | "mid" | "low";

export interface BucketStats {
  samples: number;
  tickers: number;
  mean: string | null;
  median: string | null;
  positive_pct: string | null;
  few_samples: boolean;
}

export type IntervalVerdict = "positive" | "negative" | "unclear" | "few_samples" | "not_computable";
export type SplitMethod = "tickers" | "time";

// ticker: saved before 2026-12-13 (ticker bootstrap only); missing in older saved runs.
export type IntervalMethod = "ticker" | "ticker_only" | "ticker_and_time";

export interface SpreadInterval {
  spread: string | null;
  low: string | null;
  high: string | null;
  verdict: IntervalVerdict;
  method?: IntervalMethod;
}

export interface WeightSetResult {
  weights: Weights;
  stats: Record<Horizon, Record<Bucket, BucketStats>>;
  spread?: Record<Horizon, SpreadInterval> | null; // runs saved before 2026-12-07 have none
}

export interface SplitSide {
  stats: Record<Horizon, Record<Bucket, BucketStats>>;
  spread: Record<Horizon, SpreadInterval>;
}

export interface SplitInfo {
  method: SplitMethod;
  available: boolean;
  reason: string | null;
  choose_tickers: string[];
  confirm_tickers: string[];
  boundary: string | null;
}

export interface ValidationSetResult {
  weights: Weights;
  choose: Record<SplitMethod, SplitSide | null>;
  confirm: Record<SplitMethod, SplitSide | null> | null; // only for the confirmed set
}

export interface ValidationRun {
  id: number;
  run_at: string;
  confirmed_index: number | null;
  confirmed_at: string | null;
  tickers: string[];
  missing: string[];
  scored_samples: number;
  skipped_samples: number;
  sample_from: string | null;
  sample_to: string | null;
  splits: Record<SplitMethod, SplitInfo>;
  results: ValidationSetResult[];
}

export interface ForwardHorizon {
  evaluated: number;
  pending: number;
  stats: Record<Bucket, BucketStats>;
  spread: SpreadInterval;
}

export interface ForwardSummary {
  records: number;
  scored: number;
  first_as_of: string | null;
  last_as_of: string | null;
  weights_used: Weights[];
  horizons: Record<Horizon, ForwardHorizon>;
}

export interface BacktestResult {
  tickers: string[];
  missing: string[];
  scored_samples: number;
  skipped_samples: number;
  sample_from: string | null;
  sample_to: string | null;
  results: WeightSetResult[];
}

export interface BacktestRun extends BacktestResult {
  id: number;
  run_at: string;
}

export interface RebalanceAction {
  ticker: string;
  action: "sell" | "buy" | "none";
  quantity: number;
  price: Dec;
  amount: Dec;
  weight_before: Dec;
  weight_after: Dec;
  target_pct: Dec | null;
  limit_pct: Dec | null;
  reason: "limit" | "target" | "within_band" | "no_target" | "cash_short" | "under_one_share";
}

export interface RebalancePlan {
  status: "ok" | "incomplete" | "no_balance";
  as_of: string | null;
  total_value: Dec | null;
  cash_before: Dec | null;
  cash_after: Dec | null;
  target_cash: Dec | null;
  sell_total: Dec;
  buy_total: Dec;
  buy_scale_pct: Dec | null;
  band_pct: Dec;
  actions: RebalanceAction[];
  warnings: string[];
}

export interface RecommendedLimit {
  ticker: string;
  sigma_pct: Dec | null;
  recommended_pct: number | null;
  bars: number;
  reason: string | null;
}

/** A backtest report saved by app.history_cli (read-only). */
export interface HistoryReport {
  name: string;
  created_at: string;
  seed: number;
  count: number;
  result: BacktestResult;
}
