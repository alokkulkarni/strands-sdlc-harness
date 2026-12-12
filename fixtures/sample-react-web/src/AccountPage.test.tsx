import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccountPage } from "./AccountPage";

const account = { id: 1, owner: "Ada Lovelace", balance: 1250.5, currency: "GBP" };

function mockFetch(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status })),
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("AccountPage", () => {
  it("REQ-ACC-002 AC-1 shows the owner and the balance", async () => {
    mockFetch(200, account);
    render(<AccountPage accountId={1} />);
    expect(await screen.findByRole("heading", { name: "Ada Lovelace" })).toBeInTheDocument();
    expect(screen.getByText("£1,250.50")).toBeInTheDocument();
  });

  it("REQ-ACC-002 AC-2 says when the account cannot be loaded", async () => {
    mockFetch(404, { title: "Not Found" });
    render(<AccountPage accountId={9} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("We could not load this account.");
  });
});
