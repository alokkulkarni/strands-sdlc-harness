import { BaseClient, db } from "./db.js";

export async function findOrder(id: string) {
  return db.query(`SELECT item FROM orders WHERE id = ${id}`);
}

export class OrderClient extends BaseClient {
  load(id: string) {
    return fetch(`/api/orders/${id}`, { method: "GET" });
  }

  reload(id: string) {
    return this.load(id);
  }
}
