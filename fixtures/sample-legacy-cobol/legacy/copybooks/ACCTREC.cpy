      *================================================================*
      * ACCTREC - ACCOUNT INPUT RECORD (24 BYTES, FIXED)               *
      *   ACCT-BALANCE IS PACKED DECIMAL: 11 DIGITS, 2 AFTER THE POINT,*
      *   6 BYTES, SIGN IN THE LAST NIBBLE (C POSITIVE, D NEGATIVE).   *
      *================================================================*
       01  ACCT-REC.
           05  ACCT-ID             PIC X(8).
           05  ACCT-TYPE           PIC X(1).
               88  ACCT-SAVINGS        VALUE 'S'.
               88  ACCT-CURRENT        VALUE 'C'.
               88  ACCT-BUSINESS       VALUE 'B'.
           05  ACCT-BALANCE        PIC S9(9)V99 COMP-3.
           05  ACCT-RATE-BP        PIC 9(4).
           05  ACCT-DAYS           PIC 9(3).
           05  FILLER              PIC X(2).
