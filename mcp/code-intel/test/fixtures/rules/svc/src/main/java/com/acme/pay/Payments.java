package com.acme.pay;

public class Payments {
  static final double FEE_RATE = 0.025;

  public boolean needsApproval(long amount) {
    if (amount > 10000) {
      return true;
    }
    return false;
  }

  public void register(int age) {
    if (age < 18) {
      throw new IllegalArgumentException("customer must be an adult");
    }
  }

  public double fee(long amount) {
    return amount * FEE_RATE;
  }
}
