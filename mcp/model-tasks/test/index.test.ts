import { describe, expect, it } from "vitest";
import { PACKAGE_NAME } from "../src/index.js";

describe("@sdlc-harness/model-tasks-mcp", () => {
  it("exports its package name", () => {
    expect(PACKAGE_NAME).toBe("@sdlc-harness/model-tasks-mcp");
  });
});
