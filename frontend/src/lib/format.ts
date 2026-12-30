// Display formatting only. Financial calculations stay in the Python backend (Decimal).
const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

export const formatUsd = (value: number) => usd.format(value);

export const formatSignedUsd = (value: number) =>
  `${value > 0 ? "+" : value < 0 ? "−" : ""}${usd.format(Math.abs(value))}`;

export const formatPct = (value: number) => `${value.toFixed(2)}%`;

export const formatDateTime = (iso: string) =>
  new Date(iso).toLocaleString("ko-KR", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });

/** Korean convention: gain red ("up"), loss blue ("down"). */
export const pnlTone = (value: number): "up" | "down" | undefined =>
  value > 0 ? "up" : value < 0 ? "down" : undefined;

/** Signed percentage, 2 decimals. Null (zero cost) shows as a dash. */
export const formatSignedPct = (value: number | null) =>
  value === null ? "—" : `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(2)}%`;

/** Decimal strings from the API are parsed only for display formatting. */
export const n = (value: string | null | undefined): number => (value == null ? NaN : Number(value));

export const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

export const PRICE_SOURCE = { massive: "Massive 전일 종가", manual: "직접 입력", demo: "데모(합성)", daily_bar: "일봉 종가" } as const;
