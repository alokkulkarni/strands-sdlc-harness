      *================================================================*
      * INTREC - INTEREST OUTPUT RECORD (30 BYTES, FIXED)              *
      *   EVERY AMOUNT IS PACKED DECIMAL WITH 2 DIGITS AFTER THE POINT.*
      *================================================================*
       01  INT-REC.
           05  INT-ACCT-ID         PIC X(8).
           05  INT-INTEREST        PIC S9(7)V99 COMP-3.
           05  INT-TAX             PIC S9(7)V99 COMP-3.
           05  INT-FEE             PIC S9(5)V99 COMP-3.
           05  INT-NEW-BALANCE     PIC S9(9)V99 COMP-3.
           05  INT-STATUS          PIC X(2).
