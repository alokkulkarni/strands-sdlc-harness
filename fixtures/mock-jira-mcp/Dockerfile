# mock-jira-mcp's image (M15, Q-07), built from the repository root:
#   docker build -f fixtures/mock-jira-mcp/Dockerfile -t sdlc-harness-mock-jira:local .
# The workspace build (pnpm, the pinned Node), then only the package's production files on distroless, non-root.
FROM node:22.23.4-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da AS build
WORKDIR /src
RUN corepack enable && corepack prepare pnpm@10.34.8 --activate
COPY . .
RUN pnpm install --frozen-lockfile --filter @sdlc-harness/mock-jira-mcp... \
    && pnpm --filter @sdlc-harness/mock-jira-mcp build \
    && pnpm --filter @sdlc-harness/mock-jira-mcp deploy --prod --legacy /out

FROM gcr.io/distroless/nodejs22-debian12:nonroot@sha256:13593b7570658e8477de39e2f4a1dd25db2f836d68a0ba771251572d23bb4f8e
WORKDIR /app
COPY --from=build /out /app
USER nonroot
EXPOSE 7430
ENTRYPOINT ["/nodejs/bin/node", "dist/bin.js"]
