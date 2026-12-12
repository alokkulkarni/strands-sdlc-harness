// Contract tests (SDD 13 §7 step 2): the MCP SDK client against the server over recorded upstream fixtures. Write
// these first, see them fail, then implement the tools.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { createMcpServer, LIMITS, snapshot } from "../src/mcp.js";
import { SERVER_INFO, tools } from "../src/tools.js";
import { fixtureUpstream, type Item } from "../src/upstream.js";
import { connect, type Connected } from "./harness.js";

const items = (
  JSON.parse(readFileSync(join(import.meta.dirname, "fixtures/upstream.json"), "utf8")) as {
    items: Item[];
  }
).items;
let c: Connected | undefined;
afterEach(async () => {
  await c?.close();
  c = undefined;
});
const open = async (identity?: string) => {
  const upstream = fixtureUpstream(items);
  c = await connect(
    createMcpServer(SERVER_INFO, tools(upstream), {
      attribution: {},
      ...(identity ? { identity } : {}),
    }),
  );
  return { c, upstream };
};

describe("contract", () => {
  it("lists exactly the snapshot's tools, read tools marked read-only", async () => {
    const { c } = await open();
    const listed = (await c.client.listTools()).tools;
    expect(listed.map((t) => t.name)).toEqual(["get_item", "list_items", "propose_item_change"]);
    expect(listed.find((t) => t.name === "get_item")?.annotations?.readOnlyHint).toBe(true);
    expect(listed.find((t) => t.name === "propose_item_change")?.annotations?.readOnlyHint).toBe(
      false,
    );
    const snap = snapshot(SERVER_INFO, tools(fixtureUpstream(items)), "2026-11-01");
    expect(snap.tools.map((t) => t.name)).toEqual(listed.map((t) => t.name));
  });

  it("get_item returns the recorded item, marked as upstream data", async () => {
    const { c } = await open();
    const r = await c.call("get_item", { id: "ITM-1" });
    expect(r.error).toBe(false);
    expect(r.value).toMatchObject({ untrusted: true, data: { id: "ITM-1", state: "open" } });
  });

  it("list_items pages through the items with a cursor", async () => {
    const { c } = await open();
    const first = await c.call("list_items", { limit: 2 });
    expect(first.value.items.data).toHaveLength(2);
    expect(first.value.nextCursor).toBe("2");
    const second = await c.call("list_items", { limit: 2, cursor: first.value.nextCursor });
    expect(second.value.items.data.map((i: Item) => i.id)).toEqual(["ITM-3"]);
    expect(second.value.nextCursor).toBeUndefined();
    expect((await c.call("list_items", { cursor: "x" })).error).toBe(true);
  });

  it("propose_item_change is idempotent by requestId and records the acting identity", async () => {
    const { c, upstream } = await open("@dev");
    const args = { id: "ITM-2", state: "done", requestId: "req-00000001" };
    expect((await c.call("propose_item_change", args)).value).toEqual({ status: "proposed" });
    expect((await c.call("propose_item_change", args)).value).toEqual({ status: "duplicate" });
    expect(upstream.proposals.get("req-00000001")).toEqual({
      id: "ITM-2",
      state: "done",
      actor: "@dev",
    });
  });

  it("refuses unknown tools, unknown parameters and out-of-range input", async () => {
    const { c } = await open();
    expect((await c.call("delete_item", { id: "ITM-1" })).error).toBe(true);
    expect((await c.call("get_item", { id: "ITM-1", extra: 1 })).error).toBe(true);
    expect((await c.call("get_item", { id: "../etc" })).error).toBe(true);
    expect((await c.call("get_item", { id: "ITM-9" })).text).toBe("no item ITM-9");
  });

  it("keeps descriptions short", () => {
    for (const t of tools(fixtureUpstream(items)))
      expect(t.description.length).toBeLessThan(LIMITS.descriptionChars);
  });
});
