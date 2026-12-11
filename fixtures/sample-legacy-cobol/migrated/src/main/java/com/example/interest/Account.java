package com.example.interest;

import java.math.BigDecimal;

/** ACCTREC, 24 bytes: id X(8), type X(1), balance S9(9)V99 COMP-3 (6), rate 9(4), days 9(3), filler X(2). */
record Account(String id, String type, BigDecimal balance, int rateBp, int days) {
  static final int LENGTH = 24;

  static Account decode(byte[] data, int at) {
    return new Account(
        Fields.text(data, at, 8),
        Fields.text(data, at + 8, 1),
        Fields.unpack(data, at + 9, 11, 2),
        Fields.zoned(data, at + 15, 4),
        Fields.zoned(data, at + 19, 3));
  }
}
