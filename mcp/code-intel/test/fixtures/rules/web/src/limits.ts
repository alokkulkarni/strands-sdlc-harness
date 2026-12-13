export function needsApproval(amount: number): boolean {
  return amount > 5000;
}

export function shippingCost(weight: number): number {
  if (weight >= 20) {
    return weight * 1.5;
  }
  return 4.99;
}
