package characterisation;

import java.io.ByteArrayOutputStream;
import java.math.BigDecimal;
import java.util.List;

/**
 * ACCTREC (legacy/copybooks/ACCTREC.cpy), 24 bytes: ACCT-ID X(8), ACCT-TYPE X(1), ACCT-BALANCE S9(9)V99 COMP-3 (6
 * bytes, BigDecimal scale 2), ACCT-RATE-BP 9(4), ACCT-DAYS 9(3), FILLER X(2).
 */
public record AccountRecord(String id, String type, BigDecimal balance, int rateBp, int days) {
  public static final int LENGTH = 24;

  public byte[] encode() {
    ByteArrayOutputStream out = new ByteArrayOutputStream(LENGTH);
    out.writeBytes(Packed.text(id, 8));
    out.writeBytes(Packed.text(type, 1));
    out.writeBytes(Packed.encode(balance, 11, 2));
    out.writeBytes(Packed.zoned(rateBp, 4));
    out.writeBytes(Packed.zoned(days, 3));
    out.writeBytes(Packed.text("", 2));
    return out.toByteArray();
  }

  public static byte[] encodeAll(List<AccountRecord> records) {
    ByteArrayOutputStream out = new ByteArrayOutputStream(records.size() * LENGTH);
    for (AccountRecord r : records) out.writeBytes(r.encode());
    return out.toByteArray();
  }
}
