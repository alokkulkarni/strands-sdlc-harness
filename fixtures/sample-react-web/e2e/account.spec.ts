import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const account = { id: 1, owner: "Ada Lovelace", balance: 1250.5, currency: "GBP" };

test.beforeEach(async ({ page }) => {
  await page.route("**/api/accounts/1", (route) => route.fulfill({ json: account }));
});

test("REQ-ACC-002 AC-1 the account page shows the owner and balance", async ({ page }) => {
  await page.goto("/?account=1");
  await expect(page.getByRole("heading", { name: "Ada Lovelace" })).toBeVisible();
  await expect(page.getByText("£1,250.50")).toBeVisible();
});

test("NFR-009 the account page has no WCAG 2.2 AA violations (axe)", async ({ page }) => {
  await page.goto("/?account=1");
  await expect(page.getByRole("heading", { name: "Ada Lovelace" })).toBeVisible();
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
});
