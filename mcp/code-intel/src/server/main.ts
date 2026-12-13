// The harness-code-intel-mcp command line (bin.ts): options, then stdio (default) or streamable HTTP.
//   --http  --host <addr>  --port <n>  --allowed-hosts <h:p,…>  --root <dir>  --token-env <NAME>
import type { Readable, Writable } from "node:stream";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { startHttp, type HttpServer } from "./http.js";
import { createServer } from "./index.js";

export interface MainOptions {
  http: boolean;
  host?: string;
  port?: number;
  allowedHosts?: string[];
  root: string;
  tokenEnv: string;
}

/** Parses the options; throws on an unknown option or a missing value. */
export function parseArgs(args: readonly string[], cwd: string): MainOptions {
  const o: MainOptions = { http: false, root: cwd, tokenEnv: "HARNESS_CODE_INTEL_TOKEN" };
  for (let i = 0; i < args.length; i++) {
    const a = args[i] as string;
    const value = (): string => {
      const v = args[++i];
      if (v === undefined) throw new Error(`${a} needs a value`);
      return v;
    };
    if (a === "--http") o.http = true;
    else if (a === "--host") o.host = value();
    else if (a === "--port") {
      const port = Number(value());
      if (!Number.isInteger(port) || port < 0 || port > 65535)
        throw new Error(`--port must be 0–65535`);
      o.port = port;
    } else if (a === "--allowed-hosts") o.allowedHosts = value().split(",").filter(Boolean);
    else if (a === "--root") o.root = value();
    else if (a === "--token-env") o.tokenEnv = value();
    else throw new Error(`unknown option ${a}`);
  }
  return o;
}

/** Starts the server; resolves to the HTTP server (HTTP) or undefined (stdio, which runs until stdin closes). */
export async function main(
  args: readonly string[],
  env: Record<string, string | undefined>,
  cwd: string,
  log: (line: string) => void,
  io: { stdin: Readable; stdout: Writable } = { stdin: process.stdin, stdout: process.stdout },
): Promise<HttpServer | undefined> {
  const o = parseArgs(args, cwd);
  if (!o.http) {
    await createServer({ root: o.root }).connect(new StdioServerTransport(io.stdin, io.stdout));
    return undefined;
  }
  const token = env[o.tokenEnv] || undefined;
  const s = await startHttp({
    root: o.root,
    ...(o.host ? { host: o.host } : {}),
    ...(o.port !== undefined ? { port: o.port } : {}),
    ...(o.allowedHosts ? { allowedHosts: o.allowedHosts } : {}),
    ...(token ? { token } : {}),
  });
  log(`harness-code-intel-mcp: serving http://${s.host}:${s.port}/mcp (read-only)`);
  return s;
}
