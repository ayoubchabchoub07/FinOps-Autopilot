const money = new Intl.NumberFormat("fr-FR", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 2,
});
const compact = new Intl.NumberFormat("fr-FR", {
  notation: "compact",
  maximumFractionDigits: 1,
});

/** Amounts arrive as exact decimal strings; null means unknown, never zero. */
export function toNumber(value: string | number | null | undefined) {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function usd(value: string | number | null | undefined): string {
  const parsed = toNumber(value);
  return parsed === null ? "N/D" : money.format(parsed);
}

export function short(value: number): string {
  return compact.format(value);
}

export function percent(value: string | number | null | undefined): string {
  const parsed = toNumber(value);
  return parsed === null ? "N/D" : `${parsed.toFixed(1)} %`;
}

export function monthStart(isoDate: string): string {
  return `${isoDate.slice(0, 8)}01`;
}

export function addDays(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
