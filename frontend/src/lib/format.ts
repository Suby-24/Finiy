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
