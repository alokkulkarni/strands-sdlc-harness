import express from "express";
import { findOrder } from "./orders";

const app = express();

app.get("/orders/:id", async (req, res) => {
  res.json(await findOrder(req.params.id));
});
