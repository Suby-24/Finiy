// SYNTHETIC EXAMPLE DATA for the design draft. Not real prices, news, or an actual account.
// Values are precomputed for display only; real results will come from the backend.

export type PriceSource = "massive" | "manual";

export interface Position {
  ticker: string;
  quantity: number;
  averageCost: number;
  price: number;
  priceDate: string;
  source: PriceSource;
  fetchedAt: string;
}

export const balance = {
  balanceDate: "2026-11-20",
  updatedAt: "2026-11-27T10:18:02Z",
  cash: 1500,
};

export const positions: Position[] = [
  { ticker: "VOO", quantity: 5, averageCost: 420, price: 510, priceDate: "2026-11-26", source: "massive", fetchedAt: "2026-11-27T09:00:00Z" },
  { ticker: "AAPL", quantity: 10, averageCost: 150, price: 190, priceDate: "2026-11-26", source: "massive", fetchedAt: "2026-11-27T09:00:12Z" },
  { ticker: "MSFT", quantity: 4, averageCost: 310, price: 415, priceDate: "2026-11-26", source: "massive", fetchedAt: "2026-11-27T09:00:25Z" },
  { ticker: "NVDA", quantity: 8, averageCost: 95, price: 140, priceDate: "2026-11-25", source: "manual", fetchedAt: "2026-11-26T22:10:00Z" },
];

// Previous cached price per ticker (synthetic), used for "change vs previous price".
export const previousPrices: Record<string, { price: number; priceDate: string }> = {
  VOO: { price: 505.2, priceDate: "2026-11-25" },
  AAPL: { price: 192.5, priceDate: "2026-11-25" },
  MSFT: { price: 415, priceDate: "2026-11-25" },
  NVDA: { price: 133.4, priceDate: "2026-11-21" },
};

export interface RefreshLogEntry {
  at: string;
  kind: "price" | "news" | "manual";
  summary: string;
  failed: string[];
}

export const refreshLog: RefreshLogEntry[] = [
  { at: "2026-11-27T09:00:00Z", kind: "price", summary: "가격 갱신 · 4종목 요청, 3종목 성공", failed: ["NVDA"] },
  { at: "2026-11-26T22:10:00Z", kind: "manual", summary: "NVDA 가격 직접 입력 ($140.00, 2026-11-25)", failed: [] },
  { at: "2026-11-26T21:30:00Z", kind: "news", summary: "뉴스 갱신 · 최근 7일, 4종목, 기사 4건", failed: [] },
];

export const weightLimits = { default: 25 as number | null, perTicker: {} as Record<string, number> };

export function summarize() {
  const rows = positions.map((p) => {
    const marketValue = p.quantity * p.price;
    const costBasis = p.quantity * p.averageCost;
    const pnl = marketValue - costBasis;
    // P&L rate = P&L / cost basis x 100 (agreed rule; display-only here). Zero cost -> null.
    return { ...p, marketValue, costBasis, pnl, pnlRate: costBasis > 0 ? (pnl / costBasis) * 100 : null };
  });
  const securities = rows.reduce((s, r) => s + r.marketValue, 0);
  const cost = rows.reduce((s, r) => s + r.costBasis, 0);
  const total = securities + balance.cash;
  const withWeights = rows.map((r) => ({ ...r, weight: (r.marketValue / total) * 100 }));
  const ranked = [...withWeights].sort((a, b) => b.weight - a.weight);
  const hhi = rows.reduce((s, r) => s + ((r.marketValue / securities) * 100) ** 2, 0);
  const dates = [...new Set(rows.map((r) => r.priceDate))].sort();
  return {
    rows: withWeights,
    securities,
    cost,
    total,
    pnl: securities - cost,
    pnlRate: cost > 0 ? ((securities - cost) / cost) * 100 : null,
    cashWeight: (balance.cash / total) * 100,
    top3: ranked.slice(0, 3).reduce((s, r) => s + r.weight, 0),
    largest: ranked[0],
    hhi,
    effective: 10000 / hhi,
    dates,
    exceeded: weightLimits.default === null ? [] : withWeights.filter((r) => r.weight > (weightLimits.perTicker[r.ticker] ?? weightLimits.default!)),
  };
}

export interface NewsItem {
  id: string;
  ticker: string;
  title: string;
  description: string | null;
  publisher: string;
  publishedAt: string;
  url: string;
}

export const news: NewsItem[] = [
  { id: "n1", ticker: "AAPL", title: "[예시] 애플, 신규 기기 공개 행사 일정 발표", description: "[예시 요약] 공급자가 제공한 요약 문장이 이 자리에 표시됩니다.", publisher: "Example Wire", publishedAt: "2026-11-26T14:30:00Z", url: "https://example.com/aapl-1" },
  { id: "n2", ticker: "AAPL", title: "[예시] 애플 관련 업계 동향 기사 제목", description: null, publisher: "Sample Daily", publishedAt: "2026-11-24T09:05:00Z", url: "https://example.com/aapl-2" },
  { id: "n3", ticker: "NVDA", title: "[예시] 엔비디아 실적 발표 관련 제목", description: "[예시 요약] 제목과 함께 제공된 설명만 저장하며 원문은 읽지 않습니다.", publisher: "Example Wire", publishedAt: "2026-11-25T21:00:00Z", url: "https://example.com/nvda-1" },
  { id: "n4", ticker: "VOO", title: "[예시] S&P 500 지수 주간 흐름 정리", description: "[예시 요약] 지수 ETF 관련 공급자 요약.", publisher: "Sample Markets", publishedAt: "2026-11-22T16:45:00Z", url: "https://example.com/voo-1" },
];
