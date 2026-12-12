---
name: wcag-review
description: Reviewing UI against WCAG 2.2 AA on web and mobile — the checks that matter most, the automated tools (axe, platform accessibility inspectors) and what they cannot catch. Use when designing UI, writing UI code or testing it.
---

# WCAG review

The target is WCAG 2.2 level AA. Automated tools find about a third of the problems; check the rest by
hand.

## Checks

- **Text alternatives:** every image, icon button and chart has an accessible name; decorative images are
  hidden from assistive technology.
- **Contrast:** text 4.5:1 (3:1 for large text); UI components and focus indicators 3:1 against what is
  next to them.
- **Keyboard:** everything works by keyboard, in a logical order, with a visible focus that is not hidden
  (2.4.11); no keyboard trap.
- **Labels and errors:** every input has a visible label tied to it; errors say what is wrong and how to
  fix it, in text, not colour alone.
- **Structure:** headings in order, landmarks, lists as lists; the page language set.
- **Target size:** at least 24×24 CSS pixels (2.5.8), 44×44 points on iOS and 48×48 dp on Android.
- **Motion and time:** respect reduced motion; no time limits without a way to extend them.
- **Reflow and zoom:** usable at 320 CSS pixels wide and 200% text size.

## Tools

| Platform | Tool |
|---|---|
| Web | axe-core (`@axe-core/playwright` in end-to-end tests), browser accessibility tree |
| iOS | Accessibility Inspector, VoiceOver |
| Android | Accessibility Scanner, TalkBack, Espresso accessibility checks |

## Findings

Each finding names the WCAG criterion (`1.4.3 Contrast (Minimum)`), the element, what fails, and the fix;
a failure of an AA criterion is at least major.
