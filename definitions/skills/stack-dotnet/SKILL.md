---
name: stack-dotnet
description: C# on .NET 8+ as the harness builds it — solution layout, nullable and analyzers as errors, ASP.NET Core minimal APIs or controllers with problem details, EF Core, decimal money, xUnit tests, the dotnet commands a build node runs and the test reports it attaches. Use as the dotnet-engineer, or as backend-qa on a .NET service.
paths:
  - "**/*.sln"
  - "**/*.slnx"
  - "**/*.csproj"
  - "**/*.cs"
  - "**/Directory.Build.props"
  - "**/global.json"
---

# .NET

Follow the repository first; these are the defaults when it is silent.

## Layout and style

- `src/<Project>/` and `tests/<Project>.Tests/`, one solution at the root; shared settings in
  `Directory.Build.props` (`Nullable` enabled, `TreatWarningsAsErrors`, the repo's `AnalysisLevel`).
- Target the framework the repo targets (`net8.0` or later); `global.json` pins the SDK band.
- Records for data, `sealed` by default; file-scoped namespaces; `async` all the way with
  `CancellationToken` on I/O.
- ASP.NET Core: validate input at the endpoint, return `Results.Problem`/`ValidationProblem` (RFC 9457)
  as the contract says; options pattern for configuration; no secrets in `appsettings*.json`.
- EF Core: migrations generated with `dotnet ef migrations add`, never edited after they are applied.
- Money is `decimal` with explicit `MidpointRounding`; never `double`. Format with
  `CultureInfo.InvariantCulture` unless the spec names a culture.
- No new NuGet package without a spec or ADR reference.

## Tests

- xUnit (or the repo's framework); one test class per unit; `[Fact]`/`[Theory]` with `[InlineData]` for the
  criteria's edge cases. Name tests `REQ_ACC_020_AC2_rejects_blank_nickname` (the test project may suppress
  CA1707 for underscores).
- Web: `WebApplicationFactory<Program>`; persistence: the repo's test database.

## Commands

| Step | Command |
|---|---|
| One test / class | `dotnet test --filter "FullyQualifiedName~NicknameTests"` |
| Suite | `dotnet test` |
| Build with analyzers | `dotnet build -warnaserror` (and `dotnet format --verify-no-changes` when the repo uses it) |

A red run ends `Failed!  - Failed: F, Passed: P`; make it fail on assertions or a stub's exception, never on
compile errors (a build that fails writes no report). So the tests compile, write failing stubs only of the types
they name, inside your node's outputs, never in the test project: every body
`throw new NotImplementedException();`, no logic and no return value a test could pass on. The coder's build
node replaces them.

## Container image

When the frozen spec's `delivery:` line names the project's directory, the build node writes its `Dockerfile` and
`.dockerignore` there. A shape to start from (the tags are examples: pin the current patch of the target framework):

```dockerfile
FROM mcr.microsoft.com/dotnet/sdk:8.0.404 AS build
WORKDIR /src
COPY . .
RUN dotnet publish Accounts.Api.csproj -c Release -o /app

FROM mcr.microsoft.com/dotnet/aspnet:8.0.11
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /app .
USER $APP_UID
ENV ASPNETCORE_HTTP_PORTS=8080
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=12 CMD curl -fsS http://localhost:8080/health || exit 1
ENTRYPOINT ["dotnet", "Accounts.Api.dll"]
```

`APP_UID` is the non-root user the .NET 8 images ship. Probe the app's health endpoint (`MapHealthChecks("/health")`)
or another endpoint it serves. The `.dockerignore` leaves out `.env*`, `.harness/`, `bin/` and `obj/` (at the
repository root also `docs/`). The delivery node's check builds and starts it (in the delivery sandbox, not in this
runtime yet); the coder has no `docker` command.

## Test reports

Write a TRX (built in) or JUnit report:

```bash
dotnet test --logger "trx;LogFileName=red.trx" --results-directory TestResults
```

Attaching the reports (`TestResults/red.trx`) under your node is not in this runtime yet: name them in your final
report (contract item 10).
