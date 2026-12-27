---
name: frontend-codemods
description: Front-end and mobile framework upgrades (Angular ng update, React and JavaScript codemods, Flutter dart fix) — why they are not upgrade-engineer runs yet (package runners and repository scripts are outside its allow list), what a person runs instead, and how the upgrade engineer keeps the same discipline — tool output in its own build(upgrade) commit with its log attached as recipe-log, manual fixes after. Use as upgrade-engineer.
---

# Front-end codemods

Codemods run through package runners and the repository's own scripts (`npx`, `npm`, `pnpm`, `ng`, `dart`,
`flutter`): repository-controlled code the upgrade engineer's allow list does not run (docs/spikes/M12.md §7.4). In
M12 a person runs them; you plan them and review the result.

## 1. What to plan

| Stack | The tool | Notes |
|---|---|---|
| Angular | `ng update @angular/core@<n> @angular/cli@<n>`, one major at a time | each major's migrations run in order |
| React / JavaScript | the framework's codemods (`react-codemod`, `jscodeshift` transforms) | name each transform and its version |
| Flutter / Dart | `dart fix --apply`, `flutter pub upgrade --major-versions` | then `flutter analyze` |

Write the exact commands, versions and order in your plan file, and ask a person (the node's owner) to run them on
a clean tree.

## 2. The same discipline

- The tool's output is committed alone: `build(upgrade): <tool> <from> → <to>` (the worker adds the node's
  `Harness-Node:` line), and its log attached as `recipe-log` (attaching is not in this runtime yet: name the log in your final
  report, contract item 10).
- Manual fixes come after, in `fix(upgrade): …` commits, until every suite is green.
- A behaviour change the upgrade forces is a finding for the critic. Never delete or weaken a test to get green.
