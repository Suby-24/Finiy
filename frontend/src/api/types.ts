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

/** Latest known price of one stock; daily closes only, never a live price. */
export interface StockPrice {
  ticker: string;
  price: Dec | null;
  price_date: string | null;
  source: "massive" | "manual" | "demo" | "daily_bar" | null;
  previous_date: string | null; // null: no close stored for the trading day before
  change: Dec | null;
  change_pct: Dec | null;
  bar_date: string | null; // the day charts, the buy score and the combined analysis use
  expected_date: string; // last weekday before today in New York; may be a market holiday
  stale: boolean;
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
  kind: "price" | "news" | "bars" | "financial" | "daily_report";
  status: "running" | "succeeded" | "failed";
  done: number;
  total: number;
  result?: { report_date?: string } | null;
  error: string | null;
}

export interface ChatStatus {
  configured: boolean;
  model: string;
  daily_limit: number;
  used_today: number;
  max_chars: number;
  quick_requests: string[]; // answered by fixed rules, without Gemini
}

export interface ChatStep {
  label: string;
  status: "done" | "failed" | "rejected" | "skipped" | "pending";
  detail?: string;
  sent?: string; // new text that went to Gemini because of this step
}

/** Written by Gemini from SEC figures; "hidden" when a number or unit was not in them. */
export interface ChatAnswer {
  status: "ok" | "hidden";
  text: string | null;
  sources: { ticker: string; period_end: string }[]; // empty: no stored filings were found
}

export type ChatStopReason =
  | "done" | "rule" | "waiting_for_user" | "answer_hidden" | "no_answer"
  | "call_limit" | "daily_limit" | "time_limit" | "model_error";

// Own unvalidated yardstick (docs/done/financial-score-draft.md); not a fair value or a signal.
export interface FinancialAxis {
  score:string|null; coverage:string; held_reasons:string[]; missing:string[]; areas:Record<string,string|null>;
}
export interface FinancialScore {
  version:string; quality:FinancialAxis; price:FinancialAxis; strengths:string[]; risks:string[];
  items:{key:string; axis:"quality"|"price"; area:string; weight:number; score:string|null; note:string|null}[];
}

/** docs/done/fair-value-draft.md section 27. Reference values, not a buy price or a forecast. */
export interface FairValue {
  version:string; status:"ok"|"current_only"|"held"; reason:string|null; state:"sound"|"peak"|"weak"|null;
  basis:{end:string; quarters:boolean; eps:string; earnings:string|null; cash_ratio:string|null; free_cash:string|null}|null;
  checks:{key:"operating"|"cash"|"interest"; passed:boolean|null; detail:string|null}[]|null;
  sales:{grew:number; years:number}|null; margin:{now:string; average:string}|null;
  range:{low:string; high:string}|null; position:{place:"below"|"inside"|"above"; gap_pct:string|null}|null;
  other:{current:string; weaker:string|null}|null;
  expectation:{ratio:string; reached:number; total:number; firms:number; discount_pct:string; growth_after_pct:string}|null;
  reach:{fall_pct:string; reached:number; total:number}|null;
  investment:{extra:string; needed_profit:string; needed_pct:string|null; capex_to_cash_pct:string|null}|null;
  market:{as_of:string; support:string|null; resistance:string|null}|null;
  finances:{end:string; verdict:"earning_cash"|"earning_no_cash"|"earning"|"losing"|"cycle"|null;
    operating:{good:number; years:number}; cash:{good:number; years:number}; revenue_growth:string|null}|null;
  price:string|null; price_date:string|null; warnings:string[];
}

export interface FinancialReport {
  ticker:string; name:string; industry:string; updated:string;
  price:string|null; price_date:string|null; price_source:"massive"|"manual"|"demo"|"daily_bar"|null; summary:string[]; warnings:string[]; score:FinancialScore; fair_value:FairValue;
  years:{end:string; filed:string; url:string; values:Record<string,string|null>;
    metrics:Record<string,string|null>; sources:Record<string,string>; states:Record<string,string>; issues:string[]}[];
}

