// minimal-kotlin: the kotlin-engineer's minimal fixture (M09 test 4). Kotlin on the JVM only: the Android SDK
// lives in runner-mobile (SDD 08 §6), so the domain code sits in a plain Kotlin module here.
plugins {
    kotlin("jvm") version "2.4.20"
}

repositories {
    mavenCentral()
}

dependencies {
    testImplementation(kotlin("test"))
    testImplementation("org.junit.jupiter:junit-jupiter:6.1.2")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:6.1.2")
}

kotlin {
    jvmToolchain(21)
    compilerOptions {
        // Lint clean is part of done: compiler warnings fail the build.
        allWarningsAsErrors.set(true)
    }
}

tasks.test {
    useJUnitPlatform()
    testLogging { events("passed", "failed", "skipped") }
}
