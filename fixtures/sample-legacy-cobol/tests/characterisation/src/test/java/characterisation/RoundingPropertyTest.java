package characterisation;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;
import org.junit.jupiter.api.Test;

/**
 * Rounding and limits over a wide, seeded range (SDD 06 §3, REQ-MIG-005): the boundary values (half a cent exactly,
 * the tier and fee limits, the largest balance the field holds) and 500 random accounts, in one batch. Each output
 * holds the confirmed rules' arithmetic: interest is the exact product rounded half away from zero to cents
 * (BR-INT-002, with the tier bonus BR-INT-004), tax is 20% of it truncated (BR-INT-003), the fee BR-INT-006, the new
 * balance exact (BR-INT-007); a result too large for its field keeps only its low-order digits, as COBOL stores it
 * without ON SIZE ERROR (BR-INT-008: INT-INTEREST holds 7 integer digits, INT-NEW-BALANCE 9). The same seed gives the same accounts on both sides, so the equivalence diff compares
 * the recorded outputs record for record.
 */
class RoundingPropertyTest {
  private static final long SEED = 20261102L;

  @Test
  void roundingAndLimitsHoldOverAWideRange() throws Exception {
    List<AccountRecord> accounts = new ArrayList<>(boundaries());
    Random random = new Random(SEED);
    String[] types = {"S", "C", "B"};
    for (int i = 0; i < 500; i++) {
      // balances from -10,000.00 to 10,000,000.00, rates to 20%: interest stays inside INT-INTEREST's 7 digits
      long cents = (long) (random.nextDouble() * 1_001_000_000L) - 1_000_000L;
      accounts.add(
          new AccountRecord(
              String.format("P%07d", i),
              types[random.nextInt(3)],
              BigDecimal.valueOf(cents, 2),
              random.nextInt(2_001),
              1 + random.nextInt(366)));
    }
    List<InterestRecord> out = Characterisation.runBatch(accounts);
    Characterisation.record("property-rounding", out);
    assertEquals(accounts.size(), out.size());
    for (int i = 0; i < accounts.size(); i++) check(accounts.get(i), out.get(i));
  }

  private static List<AccountRecord> boundaries() {
    return List.of(
        new AccountRecord("BHALF001", "C", new BigDecimal("36.50"), 100, 5), // 0.005 exactly: rounds up
        new AccountRecord("BHALF002", "S", new BigDecimal("109.50"), 100, 5), // 0.015 exactly
        new AccountRecord("BUNDER01", "C", new BigDecimal("36.49"), 100, 5), // 0.004999…: rounds down
        new AccountRecord("BTIER001", "S", new BigDecimal("100000.00"), 200, 30), // at the limit: no bonus
        new AccountRecord("BTIER002", "S", new BigDecimal("100000.01"), 200, 30), // above: bonus
        new AccountRecord("BFEE0001", "B", new BigDecimal("999.99"), 100, 30),
        new AccountRecord("BFEE0002", "B", new BigDecimal("1000.00"), 100, 30),
        new AccountRecord("BMAX0001", "S", new BigDecimal("999999999.99"), 9999, 366),
        new AccountRecord("BOD00001", "C", new BigDecimal("-5000.00"), 100, 30),
        new AccountRecord("BOD00002", "C", new BigDecimal("-5000.01"), 100, 30),
        new AccountRecord("BZERO001", "S", new BigDecimal("0.00"), 100, 30),
        new AccountRecord("BCENT001", "S", new BigDecimal("0.01"), 1, 1));
  }

  /** A value stored in a field of {@code digits} integer digits without ON SIZE ERROR: its high-order digits drop. */
  private static BigDecimal fit(BigDecimal value, int digits) {
    return value.remainder(BigDecimal.TEN.pow(digits));
  }

  private static void check(AccountRecord a, InterestRecord r) {
    String why = a.toString();
    assertEquals(a.id(), r.id(), why);
    BigDecimal interest = BigDecimal.ZERO.setScale(2);
    BigDecimal tax = BigDecimal.ZERO.setScale(2);
    String status;
    if (a.balance().signum() <= 0) {
      status = a.balance().compareTo(new BigDecimal("-5000.00")) < 0 ? "OD" : "NI";
    } else {
      int rate = a.rateBp() + (a.balance().compareTo(new BigDecimal("100000.00")) > 0 ? 25 : 0);
      BigDecimal exact = a.balance().multiply(BigDecimal.valueOf((long) rate * a.days()));
      interest = fit(exact.divide(BigDecimal.valueOf(3_650_000L), 2, RoundingMode.HALF_UP), 7);
      if (a.type().equals("S")) tax = interest.multiply(new BigDecimal("0.20")).setScale(2, RoundingMode.DOWN);
      status = "OK";
    }
    BigDecimal fee =
        a.type().equals("B") && a.balance().compareTo(new BigDecimal("1000.00")) < 0
            ? new BigDecimal("2.50")
            : BigDecimal.ZERO.setScale(2);
    assertEquals(interest, r.interest(), "interest " + why);
    assertEquals(tax, r.tax(), "tax " + why);
    assertEquals(fee, r.fee(), "fee " + why);
    assertEquals(fit(a.balance().add(interest).subtract(tax).subtract(fee), 9), r.newBalance(), "new balance " + why);
    assertEquals(status, r.status(), "status " + why);
    assertTrue(r.interest().scale() == 2 && r.newBalance().scale() == 2, "cents " + why);
  }
}
