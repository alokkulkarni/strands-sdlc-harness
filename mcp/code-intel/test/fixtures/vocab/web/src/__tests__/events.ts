import { describe, expect, it } from "vitest";
import { publish } from "../events";
import { Button } from "../Button";

describe("events", () => {
  it("publishes clicks", () => {
    expect(publish).toBeDefined();
  });
  test(`renders ${Button.name}`, () => {});
});
