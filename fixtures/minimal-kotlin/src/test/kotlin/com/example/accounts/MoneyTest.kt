package com.example.accounts

import java.math.BigDecimal
import kotlin.test.Test
import kotlin.test.assertEquals

class MoneyTest {
    @Test
    fun `REQ-ACC-001 AC-1 formats two decimals`() {
        assertEquals("GBP 1250.50", Money.format(BigDecimal("1250.5"), "GBP"))
    }

    @Test
    fun `REQ-ACC-001 AC-2 rounds half up`() {
        assertEquals("GBP 0.13", Money.format(BigDecimal("0.125"), "GBP"))
    }
}
