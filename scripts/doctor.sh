#!/usr/bin/env bash
set -euo pipefail

for tool in java javac jar mvn node npm curl ps; do
  command -v "$tool" >/dev/null || { echo "缺少 $tool" >&2; exit 1; }
done
maven=$(mvn --version)
if ! grep -Eq 'Java version: 25([., ]|$)' <<< "$maven" ||
   ! java -version 2>&1 | grep -E 'version "25([."]|$)' >/dev/null ||
   ! javac -version 2>&1 | grep -E '^javac 25([.]|$)' >/dev/null; then
  echo '请将 JAVA_HOME、PATH 和 Maven 统一到 JDK 25。' >&2
  exit 1
fi
node -e 'if (+process.versions.node.split(".")[0] < 24) { console.error("请使用 Node.js 24 或更高版本"); process.exit(1) }'
echo "JDK 25 · $(head -1 <<< "$maven") · Node $(node -v) · npm $(npm -v)"
