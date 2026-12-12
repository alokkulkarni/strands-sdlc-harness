import { render, screen } from "@testing-library/react-native";
import { AccountCard } from "./AccountCard";

test("REQ-ACC-001 AC-1 shows the owner and the formatted balance", async () => {
  await render(
    <AccountCard account={{ id: 1, owner: "Ada Lovelace", balance: "1250.5", currency: "GBP" }} />,
  );
  expect(screen.getByRole("header")).toHaveTextContent("Ada Lovelace");
  expect(screen.getByText("GBP 1,250.50")).toBeTruthy();
});
