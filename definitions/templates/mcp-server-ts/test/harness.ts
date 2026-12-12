// The template's contract-test harness (SDD 13 §7): an MCP SDK client connected in memory to a server, so contract
// tests exercise the real protocol (list, call, errors) without a network. Keep this file as the template ships it.
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import type { Server } from "@modelcontextprotocol/sdk/server/index.js";

export interface Connected {
  client: Client;
  /** Calls a tool; returns the parsed JSON result, or the error text with `error: true`. */
  call(
    name: string,
    args?: Record<string, unknown>,
  ): Promise<{ error: boolean; value: any; text: string }>;
  close(): Promise<void>;
}

export async function connect(server: Server): Promise<Connected> {
  const [a, b] = InMemoryTransport.createLinkedPair();
  const client = new Client({ name: "contract-test", version: "0.0.0" });
  await Promise.all([server.connect(a), client.connect(b)]);
  return {
    client,
    async call(name, args = {}) {
      const r = (await client.callTool({ name, arguments: args })) as {
        isError?: boolean;
        content: { type: string; text: string }[];
      };
      const text = r.content.map((c) => c.text).join("");
      let value: unknown = text;
      try {
        value = JSON.parse(text);
      } catch {
        // an error message is plain text
      }
      return { error: r.isError === true, value, text };
    },
    close: async () => {
      await client.close();
      await server.close();
    },
  };
}
