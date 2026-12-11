import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Gated package (REQ-QA-001): at least 85% line and branch coverage. It also runs the mcp-server-ts template's own
// tests (definitions/templates/mcp-server-ts/test), which resolve the MCP SDK and Ajv from this package: the template
// has no install of its own in the harness repository (SDD 13 §7, M15).
const here = dirname(fileURLToPath(import.meta.url));
const sdk = join(here, "node_modules/@modelcontextprotocol/sdk/dist/esm");
export default defineConfig({
  resolve: {
    alias: [
      { find: /^@modelcontextprotocol\/sdk\/(.*)$/, replacement: `${sdk}/$1` },
      { find: /^ajv$/, replacement: join(here, "node_modules/ajv/dist/ajv.js") },
    ],
  },
  test: {
    // The run and each test file work in temp roots of their own, removed when they end (tools/test/tmp-root.mjs).
    globalSetup: ["../../tools/test/vitest-global-tmp-root.mjs"],
    setupFiles: ["../../tools/test/vitest-tmp-root.mjs"],
    include: ["test/**/*.test.ts", "../../definitions/templates/mcp-server-ts/test/**/*.test.ts"],
    coverage: {
      provider: "v8",
      allowExternal: true,
      // the template's sources are measured where its tests run them; src/template/ is a byte-identical copy
      // (test/template-sync.test.ts)
      include: ["src/**", "../../definitions/templates/mcp-server-ts/src/**"],
      exclude: ["src/bin.ts", "src/template/**", "**/bin.ts"],
      reporter: ["text", "json-summary"],
      thresholds: { lines: 85, branches: 85, functions: 85, statements: 85 },
    },
  },
});
