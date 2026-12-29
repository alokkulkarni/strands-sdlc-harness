---
name: stack-kotlin-android
description: Kotlin for Android as the harness builds it — Jetpack Compose, coroutines and Flow, Hilt, BigDecimal money, JUnit and Compose UI tests, the Gradle commands a build node runs (in runner-mobile for Android builds; plain Kotlin modules in runner-core) and the test reports it attaches. Use as the kotlin-engineer, or as mobile-qa on an Android app.
paths:
  - "**/*.kt"
  - "**/*.kts"
  - "**/build.gradle"
  - "**/settings.gradle"
  - "**/AndroidManifest.xml"
  - "**/gradle/libs.versions.toml"
---

# Kotlin and Android

Android builds and instrumented tests need the Android SDK and an emulator (`runner-mobile`, SDD 08 §6);
plain Kotlin/JVM modules build in `runner-core`. Follow the repository first.

## Code

- Compose for UI; state hoisted into a `ViewModel` exposing `StateFlow`; one-off events as a channel or
  state flag, not `LiveData` in new code.
- Coroutines with structured concurrency (`viewModelScope`, injected dispatchers for tests); no
  `GlobalScope`, no `runBlocking` outside tests.
- Hilt for injection where the app uses it; interfaces at data boundaries.
- Errors as sealed classes or `Result`; validate input in the domain layer, not in composables.
- Money is `BigDecimal` with an explicit `RoundingMode`, never `Double`.
- Accessibility: `contentDescription` or semantics on every actionable element, touch targets at least
  48×48 dp, text in `sp`, contrast at least 4.5:1.
- Versions come from the version catalog (`libs.versions.toml`); no new dependency without a spec or ADR
  reference. Compiler warnings are errors when the build says so (`allWarningsAsErrors`).

## Tests

- Unit: JUnit 5 (or 4 where the module uses it) with `kotlin.test`, coroutines via `runTest`; names carry
  the criterion: `` `REQ-ACC-020 AC-2 rejects a blank nickname` ``.
- UI: Compose tests (`createComposeRule`, `onNodeWithText`, `onNodeWithContentDescription`) or Espresso;
  mobile-qa owns the flows (`mobile-ui-testing`).

## Commands

| Step | Command |
|---|---|
| One test class | `./gradlew test --tests 'com.example.accounts.NicknameTest'` |
| Unit suite, lint | `./gradlew test`, `./gradlew lint` (Android) or `./gradlew check` |
| Instrumented (emulator) | `./gradlew connectedDebugAndroidTest` (runner-mobile) |

## Test reports

Gradle writes one JUnit XML per class in `build/test-results/test/TEST-*.xml`. Attaching the reports under your
node is not in this runtime yet: name them in your final report (contract item 10).
