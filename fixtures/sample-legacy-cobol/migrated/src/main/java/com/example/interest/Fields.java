package com.example.interest;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;

/** COBOL field codecs at the boundary: COMP-3 to and from BigDecimal at the copybook's scale (never a float). */
final class Fields {
  private Fields() {}

  static BigDecimal unpack(byte[] data, int at, int digits, int scale) {
    int bytes = digits / 2 + 1;
    StringBuilder text = new StringBuilder();
    for (int i = 0; i < bytes; i++) {
      int b = data[at + i] & 0xFF;
      text.append((char) ('0' + (b >> 4)));
      if (i < bytes - 1) text.append((char) ('0' + (b & 0xF)));
      else if ((b & 0xF) == 0xD) text.insert(0, '-');
    }
    return new BigDecimal(new BigInteger(text.toString()), scale);
  }

  static byte[] pack(BigDecimal value, int digits, int scale) {
    BigInteger unscaled = value.setScale(scale).unscaledValue();
    String text = unscaled.abs().toString();
    if (text.length() > digits) throw new ArithmeticException(value + " does not fit " + digits + " digits");
    int bytes = digits / 2 + 1;
    String nibbles = "0".repeat(bytes * 2 - 1 - text.length()) + text;
    byte[] out = new byte[bytes];
    for (int i = 0; i < bytes; i++) {
      int hi = nibbles.charAt(2 * i) - '0';
      int lo = i < bytes - 1 ? nibbles.charAt(2 * i + 1) - '0' : (unscaled.signum() < 0 ? 0xD : 0xC);
      out[i] = (byte) ((hi << 4) | lo);
    }
    return out;
  }

  static int zoned(byte[] data, int at, int length) {
    return Integer.parseInt(new String(data, at, length, StandardCharsets.US_ASCII));
  }

  static String text(byte[] data, int at, int length) {
    return new String(data, at, length, StandardCharsets.US_ASCII).stripTrailing();
  }

  static byte[] text(String value, int length) {
    return (value + " ".repeat(Math.max(0, length - value.length()))).substring(0, length).getBytes(StandardCharsets.US_ASCII);
  }

  static void put(byte[] out, int at, byte[] field) {
    System.arraycopy(field, 0, out, at, field.length);
  }
}
