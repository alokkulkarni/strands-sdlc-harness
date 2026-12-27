---
name: stack-react
description: React with TypeScript as the harness builds it — function components and hooks, data fetching against the contract, every UI state, accessible markup and design tokens, Vitest and Testing Library unit tests, the pnpm commands a build node runs (test, typecheck, lint, e2e) and the reports it attaches. Use as the react-engineer, or as web-qa on a React app.
paths:
  - "**/*.tsx"
  - "**/*.jsx"
  - "**/vite.config.*"
  - "**/next.config.*"
  - "**/tsconfig*.json"
  - "**/package.json"
---

# React and TypeScript

Follow the repository first (its router, state and data libraries); these are the defaults when it is
silent.

## Components

- Function components and hooks; TypeScript `strict`; props typed inline or with an interface; no `any`.
- Keep data access in a typed client module (`api.ts`) that mirrors the contract: one function per
  operation, throwing a typed error with the HTTP status. Components call it; they never build URLs.
- Model each screen's states explicitly (a discriminated union: loading, empty, error, loaded, saving)
  and render every state the design names.
- Effects clean up (ignore late responses after unmount); no fetch in render.
- No environment-specific URLs or secrets in source; relative `/api` paths and the dev proxy.

## Accessibility (see `wcag-review`)

- Semantic elements first: `button`, `form`, `label` + `input` (`htmlFor`/`id`), headings in order,
  landmarks (`main`, `section` with `aria-labelledby`).
- Errors in text, tied to the field (`aria-describedby`, `aria-invalid="true"`); success and progress in a
  status region (`role="status"`); keyboard works everywhere with a visible focus.
- Colours and spacing from the design tokens or the existing CSS custom properties; text contrast at
  least 4.5:1.

## Tests

- Vitest + Testing Library: query by role, label and text (`getByRole("button", { name: "Save
  nickname" })`), `userEvent` for input, `findBy…` for async; stub `fetch` per test with
  `vi.stubGlobal` and restore it.
- Name tests with requirement and criterion: `it("REQ-ACC-011 AC-3 shows the error and keeps the input")`.
- End-to-end and axe tests are web-qa's (`playwright-e2e`); run them before you commit.

## Commands

Run from the repository root; for an app in its own directory, give pnpm the directory: `pnpm -C web test`.

| Step | Command |
|---|---|
| Install from the lock file | `pnpm install --frozen-lockfile` |
| One test file / all unit tests | `pnpm test src/AccountPage.test.tsx` / `pnpm test` |
| Type check, lint | `pnpm typecheck`, `pnpm lint` |
| End-to-end and accessibility | `pnpm e2e` (Playwright; browsers from `PLAYWRIGHT_BROWSERS_PATH`) |

Done means all four are clean; never silence a lint rule or a type error to get there.

## Container image

When the frozen spec's `delivery:` line names the web app's directory, the build node writes its `Dockerfile` and
`.dockerignore` there. A shape to start from (the tags are examples: pin current patches):

```dockerfile
FROM node:22.12.0-alpine3.20 AS build
WORKDIR /src
COPY package.json pnpm-lock.yaml ./
RUN corepack enable && pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM nginxinc/nginx-unprivileged:1.27.3-alpine
COPY --from=build /src/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=12 CMD wget -q --spider http://localhost:8080/ || exit 1
```

The unprivileged image runs as its non-root user (uid 101) on port 8080; `USER 101` says so in the file. With npm, copy `package-lock.json` and run `npm ci`. The
`.dockerignore` leaves out `.env*`, `.harness/`, `node_modules/` and `dist/` (at the repository root also `docs/`).
The delivery node's check builds and starts it (in the delivery sandbox, not in this runtime yet); the coder has no
`docker` command.

## Test reports

```bash
pnpm test --reporter=default --reporter=junit --outputFile.junit=test-results/unit-junit.xml
```

Attaching the reports (`test-results/unit-junit.xml`) under your node is not in this runtime yet: name them in your
final report (contract item 10).
