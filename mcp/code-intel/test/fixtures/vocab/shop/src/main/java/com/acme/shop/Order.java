package com.acme.shop;

@Entity
@Table(name = "shop_orders")
public class Order {
  @Id
  private Long id;

  @Column(name = "item_name")
  private String item;

  @ManyToOne
  @JoinColumn(name = "customer_id")
  private CustomerAccount customer;

  @ManyToMany
  @JoinTable(name = "order_tags")
  private Set<Tag> tags;

  @Transient
  private String note;

  private int unmapped;
}
