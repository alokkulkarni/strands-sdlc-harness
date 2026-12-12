---
name: dotnet-upgrade
description: Upgrading .NET Framework or older .NET projects to a supported .NET with Upgrade Assistant — analyse first, upgrade one project at a time in dependency order, commit the tool's output alone as build(upgrade), attach its log as recipe-log, then fix the rest in fix(upgrade) commits; the common breaks (System.Web, WCF, EF6, config). Use as upgrade-engineer.
---

# .NET upgrade

The harness runs no .NET recipe itself yet (docs/spikes/M12.md §7.5, question 12): you run Upgrade Assistant, and
the same rule holds — the tool's output and your manual fixes are never in one commit.

## 1. Before

1. Baseline: `dotnet build --nologo` and `dotnet test --nologo` green on the current target; record the counts.
2. Fill your plan file first, and start from a clean working tree.
3. Order the projects leaves first (libraries before the applications that reference them).

## 2. The tool's run, per project

```
upgrade-assistant upgrade <project>.csproj --non-interactive --operation Inplace --targetFramework net8.0
```

Save its output to a file outside the source tree you are upgrading, then commit only what the tool changed:
`build(upgrade): upgrade-assistant <project> to net8.0`, with your node's `Harness-Node:` line. Attach the log:
`harness evidence attach --kind recipe-log <log>`.

## 3. After: fix the rest

Loop `dotnet build` → `dotnet test` → fix in small `fix(upgrade): …` commits. Common breaks:

- `System.Web` (HttpContext, modules, handlers) has no counterpart: ASP.NET Core middleware and controllers.
- WCF services: CoreWCF or a gRPC/REST endpoint, chosen in the spec, not by you.
- EF6 to EF Core: lazy loading, `DbModelBuilder`, and query translation differences; keep EF6 on .NET if the spec
  says so.
- `web.config` / `app.config` settings move to `appsettings.json` and the options pattern.

A behaviour change the upgrade forces is a finding for the critic. Never delete or weaken a test to get green.
