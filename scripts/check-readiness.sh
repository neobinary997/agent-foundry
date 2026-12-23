#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

image=${1:?需要已构建的前端镜像}
# compose config 为再次解析转义了美元符号，直接交给 shell 前还原。
check=$(docker compose --env-file /dev/null -f compose.yaml config --format json |
  node -e 'console.log(JSON.parse(require("node:fs").readFileSync(0)).services.frontend.healthcheck.test[1].replaceAll("$$", "$"))')
proxy=
upstream=
network=$(docker network create --internal "readiness-$$")
cleanup() {
  if [[ -n ${proxy:-} ]]; then docker stop "$proxy" >/dev/null; fi
  if [[ -n ${upstream:-} ]]; then docker stop "$upstream" >/dev/null; fi
  docker network rm "$network" >/dev/null
}
trap cleanup EXIT

# 只模拟后端，前端使用发布镜像内的 Nginx 配置和 Compose 原始检查命令。
upstream=$(docker run --rm -d --pull=never --network "$network" --network-alias backend \
  --entrypoint sh "$image" -ec '
    cat > /etc/nginx/conf.d/default.conf <<EOF
server {
    listen 8080;
    location = /api/health/ready {
        if (-f /tmp/down) { return 503 "NOT_READY"; }
        if (-f /tmp/fallback) { return 200 "<html>\nREADY\n</html>"; }
        return 200 "READY";
    }
    location / { return 404; }
}
EOF
    exec nginx -g "daemon off;"
  ')
proxy=$(docker run --rm -d --pull=never --network "$network" "$image")
for attempt in {1..10}; do
  if docker exec "$proxy" sh -ec "$check"; then break; fi
  sleep 1
done
docker exec "$proxy" sh -ec "$check"
for state in fallback down; do
  docker exec "$upstream" touch "/tmp/$state"
  if docker exec "$proxy" sh -ec "$check"; then
    echo "健康检查误判为就绪：$state" >&2
    exit 1
  fi
done
