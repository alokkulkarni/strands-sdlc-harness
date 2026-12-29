---
name: openrewrite-recipes
description: Upgrading a Maven Java project with OpenRewrite through the harness's recipe run (not in this runtime yet) — choosing the recipes (UpgradeToJava21, UpgradeSpringBoot_3_5, javax to jakarta), the clean-tree and one-run-per-node rules, what the harness-made recipe commit and its stamp hold, then the compile-and-test loop of manual fixes in separate fix(upgrade) commits, and the Spring Boot 3 breaks recipes leave behind. Use as upgrade-engineer.
---

# OpenRewrite recipes

The recipe is the deterministic half of an upgrade, and the harness runs it, so the recipe commit holds only the
recipe's output (SDD 06 §4). You do the half the recipe cannot: the compile-and-test loop. The recipe run is not in
this runtime yet: do the steps before it, report your node and the recipes it would run in your final report, and
stop (contract item 10); never run OpenRewrite yourself (with `mvn` or otherwise) in its place.

## 1. Before the run

1. Baseline: `mvn -B -ntp test` is green on the current versions (with the characterisation suite if there is one).
   Record the counts in your plan file.
2. Fill your plan file (the one the orchestrator's planning wrote) first: the recipe commit is a code commit, and
   the plan comes first.
3. The working tree must be clean: commit or remove everything first. Ignored files are never part of the run.
4. No `rewrite-maven-plugin` in any committed pom, nothing under `.mvn/` but `wrapper/` and a `maven.config`
   without rewrite options: the harness runs its own pinned plugin, and a repository's configuration would choose the
   recipes or change the run instead. Remove them in a commit of their own before the run.
5. Your node is running (claimed): the run belongs to it.

## 2. The run: one per node

The run takes your node and the recipes (`<name>[,<name>…]`): name every recipe you need in this one run (one run
per node). Common targets:

| Target | Recipe |
|---|---|
| Spring Boot 3.5 (with Spring 6, `javax` → `jakarta`, properties renamed) | `org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_5` |
| Java 21 (`java.version`, deprecated APIs such as `new Long(…)`) | `org.openrewrite.java.migrate.UpgradeToJava21` |
| Java 17 only | `org.openrewrite.java.migrate.UpgradeToJava17` |
| `javax` → `jakarta` only | `org.openrewrite.java.migrate.jakarta.JavaxMigrationToJakarta` |

The harness exports the commit, runs the pinned `rewrite-maven-plugin` (`runNoFork`: no build lifecycle) with a
fixed command, and refuses (nothing committed) when Maven fails, when the recipes change nothing, when a changed file
is not one the recipe log names, or when a recipe touches `.github/`, `.harness/`, `.claude/`, `.mvn/` or git's
attribute files.
Otherwise it commits exactly the logged files as `build(upgrade): apply <recipes>` with your node's `Harness-Node:`
line, writes `.harness/changes/<change-id>/evidence/recipe/<node>/stamp.json` and `rewrite.log`, and attaches the log
as `recipe-log`. The stamp directory is the run's, never yours to commit or edit: completing the node and the gate
check re-check the recipe commit against it from git.

## 3. After the run: fix the rest by hand

Loop build → test → fix in small `fix(upgrade): …` commits until every suite is green. Never amend or rebase the
recipe commit: its re-check fails. Breaks recipes commonly leave on Spring Boot 3:

- `ResponseEntity.getStatusCode()` returns `HttpStatusCode`: `getReasonPhrase()` and `getStatusCodeValue()` are gone
  (use `HttpStatus.valueOf(code.value())`).
- Trailing-slash matching is off by default in Spring 6: a test of `/accounts/` fails until a `WebMvcConfigurer`
  keeps it (or the contract change is recorded as a finding for the spec).
- `spring.factories` auto-configuration moves to `META-INF/spring/…AutoConfiguration.imports`.
- Hibernate 6 query and type changes; Spring Security 6's `SecurityFilterChain` instead of
  `WebSecurityConfigurerAdapter`.

A behaviour change the upgrade forces is a finding for the critic, not a quiet test edit. Never delete or weaken a
test to get green.
