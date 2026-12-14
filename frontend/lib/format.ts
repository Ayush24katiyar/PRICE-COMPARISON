const inr = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});

export function formatPrice(value: number): string {
  return inr.format(value);
}

/** Whole-percent saving, or null when there is nothing to shout about. */
export function discountPercent(
  price: number,
  mrp: number | null,
): number | null {
  if (
    mrp === null ||
    !Number.isFinite(price) ||
    !Number.isFinite(mrp) ||
    mrp <= price
  ) {
    return null;
  }
  const percent = Math.round(((mrp - price) / mrp) * 100);
  return percent > 0 ? percent : null;
}

export function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export function formatLatency(latencyMs: number): string {
  return `${(latencyMs / 1000).toFixed(1)}s`;
}

/** Store timestamps are UTC; readers here are in India. */
export function formatFetchedAt(timestamp: string): string | null {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  }).format(date);
}
