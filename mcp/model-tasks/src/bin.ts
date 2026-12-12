#!/usr/bin/env node
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { configFromEnv, createServer } from "./index.js";

let config;
try {
  config = configFromEnv(process.env, process.cwd());
} catch (err) {
  console.error(`harness-model-tasks-mcp: ${(err as Error).message}`);
  process.exit(2);
}
await createServer(config).connect(new StdioServerTransport());
