package com.acme.orders.store;

public abstract class BaseStore {
  protected Jdbc jdbc;
}

interface Store {
  String find(long id);
}
