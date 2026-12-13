const TOPIC = "web.clicks";

export async function publish(producer: any, channel: any, consumer: any, topic: string) {
  await producer.send({ topic: TOPIC, messages: [{ value: "x" }] });
  await producer.send({ topic, messages: [] });
  await consumer.subscribe({ topics: ["web.views", `web.${topic}`] });
  channel.sendToQueue("thumbnails", Buffer.from("x"));
  await channel.consume("thumbnails", () => {});
  channel.publish("web.exchange", "key", Buffer.from("x"));
}
