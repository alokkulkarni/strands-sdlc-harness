package com.acme.shop;

@Entity
public class CustomerAccount {
  @Id
  private Long id;

  @Column
  private String displayName;
}
