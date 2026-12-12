package com.example.accounts

import java.math.BigDecimal
import java.math.RoundingMode

/** An account as the accounts API returns it; money as BigDecimal, never Double. */
data class Account(val id: Long, val owner: String, val balance: BigDecimal, val currency: String)

object Money {
    /** "GBP 1250.50": two decimals, half-up rounding. */
    fun format(amount: BigDecimal, currency: String): String =
        "$currency ${amount.setScale(2, RoundingMode.HALF_UP).toPlainString()}"
}
