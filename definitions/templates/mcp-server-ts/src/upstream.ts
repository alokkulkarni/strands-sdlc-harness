// The upstream system this server wraps. Replace it with your API's client. Rules (skill mcp-server-authoring):
// credentials come from the environment (the gateway or a secret store sets them), never from tool input; every call
// has a timeout; a 401/403 fails closed with a short reason; nothing the upstream returns is trusted.
import { ToolError } from "./mcp.js";

export interface Item {
  id: string;
  title: string;
  state: string;
  notes: string;
}

export interface Upstream {
  getItem(id: string): Promise<Item | undefined>;
  listItems(): Promise<Item[]>;
  /** Records a proposed change; the same `requestId` twice is one proposal. */
  proposeChange(
    id: string,
    state: string,
    requestId: string,
    actor: string,
  ): Promise<{ status: "proposed" | "duplicate" }>;
}

/** Recorded upstream data (tests, and the contract the real client must keep). */
export function fixtureUpstream(
  items: readonly Item[],
): Upstream & { proposals: Map<string, unknown> } {
  const proposals = new Map<string, unknown>();
  return {
    proposals,
    getItem: async (id) => items.find((i) => i.id === id),
    listItems: async () => [...items],
    proposeChange: async (id, state, requestId, actor) => {
      if (proposals.has(requestId)) return { status: "duplicate" };
      proposals.set(requestId, { id, state, actor });
      return { status: "proposed" };
    },
  };
}

/** A fetch-based client: `baseUrl` and `token` from the environment. */
export function httpUpstream(
  baseUrl: string,
  token: string | undefined,
  send: typeof fetch = fetch,
): Upstream {
  const call = async (path: string, init: RequestInit = {}): Promise<unknown> => {
    if (!token) throw new ToolError("the server has no upstream credentials configured");
    const res = await send(`${baseUrl.replace(/\/+$/, "")}${path}`, {
      ...init,
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      signal: AbortSignal.timeout(10_000),
    });
    if (res.status === 401 || res.status === 403)
      throw new ToolError("the upstream refused the credentials");
    if (res.status === 404) return undefined;
    if (!res.ok) throw new ToolError(`the upstream answered ${res.status}`);
    return res.json();
  };
  return {
    getItem: async (id) => (await call(`/items/${encodeURIComponent(id)}`)) as Item | undefined,
    listItems: async () => ((await call("/items")) as Item[] | undefined) ?? [],
    proposeChange: async (id, state, requestId, actor) =>
      (await call(`/items/${encodeURIComponent(id)}/proposals`, {
        method: "POST",
        body: JSON.stringify({ state, requestId, actor }),
      })) as { status: "proposed" | "duplicate" },
  };
}
