// Your server's tools (SDD 13 §7). The example wraps a small "items" service: two read tools and one write tool.
// Each tool: a short factual description, a closed input schema with bounds, risk `read` or `write`, a structured
// and bounded result, upstream content wrapped with untrusted(). Write tools take a requestId (idempotent).
import { paginate, ToolError, untrusted, type ServerInfo, type ToolDef } from "./mcp.js";
import type { Upstream } from "./upstream.js";

export const SERVER_INFO: ServerInfo = { name: "mcp-example", version: "0.1.0" };

const ID = { type: "string", pattern: "^[A-Za-z0-9-]{1,40}$" };

export function tools(upstream: Upstream): ToolDef[] {
  return [
    {
      name: "get_item",
      description: "Return one item by its ID: title, state and notes.",
      risk: "read",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["id"],
        properties: { id: ID },
      },
      handler: async (input) => {
        const item = await upstream.getItem(input.id as string);
        if (!item) throw new ToolError(`no item ${String(input.id)}`);
        return untrusted("the items service", item);
      },
    },
    {
      name: "list_items",
      description: "List items, one page at a time.",
      risk: "read",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        properties: {
          cursor: { type: "string", maxLength: 9 },
          limit: { type: "integer", minimum: 1, maximum: 50 },
        },
      },
      handler: async (input) => {
        const page = paginate(await upstream.listItems(), input.cursor, input.limit);
        return { ...page, items: untrusted("the items service", page.items) };
      },
    },
    {
      name: "propose_item_change",
      description: "Propose a new state for an item. Idempotent by requestId.",
      risk: "write",
      inputSchema: {
        type: "object",
        additionalProperties: false,
        required: ["id", "state", "requestId"],
        properties: {
          id: ID,
          state: { enum: ["open", "in-review", "done"] },
          requestId: { type: "string", pattern: "^[A-Za-z0-9-]{8,64}$" },
        },
      },
      handler: async (input, ctx) => {
        if (!ctx.identity) throw new ToolError("a write needs an acting identity from the gateway");
        if (!(await upstream.getItem(input.id as string)))
          throw new ToolError(`no item ${String(input.id)}`);
        return upstream.proposeChange(
          input.id as string,
          input.state as string,
          input.requestId as string,
          ctx.identity,
        );
      },
    },
  ];
}
