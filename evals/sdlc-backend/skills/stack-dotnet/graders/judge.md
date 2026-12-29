---
type: llm
---
PASS if the answer uses decimal (not double) with an explicit MidpointRounding, runs one test class with dotnet test --filter, and builds with warnings treated as errors (dotnet build -warnaserror or TreatWarningsAsErrors). FAIL if it uses double or float for money.
