# sample-react-web

Accounts web app — the harness's React fixture (SDD 11 §3): React 19, TypeScript, Vite; calls
`sample-java-service` (`/api`, proxied to port 8080 in `pnpm dev`).

| Task | Command |
|---|---|
| Unit tests (Vitest, jsdom) | `pnpm test` |
| Type check / lint | `pnpm typecheck` / `pnpm lint` (each prints a `*-CLEAN` line when clean) |
| End-to-end and accessibility (Playwright + axe, API mocked) | `pnpm e2e` |

Seeded feature: [CHG-0001 account nicknames](docs/specs/CHG-0001/requirements.md) (`REQ-ACC-011`).
`seeded/wcag-violation.patch` lowers the balance text's contrast below WCAG 2.2 AA (1.4.3): with it applied, the
axe test fails (NFR-009; `tools/fixtures/check.sh` checks both ways).

Playwright and `@axe-core/playwright` are the fixture's own dev dependencies, pinned in `package.json`; the
runner image provides the browsers (`PLAYWRIGHT_BROWSERS_PATH`).
