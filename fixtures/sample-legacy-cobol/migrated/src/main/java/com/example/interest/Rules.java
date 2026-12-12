package com.example.interest;

import java.math.BigDecimal;
import java.math.RoundingMode;

/** The confirmed rules (.harness/re/rules/register.json), with the numeric semantics the legacy program has. */
final class Rules {
  private Rules() {}

  static final BigDecimal TIER_LIMIT = new BigDecimal("100000.00"); // BR-INT-004
  static final int TIER_BONUS_BP = 25; // BR-INT-004
  static final BigDecimal OVERDRAWN_LIMIT = new BigDecimal("-5000.00"); // BR-INT-005
  static final BigDecimal FEE_LIMIT = new BigDecimal("1000.00"); // BR-INT-006
  static final BigDecimal BUSINESS_FEE = new BigDecimal("2.50"); // BR-INT-006
  static final BigDecimal TAX_RATE = new BigDecimal("0.20"); // BR-INT-003
  static final BigDecimal BP_DAYS = BigDecimal.valueOf(3_650_000L); // 10,000 basis points × 365 days
  private static final BigDecimal ZERO = BigDecimal.ZERO.setScale(2);

  static Interest apply(Account a) {
    BigDecimal interest = ZERO;
    BigDecimal tax = ZERO;
    String status;
    if (a.balance().signum() <= 0) {
      // BR-INT-001: no interest on a zero or negative balance; BR-INT-005: overdrawn beyond the limit is OD
      status = a.balance().compareTo(OVERDRAWN_LIMIT) < 0 ? "OD" : "NI";
    } else {
      int rate = a.rateBp() + (a.balance().compareTo(TIER_LIMIT) > 0 ? TIER_BONUS_BP : 0);
      // BR-INT-002: exact product, rounded half away from zero (positive here, so HALF_UP) to cents once
      BigDecimal exact = a.balance().multiply(BigDecimal.valueOf((long) rate * a.days()));
      // BR-INT-008: INT-INTEREST holds 7 integer digits; an oversized result keeps its low-order digits
      interest = fit(exact.divide(BP_DAYS, 2, RoundingMode.HALF_UP), 7);
      // BR-INT-003: savings withhold 20%, truncated (no ROUNDED in the legacy COMPUTE)
      if (a.type().equals("S")) tax = interest.multiply(TAX_RATE).setScale(2, RoundingMode.DOWN);
      status = "OK";
    }
    // BR-INT-006: business accounts strictly below the limit pay the flat fee
    BigDecimal fee = a.type().equals("B") && a.balance().compareTo(FEE_LIMIT) < 0 ? BUSINESS_FEE : ZERO;
    // BR-INT-007, BR-INT-008: exact, then stored in INT-NEW-BALANCE's 9 integer digits
    BigDecimal newBalance = fit(a.balance().add(interest).subtract(tax).subtract(fee), 9);
    return new Interest(a.id(), interest, tax, fee, newBalance, status);
  }

  /** A value stored in a field of {@code digits} integer digits without ON SIZE ERROR: its high-order digits drop. */
  static BigDecimal fit(BigDecimal value, int digits) {
    return value.remainder(BigDecimal.TEN.pow(digits));
  }
}
