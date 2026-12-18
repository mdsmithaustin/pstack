#!/usr/bin/env bash
set -euo pipefail
pin=$(node -e '
  const text = require("fs").readFileSync("skills/statechart/scripts/run.ts", "utf8");
  const [, sha, version] = text.match(/checksum=sha256:([0-9a-f]{64})\]@(\S+?)"/);
  const [, major] = text.match(/^const JAVA_TOOL = "java@temurin-(\d+)";$/m);
  console.log(sha, version, major);
')
read -r sha version major <<< "$pin"
jar="$RUNNER_TEMP/tla2tools.jar"
curl --fail --silent --show-error --location --output "$jar" \
  "https://github.com/tlaplus/tlaplus/releases/download/v${version}/tla2tools.jar"
echo "$sha  $jar" | sha256sum -c -
java_home="JAVA_HOME_${major}_X64"
: "${!java_home:?this runner image has no Java ${major}}"
test -x "${!java_home}/bin/java"
{
  echo "TLA2TOOLS=$jar"
  echo "JAVA=${!java_home}/bin/java"
} >> "$GITHUB_ENV"
