import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";

// mock-jira-mcp is built from definitions/templates/mcp-server-ts (SDD 13 §7): the template's shared files are kept
// verbatim, so the template is exercised by this package's tests and its own (vitest.config.ts includes them).
const REPO = resolve(import.meta.dirname, "../../..");
const TEMPLATE = join(REPO, "definitions/templates/mcp-server-ts/src");

describe("built from the mcp-server-ts template", () => {
  for (const file of ["mcp.ts", "http.ts", "telemetry.ts"])
    it(`src/template/${file} is the template's, unchanged`, () => {
      expect(readFileSync(join(import.meta.dirname, "../src/template", file), "utf8")).toBe(
        readFileSync(join(TEMPLATE, file), "utf8"),
      );
    });
});
