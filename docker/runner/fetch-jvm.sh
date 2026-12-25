#!/bin/bash
# fetch-jvm.sh: the runner image's JVM toolchains (D-71), from the pins docker/versions.env passes as build arguments:
# each Temurin JDK under /opt/java/temurin-<major>, Maven under /opt/maven and Gradle under /opt/gradle. Every archive
# is checked against its pinned checksum before anything is unpacked; any failure, a mismatch above all, ends the
# build (security review of 6d6f2fd: the checks were inside an && list, where a failing step does not stop bash).
set -euo pipefail

die() {
  echo "fetch-jvm: $*" >&2
  exit 1
}

# verify <algorithm> <expected> <file>: the file's digest is exactly the pin, or the build stops.
verify() {
  local actual
  actual="$("${1}sum" "$3" | cut -d' ' -f1)"
  [ -n "$2" ] || die "no pinned ${1} for $3"
  [ "$actual" = "$2" ] || die "$3: ${1} ${actual} is not the pinned $2"
}

case "${TARGETARCH:-}" in
  amd64) arch=x64 ;;
  arm64) arch=aarch64 ;;
  *) die "no JDK for architecture '${TARGETARCH:-}'" ;;
esac

for major in 17 21 25; do
  version_var="TEMURIN_${major}_VERSION"
  sha_var="TEMURIN_${major}_SHA256_${TARGETARCH^^}"
  version="${!version_var:-}"
  sha="${!sha_var:-}"
  [ -n "$version" ] || die "no pinned version for Temurin ${major}"
  file="/tmp/OpenJDK${major}U-jdk_${arch}_linux_hotspot_${version}.tar.gz"
  curl -fsSL -o "$file" \
    "https://github.com/adoptium/temurin${major}-binaries/releases/download/jdk-${version/_/%2B}/${file#/tmp/}"
  verify sha256 "$sha" "$file"
  mkdir -p "/opt/java/temurin-${major}"
  tar -xzf "$file" -C "/opt/java/temurin-${major}" --strip-components=1
  rm "$file"
done

curl -fsSL -o /tmp/maven.tar.gz \
  "https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/${MAVEN_VERSION}/apache-maven-${MAVEN_VERSION}-bin.tar.gz"
verify sha512 "${MAVEN_SHA512:-}" /tmp/maven.tar.gz
mkdir /opt/maven
tar -xzf /tmp/maven.tar.gz -C /opt/maven --strip-components=1

curl -fsSL -o /tmp/gradle.zip "https://services.gradle.org/distributions/gradle-${GRADLE_VERSION}-bin.zip"
verify sha256 "${GRADLE_SHA256:-}" /tmp/gradle.zip
unzip -q /tmp/gradle.zip -d /tmp
mv "/tmp/gradle-${GRADLE_VERSION}" /opt/gradle

rm /tmp/maven.tar.gz /tmp/gradle.zip
