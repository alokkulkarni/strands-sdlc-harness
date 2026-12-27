---
name: ui-inventory
description: Building the static inventory of an existing UI — screens from routes, the components each renders, the APIs it calls, navigation and design tokens, each cited — with the UI inventory build, and what to add by hand for routers and platforms it does not parse yet. Use as ui-reverse-engineer.
---

# UI inventory

The UI inventory build reads the code graph and writes `.harness/re/ui/screens.json` and
`.harness/re/ui/screen-flow.drawio` (not in this runtime yet: report it as not run, contract item 10):

- **Screens:** one per React route (`<Route path element>`, route objects `{ path, element }`); an app without a
  router is one screen, `/`, the component its entry renders.
- **Components:** what each screen's component renders, transitively (RENDERS edges).
- **APIs:** the HTTP clients each screen reaches through what it renders and calls.
- **Navigation:** `<Link to>`, `<NavLink>`, `<Navigate>`, `navigate("/…")` resolved to screens (`/accounts/1`
  reaches `/accounts/:id`).
- **Tokens:** CSS custom properties (`--name: value`) in `.css`, `.scss`, `.sass` and `.less` files.

Every entry is cited (`path:Lx`); it states the graph's `gaps`.

## Add by reading (not parsed yet)

| Platform | Where screens are |
|---|---|
| Angular | `RouterModule.forRoot` / `provideRouter` route arrays |
| Vue | `createRouter({ routes })` |
| Android | nav graph XML, activities in the manifest, Compose `NavHost` |
| iOS | storyboards, SwiftUI `NavigationStack` destinations |
| Flutter | `MaterialApp(routes:)`, `GoRouter` |
| Server pages | Razor `@page`, JSP, Thymeleaf templates |

Write what you add into the screen concepts with citations; do not edit screens.json by hand (capture rewrites
it). Theme files (`theme.ts`, `tokens.json`, Tailwind config) are tokens too: cite them.
