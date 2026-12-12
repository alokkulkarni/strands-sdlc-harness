---
name: fastlane-mobile
description: Mobile releases with fastlane — lanes for TestFlight and the Play internal track, signing from the release environment's secrets, and where they run (macOS runners for iOS, runner-mobile for Android). Use as the release manager for a mobile repository's release jobs.
---

# Mobile releases with fastlane

Mobile builds ship to testers from the release workflow's non-production jobs; store promotion to production is a
person's act in App Store Connect or the Play Console, like `prod-release-approval`.

## Lanes (`fastlane/Fastfile`)

```ruby
platform :ios do
  lane :beta do
    setup_ci
    match(type: "appstore", readonly: true)           # certificates from the match repository
    build_app(scheme: ENV.fetch("IOS_SCHEME"))
    upload_to_testflight(skip_waiting_for_build_processing: true)
  end
end

platform :android do
  lane :internal do
    gradle(task: "bundle", build_type: "Release")
    upload_to_play_store(track: "internal", release_status: "draft")
  end
end
```

Check a lane file with `fastlane lanes` (it parses the Fastfile) before changing the workflow.

## Where they run

- iOS: a `macos-*` GitHub runner (iOS needs macOS, C-06); the job's environment holds the App Store Connect API key
  (`APP_STORE_CONNECT_API_KEY_*`) and `MATCH_PASSWORD`.
- Android: `runner-mobile` (Android SDK, fastlane) or a Linux runner with the SDK; the environment holds the Play
  service account JSON and the upload keystore.

## Secrets

Store credentials live only in the release environment's secrets (SDD 10 §7: "release environment only"), never in
the repository, a prompt or an agent's environment. The lanes read them from the job's environment; the release
manager never asks for them.
