package com.acme.orders.store

class OrderStore(private val jdbc: Jdbc) {
    fun find(id: Long): String {
        if (id < 0) return ""
        return jdbc.query("SELECT item FROM orders WHERE id = ?", id)
    }

    @Scheduled(cron = "0 0 * * * *")
    fun purge() = jdbc.update("DELETE FROM orders WHERE stale")
}

fun main() = println(OrderStore(Jdbc()).find(1))
