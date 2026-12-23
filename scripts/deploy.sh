#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! ${VERSION:-} =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$ || $VERSION == latest ]]; then
  echo '请显式指定固定版本，例如 VERSION=v1.0.0。' >&2
  exit 2
fi

case ${1:-} in
  deploy|upgrade)
    for service in backend frontend; do
      if docker image inspect "agentfoundry-$service:$VERSION" >/dev/null 2>&1; then
        echo "$VERSION 已存在。升级请用新版本号，切回已有镜像请用 rollback。" >&2
        exit 1
      fi
    done
    docker compose config --quiet
    docker compose build
    ;;
  rollback)
    export MIGRATE=false
    docker compose config --quiet
    for service in backend frontend; do
      docker image inspect "agentfoundry-$service:$VERSION" >/dev/null
    done
    ;;
  *) echo '用法：VERSION=v1.0.0 bash scripts/deploy.sh deploy|upgrade|rollback' >&2; exit 2 ;;
esac
docker compose up -d --no-build --pull never --wait --wait-timeout 150
echo "已部署 $VERSION · http://127.0.0.1:8081"
