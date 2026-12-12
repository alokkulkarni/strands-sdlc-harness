# minimal-kotlin

The kotlin coder's minimal fixture (M09 test 4, REQ-AGT-008): a money formatter with its tests, and a seeded
feature, [CHG-0001 nickname rule](docs/specs/CHG-0001/requirements.md) (`REQ-ACC-020`). Build and test: `./gradlew test`.

Kotlin on the JVM only: the Android SDK and emulator live in `runner-mobile` (SDD 08 §6), so this fixture keeps the
domain code in a plain Kotlin module that `runner-core` builds; the Compose/Android path comes with that image.

The Gradle wrapper is the standard one: `gradle/wrapper/gradle-wrapper.jar` has sha256
`3b8a25775a69158b5ad2b1d17a80a88dc7b40a352a73eb27d06c612a7ce68e98`, the value Gradle publishes for 9.8.2
(`https://services.gradle.org/distributions/gradle-9.8.2-wrapper.jar.sha256`), and `gradle-wrapper.properties` pins the
distribution's sha256 (`distributionSha256Sum`).
