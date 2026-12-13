package com.acme.shop;

public interface OrderRepository extends JpaRepository<Order, Long> {}

interface CustomerRepository extends CrudRepository<CustomerAccount, Long> {}

interface ReportRepository extends JpaRepository<Report, Long> {}
