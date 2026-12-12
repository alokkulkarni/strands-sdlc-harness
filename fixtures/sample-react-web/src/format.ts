/** Money for display, e.g. £1,250.50; amounts arrive as decimal numbers from the API. */
export function formatMoney(amount: number, currency: string): string {
  return new Intl.NumberFormat("en-GB", { style: "currency", currency }).format(amount);
}
