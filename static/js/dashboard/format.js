/** format.js — Number formatting used by the summary. */

const intFormat = new Intl.NumberFormat("en-US");
const moneyFormat = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const moneyCompact = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1 });

export const fmtInt = (n) => intFormat.format(n || 0);
export const fmtMoney = (n) => moneyFormat.format(n || 0);
export const fmtMoneyCompact = (n) => (Math.abs(n || 0) >= 100000 ? moneyCompact.format(n) : moneyFormat.format(n || 0));
export const fmtPct = (n) => `${(n || 0).toFixed(1)}%`;

export function fmtTime(iso) {
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}
