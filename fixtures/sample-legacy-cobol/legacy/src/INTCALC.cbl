      *================================================================*
      * INTCALC - DAILY INTEREST BATCH                                 *
      *   READS ACCTIN (ACCTREC), WRITES INTOUT (INTREC), ONE OUTPUT   *
      *   RECORD PER ACCOUNT. SAMPLE-LEGACY-COBOL FIXTURE (SDLC-HARNESS*
      *   M12): A SMALL PROGRAM WITH THE NUMERIC SEMANTICS A MIGRATION *
      *   MUST KEEP - PACKED DECIMALS, ROUNDED, TRUNCATION.            *
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. INTCALC.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ACCT-FILE ASSIGN TO "ACCTIN"
               ORGANIZATION IS SEQUENTIAL
               FILE STATUS IS WS-ACCT-STATUS.
           SELECT INT-FILE ASSIGN TO "INTOUT"
               ORGANIZATION IS SEQUENTIAL
               FILE STATUS IS WS-INT-STATUS.
       DATA DIVISION.
       FILE SECTION.
       FD  ACCT-FILE
           RECORD CONTAINS 24 CHARACTERS.
           COPY ACCTREC.
       FD  INT-FILE
           RECORD CONTAINS 30 CHARACTERS.
           COPY INTREC.
       WORKING-STORAGE SECTION.
       01  WS-ACCT-STATUS          PIC X(2).
       01  WS-INT-STATUS           PIC X(2).
       01  WS-EOF                  PIC X VALUE 'N'.
           88  END-OF-ACCOUNTS         VALUE 'Y'.
       01  WS-RATE-BP              PIC 9(5).
       01  WS-COUNT                PIC 9(7) VALUE ZERO.
      * TIER AND FEE THRESHOLDS
       01  WS-TIER-LIMIT           PIC S9(9)V99 COMP-3
                                   VALUE 100000.00.
       01  WS-TIER-BONUS-BP        PIC 9(3) VALUE 25.
       01  WS-OVERDRAWN-LIMIT      PIC S9(9)V99 COMP-3
                                   VALUE -5000.00.
       01  WS-FEE-LIMIT            PIC S9(9)V99 COMP-3
                                   VALUE 1000.00.
       01  WS-BUSINESS-FEE         PIC S9(5)V99 COMP-3 VALUE 2.50.
       01  WS-TAX-RATE             PIC V99 VALUE .20.
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT ACCT-FILE
           IF WS-ACCT-STATUS NOT = '00'
               DISPLAY 'INTCALC: CANNOT OPEN ACCTIN ' WS-ACCT-STATUS
               MOVE 8 TO RETURN-CODE
               STOP RUN
           END-IF
           OPEN OUTPUT INT-FILE
           IF WS-INT-STATUS NOT = '00'
               DISPLAY 'INTCALC: CANNOT OPEN INTOUT ' WS-INT-STATUS
               MOVE 8 TO RETURN-CODE
               STOP RUN
           END-IF
           PERFORM READ-ACCOUNT
           PERFORM PROCESS-ACCOUNT UNTIL END-OF-ACCOUNTS
           CLOSE ACCT-FILE INT-FILE
           DISPLAY 'INTCALC: ' WS-COUNT ' ACCOUNTS'
           STOP RUN.

       READ-ACCOUNT.
           READ ACCT-FILE
               AT END SET END-OF-ACCOUNTS TO TRUE
           END-READ.

       PROCESS-ACCOUNT.
           MOVE ACCT-ID TO INT-ACCT-ID
           MOVE ZERO TO INT-INTEREST INT-TAX INT-FEE
           PERFORM CALC-INTEREST
           PERFORM CALC-FEE
      * NEW BALANCE: EXACT, NO ROUNDING NEEDED (ALL TERMS HAVE 2 DP)
           COMPUTE INT-NEW-BALANCE = ACCT-BALANCE + INT-INTEREST
               - INT-TAX - INT-FEE
           WRITE INT-REC
           ADD 1 TO WS-COUNT
           PERFORM READ-ACCOUNT.

       CALC-INTEREST.
      * NO INTEREST ON A ZERO OR NEGATIVE BALANCE; OVERDRAWN BELOW
      * THE LIMIT IS FLAGGED OD
           IF ACCT-BALANCE NOT > ZERO
               IF ACCT-BALANCE < WS-OVERDRAWN-LIMIT
                   MOVE 'OD' TO INT-STATUS
               ELSE
                   MOVE 'NI' TO INT-STATUS
               END-IF
           ELSE
               MOVE ACCT-RATE-BP TO WS-RATE-BP
      * BALANCES ABOVE THE TIER LIMIT EARN A BONUS RATE
               IF ACCT-BALANCE > WS-TIER-LIMIT
                   ADD WS-TIER-BONUS-BP TO WS-RATE-BP
               END-IF
      * DAILY SIMPLE INTEREST, ROUNDED (HALF AWAY FROM ZERO) TO CENTS
               COMPUTE INT-INTEREST ROUNDED =
                   ACCT-BALANCE * WS-RATE-BP * ACCT-DAYS / 3650000
      * SAVINGS WITHHOLD 20% TAX, TRUNCATED TO CENTS (NO ROUNDED)
               IF ACCT-SAVINGS
                   COMPUTE INT-TAX = INT-INTEREST * WS-TAX-RATE
               END-IF
               MOVE 'OK' TO INT-STATUS
           END-IF.

       CALC-FEE.
      * BUSINESS ACCOUNTS BELOW THE FEE LIMIT PAY A FLAT FEE
           IF ACCT-BUSINESS AND ACCT-BALANCE < WS-FEE-LIMIT
               MOVE WS-BUSINESS-FEE TO INT-FEE
           END-IF.
