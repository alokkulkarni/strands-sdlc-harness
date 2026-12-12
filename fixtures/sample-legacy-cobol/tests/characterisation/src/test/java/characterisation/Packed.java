package characterisation;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;

/**
 * COBOL field codecs (REQ-MIG-005, the numeric-semantics skill): COMP-3 packed decimal to and from BigDecimal at the
 * copybook's exact scale (two digits a byte, the sign in the last nibble: C positive, D negative, F unsigned), never
 * through a float; unsigned zoned DISPLAY numerics; PIC X text, space-padded.
 */
public final class Packed {
  private Packed() {}

  /** Bytes of a COMP-3 field of {@code digits} digits: digits / 2 + 1. */
  public static int size(int digits) {
    return digits / 2 + 1;
  }

  public static byte[] encode(BigDecimal value, int digits, int scale) {
    BigInteger unscaled = value.setScale(scale).unscaledValue(); // throws if the value needs rounding
    String text = unscaled.abs().toString();
    if (text.length() > digits)
      throw new IllegalArgumentException(value + " does not fit PIC S9(" + (digits - scale) + ")V9(" + scale + ")");
    int bytes = size(digits);
    StringBuilder nibbles = new StringBuilder();
    for (int i = text.length(); i < bytes * 2 - 1; i++) nibbles.append('0');
    nibbles.append(text);
    int[] n = new int[bytes * 2];
    for (int i = 0; i < bytes * 2 - 1; i++) n[i] = nibbles.charAt(i) - '0';
    n[bytes * 2 - 1] = unscaled.signum() < 0 ? 0xD : 0xC;
    byte[] out = new byte[bytes];
    for (int i = 0; i < bytes; i++) out[i] = (byte) ((n[2 * i] << 4) | n[2 * i + 1]);
    return out;
  }

  public static BigDecimal decode(byte[] data, int offset, int digits, int scale) {
    int bytes = size(digits);
    StringBuilder text = new StringBuilder();
    int sign = 0;
    for (int i = 0; i < bytes; i++) {
      int b = data[offset + i] & 0xFF;
      int hi = b >> 4, lo = b & 0xF;
      if (hi > 9) throw new IllegalArgumentException("bad packed digit at byte " + (offset + i));
      text.append((char) ('0' + hi));
      if (i == bytes - 1) sign = lo;
      else {
        if (lo > 9) throw new IllegalArgumentException("bad packed digit at byte " + (offset + i));
        text.append((char) ('0' + lo));
      }
    }
    if (sign != 0xC && sign != 0xD && sign != 0xF)
      throw new IllegalArgumentException("bad packed sign " + Integer.toHexString(sign));
    BigDecimal v = new BigDecimal(new BigInteger(text.toString()), scale);
    return sign == 0xD ? v.negate() : v;
  }

  public static byte[] zoned(int value, int digits) {
    String text = Integer.toString(value);
    if (value < 0 || text.length() > digits) throw new IllegalArgumentException(value + " does not fit PIC 9(" + digits + ")");
    return "0".repeat(digits - text.length()).concat(text).getBytes(StandardCharsets.US_ASCII);
  }

  public static byte[] text(String value, int length) {
    if (value.length() > length) throw new IllegalArgumentException(value + " does not fit PIC X(" + length + ")");
    return (value + " ".repeat(length - value.length())).getBytes(StandardCharsets.US_ASCII);
  }

  public static String text(byte[] data, int offset, int length) {
    return new String(data, offset, length, StandardCharsets.US_ASCII).stripTrailing();
  }
}
