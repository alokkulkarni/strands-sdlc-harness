---
name: stack-react-native
description: React Native with TypeScript as the harness builds it — components and hooks, React Navigation, the native-modules policy, accessibility props, Jest and React Native Testing Library, Detox or Maestro flows, the commands a build node runs and the test reports it attaches. Use as the react-native-engineer, or as mobile-qa on a React Native app.
paths:
  - "**/app.json"
  - "**/metro.config.*"
  - "**/babel.config.*"
  - "**/*.tsx"
  - "**/ios/Podfile"
  - "**/android/app/build.gradle"
---

# React Native

Jest tests run anywhere Node runs; Android builds need runner-mobile and iOS builds a macOS executor
(SDD 08 §6). Follow the repository first.

## Code

- Function components and hooks, TypeScript `strict`; screens thin, logic in hooks and plain modules
  that test without rendering.
- Navigation with the library the app uses (React Navigation); typed route params.
- Native modules: none new without an ADR; prefer a maintained community module the app already uses.
  Never edit `ios/` or `android/` generated files by hand.
- Data access in a typed client mirroring the contract; amounts as decimal strings from the API, never
  summed as floats.
- Accessibility: `accessibilityRole`, `accessibilityLabel` and `accessibilityState` on interactive
  elements; touch targets at least 44×44 pt / 48×48 dp; support font scaling.
- No secrets in the bundle; configuration through the app's config module.

## Tests

- Jest with React Native Testing Library: `render`, `screen.getByRole`/`getByText`/`getByLabelText`,
  `fireEvent` or `userEvent`; names carry the criterion: `test("REQ-ACC-020 AC-2 rejects a blank
  nickname")`.
- End-to-end flows are mobile-qa's (Detox or Maestro, `mobile-ui-testing`).

## Commands

| Step | Command |
|---|---|
| One test file / suite | `pnpm test src/nickname.test.ts` / `pnpm test` (or `npx jest …`) |
| Type check, lint | `pnpm typecheck`, `pnpm lint` when the app has it |
| Android / iOS build | `./gradlew -p android assembleDebug` (runner-mobile) / `xcodebuild` (macOS) |

The app's own `android/gradlew` is not granted: with no wrapper at the repository root, stop and report.

## Test reports

When the app has jest-junit, it writes `junit.xml`:

```bash
npx jest --ci --reporters=default --reporters=jest-junit
```

Attaching the reports under your node is not in this runtime yet: name them in your final report (contract item
10).
