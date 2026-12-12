import { defineConfig } from "vitest/config";

// Carried from sdlc-harness without a gate; the owner gated it at 85% here, as code-intel is (M03, #12).
export default defineConfig({
  test: {
    // The run and each test file work in temp roots of their own, removed when they end (tools/test/tmp-root.mjs).
    globalSetup: ["../../tools/test/vitest-global-tmp-root.mjs"],
    setupFiles: ["../../tools/test/vitest-tmp-root.mjs"],
    coverage: {
      provider: "v8",
      include: ["src/**"],
      reporter: ["text", "json-summary"],
      thresholds: { lines: 85, branches: 85, functions: 85, statements: 85 },
    },
  },
});
