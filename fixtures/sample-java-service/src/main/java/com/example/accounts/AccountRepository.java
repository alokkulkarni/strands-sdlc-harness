package com.example.accounts;

import java.util.Optional;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class AccountRepository {

  private final JdbcClient jdbc;

  public AccountRepository(JdbcClient jdbc) {
    this.jdbc = jdbc;
  }

  public Optional<Account> findById(long id) {
    return jdbc.sql("SELECT id, owner, balance, currency FROM account WHERE id = :id")
        .param("id", id)
        .query(Account.class)
        .optional();
  }
}
