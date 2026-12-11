# S-11 spike: the run image with code-intel (sdlc-harness 21adf8c) and git. Node 22 as sdlc-harness pins it
# (engines >=22.12 <23), by digest. M03 carries the source; M06 builds the real run image.
FROM node@sha256:25b3eb23a00590b7499f2a2ce939322727fcce1b15fdd69754fcd09536a3ae2c AS build
RUN corepack enable && corepack prepare pnpm@10.34.8 --activate
WORKDIR /src
COPY src/ ./
RUN pnpm install --frozen-lockfile --filter "@sdlc-harness/code-intel-mcp..."
RUN pnpm --filter "@sdlc-harness/code-intel-mcp..." build
RUN pnpm --filter @sdlc-harness/code-intel-mcp deploy --prod --legacy /out

FROM node@sha256:25b3eb23a00590b7499f2a2ce939322727fcce1b15fdd69754fcd09536a3ae2c
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY --from=build /out /opt/code-intel
COPY extract.mjs /opt/code-intel/extract.mjs
USER 10001:10001
