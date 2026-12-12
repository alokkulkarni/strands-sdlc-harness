#!/usr/bin/env node
// harness-code-intel-mcp (the registry's command): the code-intel MCP server for the repository in the current
// directory; see server/main.ts for the options.
import { main } from "./server/main.js";

try {
  const http = await main(process.argv.slice(2), process.env, process.cwd(), (line) =>
    console.error(line),
  );
  // docker stop: close the listener and exit at once instead of waiting to be killed.
  process.once(
    "SIGTERM",
    () => void (http ? http.close() : Promise.resolve()).then(() => process.exit(0)),
  );
} catch (err) {
  console.error(`harness-code-intel-mcp: ${(err as Error).message}`);
  process.exit(2);
}
