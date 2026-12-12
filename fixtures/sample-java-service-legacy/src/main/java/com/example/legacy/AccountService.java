package com.example.legacy;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import org.springframework.stereotype.Service;

/** Accounts in memory: the fixture's business code. */
@Service
public class AccountService {
  private final Map<Long, Account> accounts = new ConcurrentHashMap<Long, Account>();
  private final AtomicLong ids = new AtomicLong();

  public Account create(Account account) {
    Long id = new Long(ids.incrementAndGet());
    account.setId(id);
    accounts.put(id, account);
    return account;
  }

  public List<Account> list() {
    List<Account> all = new ArrayList<Account>(accounts.values());
    Collections.sort(all, (a, b) -> a.getId().compareTo(b.getId()));
    return Collections.unmodifiableList(all);
  }

  public Account get(long id) {
    Account a = accounts.get(id);
    if (a == null) throw new AccountNotFound(id);
    return a;
  }
}
