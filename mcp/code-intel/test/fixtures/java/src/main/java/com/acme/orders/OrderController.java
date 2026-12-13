package com.acme.orders;

import com.acme.orders.store.OrderStore;
import org.springframework.web.bind.annotation.GetMapping;

@RestController
@RequestMapping("/orders")
public class OrderController {
  private final OrderStore store;

  public OrderController(OrderStore store) {
    this.store = store;
  }

  @GetMapping("/{id}")
  public String get(long id) {
    return store.find(id);
  }

  @PostMapping
  public void create(String item) {
    store.save(item);
  }
}
