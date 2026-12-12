---
name: design-tokens
description: The design token file (design/tokens.json) — its structure, naming and types, how it maps to Figma variables and to each platform's theme. Use when designing UI, reverse-engineering a UI, or writing UI code that uses tokens.
---

# Design tokens

`design/tokens.json` is the single source of the product's visual decisions. Code and Figma both follow
it; nothing in UI code hard-codes a colour, size or duration a token names.

## Structure

The W3C Design Tokens format: groups of tokens, each with `$value` and `$type`
(`color`, `dimension`, `fontFamily`, `fontWeight`, `duration`, `cubicBezier`, `number`, `shadow`,
`typography`). Two layers:

- **Primitives:** raw values (`color.blue.600`).
- **Semantic tokens:** what a value is for (`color.text.primary`, `space.inset.md`), as references to
  primitives (`{color.blue.600}`). UI code uses semantic tokens only.

Themes (light, dark, high contrast) override semantic tokens, never primitives.

## Figma variables

- A collection per layer; modes for themes.
- Token path `color.text.primary` ↔ variable `color/text/primary`; types map one to one.
- A round trip (tokens → Figma → tokens) must leave the file unchanged.

## Platforms

| Platform | Output |
|---|---|
| Web | CSS custom properties (`--color-text-primary`) |
| iOS | Swift constants or an asset catalogue |
| Android | Compose theme values |
| React Native, Flutter | the framework's theme object |

Generated theme files carry a generated marker; change the tokens, never the output.
