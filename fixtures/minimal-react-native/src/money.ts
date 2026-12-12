/** "GBP 1,250.50": amounts arrive as decimal strings from the API and are never parsed into floats for sums. */
export function formatMoney(amount: string, currency: string): string {
  const [whole = "0", fraction = ""] = amount.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${currency} ${grouped}.${fraction.padEnd(2, "0").slice(0, 2)}`;
}
