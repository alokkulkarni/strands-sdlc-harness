package com.example.interest;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * The daily interest batch, migrated from INTCALC (the M12 fixture's stand-in for java-engineer's output: the target
 * spec built from the confirmed rules BR-INT-001..008). Reads ACCTREC records, writes INTREC records, the fixed-width
 * layouts kept at the boundary until consumers move (SDD 06 §5). Usage: InterestBatch <input> <output>.
 */
public final class InterestBatch {
  private InterestBatch() {}

  public static void main(String[] args) throws IOException {
    if (args.length != 2) {
      System.err.println("usage: InterestBatch <input> <output>");
      System.exit(2);
    }
    byte[] in = Files.readAllBytes(Path.of(args[0]));
    if (in.length % Account.LENGTH != 0)
      throw new IOException("input is " + in.length + " bytes: not whole " + Account.LENGTH + "-byte records");
    byte[] out = new byte[in.length / Account.LENGTH * Interest.LENGTH];
    for (int i = 0; i < in.length / Account.LENGTH; i++)
      Interest.encode(Rules.apply(Account.decode(in, i * Account.LENGTH)), out, i * Interest.LENGTH);
    Files.write(Path.of(args[1]), out);
    System.out.println("InterestBatch: " + in.length / Account.LENGTH + " accounts");
  }
}
