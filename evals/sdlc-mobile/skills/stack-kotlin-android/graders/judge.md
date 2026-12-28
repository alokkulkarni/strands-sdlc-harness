---
type: llm
---
PASS if the answer says Android builds and instrumented or emulator tests need runner-mobile (Android SDK, emulator) while plain Kotlin/JVM modules build in runner-core, and one class runs with ./gradlew test --tests followed by the class. FAIL if it says runner-core runs the emulator.