export type ChatResult =
  | {tool:string; kind:"financial_report"|"financials"; data:FinancialReport|null}
  | { tool: string; kind: "report"; data: { report: Report; limits: Limits } }
  | { tool: string; kind: "balance"; data: { balance: StoredBalance | null } }
  | { tool: string; kind: "prices"; data: { prices: PriceRow[]; not_held: string[] } }
  | { tool: string; kind: "news"; data: NewsResponse }
  | { tool: string; kind: "explain"; data: { metric: string; title: string; text: string } }
  | { tool: string; kind: "screen"; data: { screen: "dashboard" | "balance" | "market"; reason: string } };

export interface ChatResponse {
  run_id: string;
  sent_text: string | null; // null: handled by a rule, nothing was sent
  masked_count: number;
  model: string | null;
  steps: ChatStep[];
  prices: StockPrice[]; // one per analysed stock, shown first and never sent to Gemini
  results: ChatResult[];
  pending: { action_id: string; tool: string; args: Record<string, unknown>; label: string }[];
  text: string | null; // a general reply, not based on data
  answer: ChatAnswer | null;
  stop_reason: ChatStopReason;
  gemini_calls: number;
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
  technical: {
    atr: number | null;
    stop: number | null;
    resistance: number | null;
    ratio: number | null;
    relative: number | null;
    trend: "up" | "down" | "mixed" | null;
    breakout: boolean | null;
  };
  support_strength: {
    contacts: number;
    wins: number;
    age: number | null;
    median_atr: number;
    scores: { count: number; rate: number; strength: number; recent: number };
    score: number;
  } | null;
  support_break: SupportBreak | null;
  weight_limit: { status: "exceeded" | "within" | "not_set" | "unknown"; weight_pct: string | null; limit_pct: string | null } | null;
  benchmark: { ticker: string; fetch: { from_date: string; to_date: string; fetched_at: string } | null };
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
  reason: "limit" | "target" | "within_band" | "no_target" | "cash_short" | "under_one_share" | "limit_fraction" | "target_fraction";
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

export interface CombinedReport {
  ticker: string;
  verdict: "before_filing" | "quality_missing" | "observe" | "held" | "conflict" | "signal_missing" | "review" | "watch" | "wait";
  quality: string | null;
  candidate: boolean | null;
  held: boolean;
  annual_end: string | null;
  earnings_end: string | null;
  filed: string | null;
  as_of: string | null;
  close: string | null;
  buy_score: string | null;
  buy: "buy_candidate" | "watch" | "none" | null;
  conflict: boolean;
  sell: "sell_review" | "none" | null;
  price_range: { low: string; high: string } | null;
  position: "above" | "inside" | "below" | null;
  price_score: string | null;
  warnings: string[];
}

export interface DailyReportHolding {
  ticker: string;
  average_cost: Dec;
  close: Dec | null;
  change_pct: Dec | null;
  impact: Dec | null;
  impact_pct: Dec | null;
  pnl_pct: Dec | null;
  peak_close: Dec | null;
  peak_date: string | null;
  peak_pnl_pct: Dec | null;
  from_peak_pct: Dec | null;
  peak_bars: number;
  stage: number | null;
  stage_new: boolean;
  reason: "no_report_bar" | "no_previous_bar" | null;
}

export interface DailyReportCheck {
  kind: "limit" | "support" | "data";
  ticker: string | null;
  state: "hit" | "unknown";
  reason: string | null;
  weight_pct: Dec | null;
  limit_pct: Dec | null;
  break_date: string | null;
  support: Dec | null;
  close: Dec | null;
  last_bar: string | null;
  fetch_error: "rate_limited" | "provider_error" | null;
}

export interface DailyReport {
  version: 1;
  report_date: string;
  previous_date: string | null;
  status: "complete" | "partial";
  balance_date: string;
  summary: string;
  change: {
    total: Dec | null;
    amount: Dec | null;
    pct: Dec | null;
    spy_pct: Dec | null;
    vs_spy: Dec | null;
    covered: number;
    holdings: number;
  };
  holdings: DailyReportHolding[];
  checks: DailyReportCheck[];
  news: { ticker: string; failed: boolean; items: { title: string; publisher: string | null; url: string; published_at: string }[] }[];
  notes: string[];
  split_tickers: string[];
}
