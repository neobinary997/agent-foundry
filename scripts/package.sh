#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
version=${VERSION:-$(git rev-parse --short HEAD)}
[[ $version =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ ]] || { echo '版本号无效' >&2; exit 2; }
archive="agentfoundry-$version.tar.gz"
test -s frontend/dist/index.html
if find frontend/dist \( -name '.env*' -o -name 'application-local.*' -o -type l \) -print | grep . >/dev/null; then
  echo '静态目录含本地配置或符号链接，停止打包。' >&2
  exit 1
fi
mkdir -p release
COPYFILE_DISABLE=1 tar -czf "release/$archive" \
  backend/target/agentfoundry-backend-*.jar frontend/dist \
  Dockerfile .dockerignore compose.yaml deploy/nginx.conf \
  scripts/deploy.sh .env.example docs/deployment.md
cd release
if command -v sha256sum >/dev/null; then
  sha256sum "$archive" > "$archive.sha256"
else
  shasum -a 256 "$archive" > "$archive.sha256"
fi
echo "release/$archive · release/$archive.sha256"
