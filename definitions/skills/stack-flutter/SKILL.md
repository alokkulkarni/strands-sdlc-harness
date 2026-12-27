---
name: stack-flutter
description: Flutter and Dart as the harness builds it — widgets, state management, theming and tokens, decimal money, widget and integration tests, the flutter commands a build node runs (runner-mobile for Android, a macOS executor for iOS) and the test reports it attaches. Use as the flutter-engineer, or as mobile-qa on a Flutter app.
paths:
  - "**/pubspec.yaml"
  - "**/*.dart"
  - "**/analysis_options.yaml"
---

# Flutter and Dart

Flutter is not in `runner-core`: Android builds run in `runner-mobile`, iOS on a macOS executor (SDD 08
§6); `flutter test` runs wherever the SDK is. Follow the repository first.

## Code

- Widgets small and `const` where they can be; business logic outside widgets (a repository interface
  and a state holder — the app's choice of `ChangeNotifier`, Riverpod or Bloc; no new one without an ADR).
- Data access behind an abstract repository so tests fake it; JSON models with explicit `fromJson`.
- Money as a decimal string or the app's decimal type, never `double`.
- Theme from the app's `ThemeData` and design tokens; no hard-coded colours.
- Accessibility: `Semantics` labels on icons and custom controls, tap targets at least 48×48 dp, text
  scales.
- `flutter analyze` clean against `analysis_options.yaml`; no ignored lints without a reason.

## Tests

- Widget tests with `flutter_test` (`pumpWidget`, `pumpAndSettle`, `find.text`, `find.bySemanticsLabel`,
  `tester.enterText`, `tester.tap`); names carry the criterion: `testWidgets('REQ-ACC-012 AC-1 shows the
  nickname', …)`.
- Integration flows (`integration_test/`) are mobile-qa's (`mobile-ui-testing`).

## Commands

| Step | Command |
|---|---|
| Dependencies | `flutter pub get` |
| One file / suite | `flutter test test/account_screen_test.dart` / `flutter test` |
| Analyze | `flutter analyze` |
| Android debug build | `flutter build apk --debug` (runner-mobile) |

## Test reports

`flutter test --machine > build/red.jsonl` records the run, and the JUnit conversion the repo uses (e.g.
`junitreport`) writes `build/red.xml`. Attaching the reports under your node is not in this runtime yet: name them in
your final report (contract item 10).
