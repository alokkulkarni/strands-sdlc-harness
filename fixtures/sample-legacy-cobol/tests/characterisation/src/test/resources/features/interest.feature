# Gherkin from the confirmed rules of .harness/re/rules/register.json (SDD 05 §6, SDD 06 §3): each scenario is tagged
# with the rule it pins, and runs against the legacy program or the target through the batch adapter.
Feature: Daily interest
  The daily interest batch credits interest, withholds tax and charges fees, one output record per account.

  @rule:BR-INT-001
  Scenario Outline: No interest on a zero or negative balance
    Given an account "<id>" of type "C" with balance <balance>, rate 250 basis points and 30 days
    When the interest batch runs
    Then the interest is 0.00
    And the new balance is <balance>
    And the status is "NI"

    Examples:
      | id       | balance  |
      | Z0000001 | 0.00     |
      | N0000001 | -10.00   |
      | N0000002 | -5000.00 |

  @rule:BR-INT-005
  Scenario: An account overdrawn beyond the limit is flagged
    Given an account "O0000001" of type "C" with balance -5000.01, rate 250 basis points and 30 days
    When the interest batch runs
    Then the interest is 0.00
    And the status is "OD"

  @rule:BR-INT-002
  Scenario Outline: Daily simple interest is rounded half away from zero to cents
    Given an account "<id>" of type "C" with balance <balance>, rate <rate> basis points and <days> days
    When the interest batch runs
    Then the interest is <interest>
    And the status is "OK"

    Examples:
      | id       | balance | rate | days | interest |
      | R0000001 | 1234.56 | 250  | 30   | 2.54     |
      | R0000002 | 36.50   | 100  | 5    | 0.01     |
      | R0000003 | 36.49   | 100  | 5    | 0.00     |
      | R0000004 | 0.01    | 9999 | 999  | 0.03     |

  @rule:BR-INT-003
  Scenario: Savings accounts withhold 20% tax, truncated to cents
    Given an account "S0000001" of type "S" with balance 1234.56, rate 250 basis points and 30 days
    When the interest batch runs
    Then the interest is 2.54
    And the tax is 0.50
    And the new balance is 1236.60

  @rule:BR-INT-004
  Scenario Outline: Balances above 100,000.00 earn 25 basis points more
    Given an account "<id>" of type "C" with balance <balance>, rate 200 basis points and 30 days
    When the interest batch runs
    Then the interest is <interest>

    Examples:
      | id       | balance   | interest |
      | T0000001 | 100000.00 | 164.38   |
      | T0000002 | 100000.01 | 184.93   |

  @rule:BR-INT-006
  Scenario Outline: Business accounts below 1,000.00 pay a flat fee
    Given an account "<id>" of type "<type>" with balance <balance>, rate 100 basis points and 30 days
    When the interest batch runs
    Then the fee is <fee>

    Examples:
      | id       | type | balance | fee  |
      | B0000001 | B    | 999.99  | 2.50 |
      | B0000002 | B    | 1000.00 | 0.00 |
      | C0000001 | C    | 999.99  | 0.00 |

  @rule:BR-INT-007
  Scenario: The new balance is the balance plus interest, less tax and fee
    Given an account "B0000003" of type "B" with balance 500.00, rate 100 basis points and 30 days
    When the interest batch runs
    Then the interest is 0.41
    And the tax is 0.00
    And the fee is 2.50
    And the new balance is 497.91

  @rule:BR-INT-008
  Scenario: A result too large for its field keeps only its low-order digits
    Given an account "M0000002" of type "S" with balance 999999999.99, rate 9999 basis points and 366 days
    When the interest batch runs
    Then the interest is 5146301.36
    And the tax is 1029260.27
    And the new balance is 4117041.08
    And the status is "OK"
