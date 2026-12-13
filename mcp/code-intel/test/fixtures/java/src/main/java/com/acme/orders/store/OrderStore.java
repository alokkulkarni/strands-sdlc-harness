package com.acme.orders.store;

public class OrderStore extends BaseStore implements Store {
  public String find(long id) {
    if (id < 0 || id > 999) {
      return null;
    }
    return jdbc.query("SELECT item FROM orders o JOIN customers c ON o.customer_id = c.id WHERE o.id = ?", id);
  }

  public void save(String item) {
    jdbc.update("INSERT INTO orders (item) VALUES (?)", item);
    audit();
  }

  private void audit() {}
}
