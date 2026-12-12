# Distroless image for an MCP server built from the template (SDD 13 §7). Pinned by digest; the release step signs the
# image and records its digest and SBOM (SDD 13 §7 step 5), which the registry entry's `pin` names.
# node 22.23.4 (the harness's pinned Node, docker/versions.env) and distroless nodejs22, nonroot.
FROM node:22.23.4-bookworm-slim@sha256:4b150b48b4116e2a22f2c39cc27025fbf4f153e2078fd3b14d159fdb5c7279da AS build
WORKDIR /src
COPY package.json pnpm-lock.yaml* package-lock.json* ./
RUN corepack enable && if [ -f pnpm-lock.yaml ]; then pnpm install --frozen-lockfile; else npm ci; fi
COPY . .
RUN npm run build && npm prune --omit=dev

FROM gcr.io/distroless/nodejs22-debian12:nonroot@sha256:13593b7570658e8477de39e2f4a1dd25db2f836d68a0ba771251572d23bb4f8e
WORKDIR /app
COPY --from=build /src/package.json ./
COPY --from=build /src/node_modules ./node_modules
COPY --from=build /src/dist ./dist
USER nonroot
EXPOSE 7430
HEALTHCHECK NONE
ENTRYPOINT ["/nodejs/bin/node", "dist/bin.js", "--http", "--host", "0.0.0.0", "--port", "7430"]
