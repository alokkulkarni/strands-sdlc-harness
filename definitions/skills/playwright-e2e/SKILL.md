---
name: playwright-e2e
description: Playwright end-to-end and accessibility tests for web apps — role-based locators, web-first assertions, API mocking from the contract, traces on failure, axe-core WCAG 2.2 AA checks per changed page, parallel safety, and the commands and JUnit reports web-qa produces. Use as web-qa, or when a React engineer runs the e2e suite.
paths:
  - "**/playwright.config.*"
  - "**/e2e/**"
  - "**/*.spec.ts"
---

# Playwright end-to-end

## Locators and assertions

- Locate as a user would: `getByRole(role, { name })`, `getByLabel`, `getByText`; a CSS or XPath selector
  only when no accessible name exists (and that is an accessibility finding).
- Web-first assertions only (`await expect(locator).toBeVisible()`, `toHaveText`, `toHaveAttribute`); no
  `waitForTimeout`, no fixed sleeps.
- One behaviour per test, named with the criterion: `test("REQ-ACC-011 AC-3 a 400 shows the error and
  keeps the input", …)`.

## Mocking the API

Until the backend is ready (and in CI always), fulfil requests from the contract with `page.route`:

```ts
await page.route("**/api/accounts/1/nickname", (route) =>
  route.fulfill({ status: 400, contentType: "application/problem+json",
    json: { title: "Bad Request", status: 400, errors: [{ field: "nickname", message: "…" }] } }));
```

Assert the request too (`route.request().postDataJSON()`) when the criterion names what is sent. Cover
every state the design names: loading, empty, error, success.

## Accessibility (NFR-009)

Run axe on every page or state the change touches, after it has rendered, with the WCAG 2.2 AA tags:

```ts
import AxeBuilder from "@axe-core/playwright";
const results = await new AxeBuilder({ page })
  .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
```

A violation fails the test; never exclude a rule or an element to get green — report it (`wcag-review`
says how). Check keyboard operation with `page.keyboard` (Tab order, Enter on the submit button).

## Red, not broken

A red test fails on its assertions. The specs and component tests must still pass the repository's type check
and lint (`pnpm typecheck`, `pnpm lint`): the end-to-end run builds the app first, and a type error in a test
stops the build, so no test runs at all. Add failing stubs only of the types and components the tests need,
inside your node's outputs: every body `throw new Error("not implemented")`, no logic and no return value a test
could pass on, never `any` or `@ts-ignore`. The coder's build node replaces them.

## Parallel safety and stability

Tests are independent (no shared state, each sets up its own mocks), run with `fullyParallel`, and pass
three runs in a row (`npx playwright test --repeat-each=3`). Keep traces on failure
(`trace: "retain-on-failure"`).

## Commands and reports

| Step | Command |
|---|---|
| One spec / all | `pnpm e2e e2e/nickname.spec.ts` / `pnpm e2e` (or `npx playwright test`) |
| JUnit report | the config's `junit` reporter with its `outputFile` (`test-results/e2e-junit.xml`) |

For an app in its own directory, give pnpm the directory (`pnpm -C web e2e`). Attaching the reports under your node
is not in this runtime yet: name them in your final report (contract item 10).
