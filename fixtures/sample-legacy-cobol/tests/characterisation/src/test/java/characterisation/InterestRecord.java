package characterisation;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/**
 * INTREC (legacy/copybooks/INTREC.cpy), 30 bytes: INT-ACCT-ID X(8), INT-INTEREST S9(7)V99 COMP-3 (5), INT-TAX
 * S9(7)V99 COMP-3 (5), INT-FEE S9(5)V99 COMP-3 (4), INT-NEW-BALANCE S9(9)V99 COMP-3 (6), INT-STATUS X(2).
 */
public record InterestRecord(
    String id, BigDecimal interest, BigDecimal tax, BigDecimal fee, BigDecimal newBalance, String status) {
  public static final int LENGTH = 30;

  public static List<InterestRecord> decodeAll(byte[] data) {
    if (data.length % LENGTH != 0)
      throw new IllegalStateException("output is " + data.length + " bytes: not whole " + LENGTH + "-byte records");
    List<InterestRecord> out = new ArrayList<>();
    for (int at = 0; at < data.length; at += LENGTH)
      out.add(
          new InterestRecord(
              Packed.text(data, at, 8),
              Packed.decode(data, at + 8, 9, 2),
              Packed.decode(data, at + 13, 9, 2),
              Packed.decode(data, at + 18, 7, 2),
              Packed.decode(data, at + 22, 11, 2),
              Packed.text(data, at + 28, 2)));
    return out;
  }

  /** The canonical form: the copybook's field names, every value a string (decimals exact, at their scale). */
  public String toJson() {
    return "{\"INT-ACCT-ID\":" + Canonical.quote(id)
        + ",\"INT-INTEREST\":" + Canonical.quote(interest.toPlainString())
        + ",\"INT-TAX\":" + Canonical.quote(tax.toPlainString())
        + ",\"INT-FEE\":" + Canonical.quote(fee.toPlainString())
        + ",\"INT-NEW-BALANCE\":" + Canonical.quote(newBalance.toPlainString())
        + ",\"INT-STATUS\":" + Canonical.quote(status) + "}";
  }

  /** The same record as a pipe-separated row (a snapshot's expected.psv). */
  public String toRow() {
    return String.join("|", id, interest.toPlainString(), tax.toPlainString(), fee.toPlainString(),
        newBalance.toPlainString(), status);
  }
}
