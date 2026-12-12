---
name: screen-capture
description: Capturing each screen of an existing app from its running test environment — harness re ui capture with Playwright for web routes and their parameters, authenticated and mobile captures, masking personal data, reporting what was not reached, and the HTML catalogue and Figma frames file. Use as ui-reverse-engineer.
---

# Screen capture

## Web

1. The app runs from its test environment with seeded data, started for you (you do not run the repository's
   compose files or scripts: on an untrusted repository they are its code). Never point at production.
2. `harness re ui capture --base http://localhost:<port> [--param id=<seeded id>]…` screenshots each screen in
   `screens.json` with Playwright's `screenshot` command (the repository's own Playwright, or the runner's `PLAYWRIGHT`; a command line that sets it is denied),
   into `.harness/re/ui/screenshots/<id>.png`. The base must be loopback. A route with `:param` needs
   `--param`; it is reported, never guessed.
3. Authenticated screens are reported as not reached, with the sign-in they need. You do not run Playwright
   specs or config from the repository (they are its code); a harness-owned signed-in capture (a recorded script
   with a storage state for a seeded test user) is planned (M11d).

## Mobile

Android: Maestro flows or `adb exec-out screencap -p`; iOS: `xcrun simctl io booted screenshot` on the macOS host.
Name each file after its screen id.

## Personal data

Use seeded data only. If a screenshot shows a real person's data, do not keep it: mask it (cover the region) or
drop the capture and report the screen as not captured, saying why.

## Report and outputs

- Every screen not reached, with the reason (`not reached` lines; exit 1 until all are captured or explained).
- `harness re ui catalogue`: `ui/catalogue/index.html` (screens, components, APIs, navigation, tokens; no scripts)
  and `ui/figma-frames.json`, the frames to create with `figma-write-frames` once the Figma write tool is granted.
- `coverage.json` counts captured screens (`harness re coverage`).
