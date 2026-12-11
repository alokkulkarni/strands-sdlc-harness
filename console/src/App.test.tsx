import { renderToString } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { App } from "./App";

describe("App", () => {
  it("renders the console shell with the product name", () => {
    const html = renderToString(<App />);
    expect(html).toContain("<main");
    expect(html).toContain("strands-sdlc-harness");
  });
});
