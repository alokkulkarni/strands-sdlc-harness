package com.acme.shop;

public class OrderEvents {
  static final String PLACED = "orders.placed";
  private final KafkaTemplate<String, String> kafka;
  private final JmsTemplate jms;
  private final RabbitTemplate rabbit;
  private final StreamBridge bridge;

  public void placed(String id) {
    kafka.send(PLACED, id);
    kafka.send("orders.audit", id);
    kafka.send(Topics.SHIPPED, id);
    jms.convertAndSend("invoices", id);
    rabbit.convertAndSend("emails", id);
    rabbit.convertAndSend("shop.exchange", "orders.key", id);
    rabbit.convertAndSend("", "sms", id);
    bridge.send("orders-out-0", id);
  }

  @KafkaListener(topics = {PLACED, "orders.retry"}, groupId = "shop")
  public void onPlaced(String id) {}

  @KafkaListener(topics = "${shop.topic}")
  public void onConfigured(String id) {}

  @JmsListener(destination = "invoices")
  public void onInvoice(String id) {}

  @RabbitListener(queues = "emails")
  public void onEmail(String id) {}
}
