import { defineConfig } from "vitest/config";

// Gated package (M11; REQ-QA-001's 85%, as for core, generator, cli and hooks-runtime).
export default defineConfig({
  test: {
    // The run and each test file work in temp roots of their own, removed when they end (tools/test/tmp-root.mjs).
    globalSetup: ["../../tools/test/vitest-global-tmp-root.mjs"],
    setupFiles: ["../../tools/test/vitest-tmp-root.mjs"],
    // Extraction tests copy fixtures and build scratch git repos; 5 s is too tight on a loaded machine.
    testTimeout: 30_000,
    coverage: {
      provider: "v8",
      include: ["src/**"],
      reporter: ["text", "json-summary"],
      thresholds: { lines: 85, branches: 85, functions: 85, statements: 85 },
    },
  },
});
