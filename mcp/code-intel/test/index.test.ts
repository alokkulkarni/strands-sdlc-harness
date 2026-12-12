import { describe, expect, it } from "vitest";
import { PACKAGE_NAME } from "../src/index.js";

describe("@sdlc-harness/code-intel-mcp", () => {
  it("exports its package name", () => {
    expect(PACKAGE_NAME).toBe("@sdlc-harness/code-intel-mcp");
  });
});
