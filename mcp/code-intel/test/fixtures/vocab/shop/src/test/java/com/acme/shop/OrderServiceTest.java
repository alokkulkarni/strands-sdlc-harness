package com.acme.shop;

class OrderServiceTest {
  @Test
  void addsTotals() {
    new OrderService().total(1, 2);
  }

  @ParameterizedTest
  void addsMany() {}

  void helper() {}
}
