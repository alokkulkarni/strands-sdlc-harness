# syntax=docker/dockerfile:1.7
# The runner image (SDD §6.5, D-71; carried SH-08 §1 narrowed to what M06 runs): one hardened container per node run
# starts from it (REQ-RUN-004). Ubuntu 24.04 with git; Node 22 and the code-intel MCP server (§6.8); Temurin 17, 21
# and 25 with Maven and Gradle, the JVM toolchains a repository may name in platform.yaml (D-71). No gh, agent CLI or
# credential (§10.1). Every base image is pinned by its multi-arch index digest, every apt package comes from a dated
# Ubuntu snapshot, and every download is checked against its pinned checksum.
#
# Build with docker/runner/build.sh <tag>, which passes every version from docker/versions.env (carried SH-ADR-0010):
# this file declares no version of its own.
ARG UBUNTU_IMAGE
ARG NODE_IMAGE
ARG UBUNTU_SNAPSHOT

# code-intel, built from this repository with its own lockfile, as CI builds it; only its runtime files are kept.
FROM ${NODE_IMAGE} AS code-intel
WORKDIR /src/mcp/code-intel
COPY tsconfig.base.json /src/
COPY mcp/code-intel/ ./
RUN corepack enable \
    && pnpm install --frozen-lockfile \
    && pnpm build \
    && (cd grammars && sha256sum --check --quiet SHA256SUMS) \
    && pnpm prune --prod \
    && mkdir /out && cp -r package.json dist grammars schemas node_modules /out/

# The JVM toolchains: each archive is checked against its pinned checksum before it is unpacked.
FROM ${UBUNTU_IMAGE} AS jvm
ARG UBUNTU_SNAPSHOT
ARG TARGETARCH
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY docker/runner/apt-install.sh /usr/local/sbin/apt-install
RUN apt-install "${UBUNTU_SNAPSHOT}" curl unzip
ARG TEMURIN_17_VERSION
ARG TEMURIN_17_SHA256_AMD64
ARG TEMURIN_17_SHA256_ARM64
ARG TEMURIN_21_VERSION
ARG TEMURIN_21_SHA256_AMD64
ARG TEMURIN_21_SHA256_ARM64
ARG TEMURIN_25_VERSION
ARG TEMURIN_25_SHA256_AMD64
ARG TEMURIN_25_SHA256_ARM64
ARG MAVEN_VERSION
ARG MAVEN_SHA512
ARG GRADLE_VERSION
ARG GRADLE_SHA256
RUN case "${TARGETARCH}" in amd64) arch=x64 ;; arm64) arch=aarch64 ;; *) echo "no JDK for ${TARGETARCH}" >&2; exit 1 ;; esac \
    && for major in 17 21 25; do \
         version_var="TEMURIN_${major}_VERSION" sha_var="TEMURIN_${major}_SHA256_${TARGETARCH^^}"; \
         version="${!version_var}" sha="${!sha_var}"; \
         [ -n "${version}" ] && [ -n "${sha}" ] || { echo "no pin for Temurin ${major} on ${TARGETARCH}" >&2; exit 1; }; \
         file="OpenJDK${major}U-jdk_${arch}_linux_hotspot_${version}.tar.gz"; \
         curl -fsSL -o "/tmp/${file}" \
           "https://github.com/adoptium/temurin${major}-binaries/releases/download/jdk-${version/_/%2B}/${file}"; \
         echo "${sha}  /tmp/${file}" | sha256sum --check --quiet; \
         mkdir -p "/opt/java/temurin-${major}"; \
         tar -xzf "/tmp/${file}" -C "/opt/java/temurin-${major}" --strip-components=1; \
         rm "/tmp/${file}"; \
       done \
    && curl -fsSL -o /tmp/maven.tar.gz \
         "https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/${MAVEN_VERSION}/apache-maven-${MAVEN_VERSION}-bin.tar.gz" \
    && echo "${MAVEN_SHA512}  /tmp/maven.tar.gz" | sha512sum --check --quiet \
    && mkdir /opt/maven && tar -xzf /tmp/maven.tar.gz -C /opt/maven --strip-components=1 \
    && curl -fsSL -o /tmp/gradle.zip "https://services.gradle.org/distributions/gradle-${GRADLE_VERSION}-bin.zip" \
    && echo "${GRADLE_SHA256}  /tmp/gradle.zip" | sha256sum --check --quiet \
    && unzip -q /tmp/gradle.zip -d /tmp && mv "/tmp/gradle-${GRADLE_VERSION}" /opt/gradle \
    && rm /tmp/maven.tar.gz /tmp/gradle.zip

FROM ${UBUNTU_IMAGE} AS runner
ARG UBUNTU_SNAPSHOT
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY docker/runner/apt-install.sh /usr/local/sbin/apt-install
RUN apt-install "${UBUNTU_SNAPSHOT}" git && rm /usr/local/sbin/apt-install
COPY --from=code-intel /usr/local/bin/node /usr/local/bin/node
COPY --from=code-intel /out /opt/code-intel
COPY docker/runner/code-intel-extract.mjs /opt/code-intel/extract.mjs
COPY --from=jvm /opt/java /opt/java
COPY --from=jvm /opt/maven /opt/maven
COPY --from=jvm /opt/gradle /opt/gradle
# The registry's command (governance/mcp-registry.yaml) and the graph's builder (§6.8), run from the worktree.
RUN printf '#!/bin/sh\nexec /usr/local/bin/node /opt/code-intel/dist/bin.js "$@"\n' > /usr/local/bin/harness-code-intel-mcp \
    && printf '#!/bin/sh\nexec /usr/local/bin/node /opt/code-intel/extract.mjs "$@"\n' > /usr/local/bin/code-intel-extract \
    && chmod 0755 /usr/local/bin/harness-code-intel-mcp /usr/local/bin/code-intel-extract \
    && groupadd --gid 10001 run && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /bin/sh run \
    && mkdir /workspace
# The default toolchain (D-71): Temurin 21 with Maven. The worker sets JAVA_HOME and PATH for a repository that names
# another in platform.yaml. The root filesystem is read-only in a run, so every tool's home is on the /tmp tmpfs.
ENV LANG=C.UTF-8 \
    HOME=/tmp \
    JAVA_HOME=/opt/java/temurin-21 \
    PATH=/opt/java/temurin-21/bin:/opt/maven/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    GRADLE_USER_HOME=/tmp/.gradle \
    MAVEN_OPTS=-Dmaven.repo.local=/tmp/.m2/repository \
    npm_config_cache=/tmp/.npm
USER 10001:10001
WORKDIR /workspace
