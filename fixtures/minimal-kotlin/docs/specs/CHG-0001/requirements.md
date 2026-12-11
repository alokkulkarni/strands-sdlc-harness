# CHG-0001 — Nickname rule (seeded feature request, minimal fixture)

Fixture feature for the sdlc-harness coder evals (M09 test 4). The failing tests come with the eval; the coder
makes them pass without editing them.

## REQ-ACC-020 Nickname rule

- **AC-1** A nickname is trimmed of leading and trailing whitespace: `"  Holiday fund "` becomes `"Holiday fund"`.
- **AC-2** A nickname that is missing, or blank after trimming, is rejected with the message
  `Nickname must be 1 to 30 characters`.
- **AC-3** A nickname longer than 30 characters after trimming is rejected with the same message; exactly 30
  characters is accepted.

## Design

`Nickname.normalise(raw: String?): Result<String>` in `src/main/kotlin/com/example/accounts/Nickname.kt`; a failure carries an `IllegalArgumentException` with the message. Build and test: `./gradlew test` (compiler warnings are errors).
