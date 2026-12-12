import { defineConfig } from "vitest/config";

// Coverage targets 85% here but does not gate (SDD 11 §1); gated packages set thresholds.
export default defineConfig({
  test: {
    // The run and each test file work in temp roots of their own, removed when they end (tools/test/tmp-root.mjs).
    globalSetup: ["../../tools/test/vitest-global-tmp-root.mjs"],
    setupFiles: ["../../tools/test/vitest-tmp-root.mjs"],
    coverage: {
      provider: "v8",
      include: ["src/**"],
      reporter: ["text", "json-summary"],
    },
  },
});
