---
name: dependency-levels
description: The four dependency levels of a legacy system (libraries, modules, services, data) — what each holds, the deterministic commands that produce them, the dependency tools per stack written as the bash allow-list matches them, licences and CVEs from syft and grype, coupling metrics, diagrams, and saying when the graph is incomplete. Use as repo-cartographer or dependency-analyst.
---

# Dependency levels

The dependency build writes the four levels from the code graph into `.harness/re/deps/` (JSON) and one draw.io
diagram per level into `.harness/re/deps/diagrams/` (REQ-RE-003). You add what the parsers cannot see and say
what the levels mean. The build is not in this runtime yet (contract item 10): report that it did not run, and never
write its files yourself.

| Level | File | Holds |
|---|---|---|
| Libraries | `libraries.json` | declared dependencies per module (manifest line cited); licences, resolved version and CVEs from the scan the dependency build runs (`scan.status`) |
| Modules | `modules.json` | imports, calls and supertypes between modules; afferent/efferent coupling, instability `Ce/(Ca+Ce)`, cycles |
| Services | `services.json` | endpoints exposed, HTTP clients, clients matched to endpoints by path (`links`), topics and queues when found |
| Data | `data.json` | readers and writers of each table; tables shared by modules (`shared: true`) — candidate service boundaries |

## Commands (written so the allow-list matches them: options after the goal)

These commands are dependency-analyst's; repo-cartographer reads what they wrote under `.harness/re/deps/`. Run each
from the worktree root; for a module, its directory flag goes after the goal too (`-f <module>/pom.xml`,
`-p <module>`), never `cd`.

| Stack | Command |
|---|---|
| Maven | `./mvnw dependency:tree -DoutputType=text` (or `mvn dependency:tree`) |
| Gradle | `./gradlew dependencies --configuration runtimeClasspath` |
| .NET | `dotnet list package --include-transitive` |
| JS/TS | `npx --no-install depcruise src --output-type json` (the repo's own dependency-cruiser only) |
| Flutter / Swift | `flutter pub deps` · `swift package show-dependencies` |
| SBOM and CVEs | the dependency build (it runs syft and grype itself when they are on PATH; you never run them) |

The dependency build runs syft and grype with fixed arguments, stamps the scan in `deps/provenance.json` (each tool's
version, grype's database date, the manifests' hash) and joins licences and CVEs to the declared libraries (by
`group:name`, and by version when the manifest pins one), recording where they came from (`licencesFrom`,
`vulnerabilitiesFrom`) and `scan.status`: `verified`; `stale` (the manifests changed since: run it again — the gate check
fails a stale scan); `unverified` (a report it did not produce: not used); `none` ("not scanned": the tools are not on
this runner — say so, never report a clean result). Snyk MCP findings, when granted, go in your summary.
Its export draws the diagrams to PNG and PDF with draw.io.

## Reading the levels

- Declared versus used: a library declared but never imported is unused; an import with no declaration is undeclared.
- Shared tables are a headline finding for any decomposition; cycles between modules are the next.
- End-of-life frameworks and runtimes, copyleft licences and high or critical CVEs go in your summary.

## When the graph is incomplete

Every run reports `gaps` (ambiguous names, calls with too many targets, deep subtrees, long receivers) and
`linksTruncated`. When any is non-zero, say which level it affects and what it may leave out (module edges from
unresolved calls, client-endpoint links). Never present a partial graph as complete.

Cite as `path/to/file.ext:L120-L148`; the validator samples the spans in `deps/*.json` against the graph.
