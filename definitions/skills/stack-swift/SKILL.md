---
name: stack-swift
description: Swift for iOS as the harness builds it — SwiftUI and UIKit conventions, Swift concurrency, Decimal money, XCTest and Swift Testing, the swift and xcodebuild commands a build node runs on a macOS executor and the test reports it attaches. Use as the swift-engineer, or as mobile-qa on an iOS app.
paths:
  - "**/Package.swift"
  - "**/*.swift"
  - "**/*.xcodeproj/**"
  - "**/*.xcworkspace/**"
---

# Swift and iOS

iOS builds need a macOS executor (`macos-host`, SDD 08 §6); a Swift package with no app target also tests
with `swift test`. Follow the repository first.

## Code

- SwiftUI for new screens (UIKit where the screen already is); views stay thin, state in an
  `@Observable` model (or `ObservableObject` on older targets); dependencies passed in, protocols at the
  boundaries so tests can fake them.
- Swift concurrency: `async`/`await`, `@MainActor` for UI state, `Sendable` types across actors; no
  completion-handler pyramids in new code.
- Errors as typed `Error` enums; results as `Result<Success, Failure>` where the API returns them.
- Money is `Decimal` (round with `NSDecimalRound`), never `Double`; formatting with an explicit `Locale`.
- Accessibility: every control has an accessibility label; Dynamic Type; tap targets at least 44×44 pt.
- Warnings are errors when the package says so (`-warnings-as-errors`); no force unwraps outside tests.

## Tests

- XCTest (or Swift Testing where the repo uses it); test names carry the criterion:
  `test_REQ_ACC_020_AC2_rejects_blank_nickname()`. UI flows are mobile-qa's (`mobile-ui-testing`).

## Commands

| Step | Swift package | App (Xcode project or workspace) |
|---|---|---|
| One test | `swift test --filter NicknameTests` | `xcodebuild test -scheme App -destination 'platform=iOS Simulator,name=iPhone 16' -only-testing:AppTests/NicknameTests` |
| Suite | `swift test` | `xcodebuild test -scheme App -destination '…'` |
| Build | `swift build` | `xcodebuild build -scheme App -destination '…'` |

`xcrun simctl list devices available` names the simulators this host has.

## Test reports

With `--parallel`, a crashing stub is recorded as a failure:

```bash
swift test --parallel --xunit-output .build/red.xml
```

With `xcodebuild`, pass `-resultBundlePath` and use the JUnit export the repo uses (e.g. `xcresulttool` output).
Attaching the reports under your node is not in this runtime yet: name them in your final report (contract item 10).
