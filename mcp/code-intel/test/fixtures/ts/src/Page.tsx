import { OrderClient } from "./orders";

export function Page({ id }: { id: string }) {
  const client: OrderClient = new OrderClient();
  client.load(id);
  return <p>{id}</p>;
}
