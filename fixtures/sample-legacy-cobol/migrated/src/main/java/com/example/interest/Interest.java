package com.example.interest;

import java.math.BigDecimal;

/** INTREC, 30 bytes: id X(8), interest S9(7)V99 (5), tax S9(7)V99 (5), fee S9(5)V99 (4), new balance S9(9)V99 (6), status X(2). */
record Interest(String id, BigDecimal interest, BigDecimal tax, BigDecimal fee, BigDecimal newBalance, String status) {
  static final int LENGTH = 30;

  static void encode(Interest r, byte[] out, int at) {
    Fields.put(out, at, Fields.text(r.id(), 8));
    Fields.put(out, at + 8, Fields.pack(r.interest(), 9, 2));
    Fields.put(out, at + 13, Fields.pack(r.tax(), 9, 2));
    Fields.put(out, at + 18, Fields.pack(r.fee(), 7, 2));
    Fields.put(out, at + 22, Fields.pack(r.newBalance(), 11, 2));
    Fields.put(out, at + 28, Fields.text(r.status(), 2));
  }
}
