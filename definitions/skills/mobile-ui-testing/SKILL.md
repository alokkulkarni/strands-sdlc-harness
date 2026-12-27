---
name: mobile-ui-testing
description: Mobile UI tests from acceptance criteria — XCUITest on iOS, Compose UI and Espresso on Android, Flutter widget and integration tests, Detox and Maestro flows for React Native, accessibility checks, which executor each needs, and the reports mobile-qa attaches. Use as mobile-qa, or when a mobile engineer runs the UI suite.
paths:
  - "**/*UITests/**"
  - "**/androidTest/**"
  - "**/integration_test/**"
  - "**/e2e/**"
  - "**/.maestro/**"
  - "**/*.test.tsx"
  - "**/*_test.dart"
---

# Mobile UI testing

Pick the lowest level that proves the criterion: a unit or widget/component test for logic and
rendering, a UI flow only for what crosses screens or the platform.

| Platform | Component level | Flow level | Runs on |
|---|---|---|---|
| iOS | XCTest with view models | XCUITest (`app.buttons["Save nickname"]`) | macOS executor, simulator |
| Android | Compose tests (`createComposeRule`) | Espresso / Compose on an emulator, or Gradle managed devices | runner-mobile (KVM) |
| Flutter | `flutter_test` widget tests | `integration_test` on a device or emulator | anywhere / runner-mobile, macOS for iOS |
| React Native | Jest + React Native Testing Library | Detox or Maestro (`.maestro/*.yaml`) | anywhere / runner-mobile, macOS |

## Writing them

- Find elements by accessibility label, role or visible text, as a screen reader would (the label is
  also the WCAG check): `find.bySemanticsLabel`, `onNodeWithContentDescription`, `getByRole`.
- One criterion per test, named with it: `REQ-ACC-012 AC-3 a blank nickname is not sent`.
- Fake the data layer (repository interfaces, mocked HTTP) with fixed data; no network, no sleeps (use
  `pumpAndSettle`, `waitFor`, idling resources).
- Red first: run the new tests, see them fail on assertions or a stub's error, never on compile errors. So
  they compile, write failing stubs only of the screens and types they name, inside your node's outputs, never
  in the test sources: every body fails (Kotlin `throw UnsupportedOperationException("not implemented")`,
  Swift `fatalError("not implemented")` with `swift test --parallel`, Dart `throw UnimplementedError()`, TS
  `throw new Error("not implemented")`), no logic and no return value a test could pass on; the coder's build
  node replaces them. Commit `test(…)`; the worker adds the node's `Harness-Node` line.

## Accessibility (NFR-009, `wcag-review`)

Assert labels exist for every actionable element, targets are at least 44×44 pt (iOS) or 48×48 dp
(Android, Flutter), and text scales: Flutter `meetsGuideline(androidTapTargetGuideline)` and
`labeledTapTargetGuideline`; Espresso `AccessibilityChecks.enable()`; XCUITest
`performAccessibilityAudit()` (iOS 17+).

## Commands and reports

| Stack | Run | Report to attach |
|---|---|---|
| Flutter | `flutter test` | JUnit from the repo's converter |
| Android | `./gradlew test`, `./gradlew connectedDebugAndroidTest` (`-p android` for an app in its own directory) | `build/test-results/**/TEST-*.xml`, `build/outputs/androidTest-results/**.xml` |
| iOS | `xcodebuild test …` / `swift test --xunit-output r.xml` | the JUnit export / `r.xml` |
| React Native | `npx jest`, `maestro test .maestro/` | `junit.xml` (jest-junit), `maestro test --format junit` |

Attaching the reports under your node is not in this runtime yet: name them in your final report (contract item 10).
