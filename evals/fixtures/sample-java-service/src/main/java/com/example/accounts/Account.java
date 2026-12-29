package com.example.accounts;

import java.math.BigDecimal;

/** An account as the API returns it. */
public record Account(long id, String owner, BigDecimal balance, String currency) {}
