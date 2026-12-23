#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

case ${1:-} in
  deploy|upgrade) ;;
  rollback)
    if [[ ! ${VERSION:-} =~ ^(v[0-9]+\.[0-9]+\.[0-9]+|sha-[0-9a-f]{40})$ ]]; then
      echo '回滚时请指定 VERSION=v1.0.0 或 VERSION=sha-完整提交号。' >&2
      exit 2
    fi
    export MIGRATE=false
    ;;
  *) echo '用法：deploy.sh deploy|upgrade|rollback' >&2; exit 2 ;;
esac

docker compose config --quiet
# 两个应用镜像都拉取成功后再切换，保留已安装的 MySQL 版本和数据卷。
docker compose pull backend frontend
docker compose up -d --no-build --pull missing --wait --wait-timeout 180
echo '服务就绪 · http://127.0.0.1:8081'
