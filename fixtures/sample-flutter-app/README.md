# sample-flutter-app

Accounts mobile app — the harness's Flutter fixture (SDD 11 §3, Android path).

| Task | Command |
|---|---|
| Analyze / unit and widget tests | `flutter analyze` / `flutter test` |
| Android debug build (runner-mobile, SDD 08 §6) | `flutter build apk --debug` |

Seeded feature: [CHG-0001 account nicknames](docs/specs/CHG-0001/requirements.md) (`REQ-ACC-012`).

Flutter and the Android SDK are not in `runner-core`: the fixture builds in `runner-mobile` (SDD 08 §6) or on a
host with Flutter. Its flutter-engineer eval runs where the host has Flutter and is verified there (`flutter analyze`,
`flutter test`; DEV-013); the Android build waits for `runner-mobile` (amd64-only).
