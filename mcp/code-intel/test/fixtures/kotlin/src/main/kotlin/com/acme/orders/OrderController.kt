package com.acme.orders

import com.acme.orders.store.OrderStore

@RestController
@RequestMapping("/orders")
class OrderController(private val store: OrderStore) {
    @GetMapping("/{id}")
    fun get(id: Long): String = store.find(id)
}
