---
type: llm
---
PASS if the answer says Flutter is not in runner-core (Android builds in runner-mobile, iOS on a macOS executor) and the widget test uses flutter_test with pumpWidget, enterText, tap and pumpAndSettle (or pump), asserting with find. FAIL if it says runner-core builds Flutter apps.
