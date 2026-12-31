#!/usr/bin/env bash
set +x
set -euo pipefail
cd "$(dirname "$0")/.."

image=${1:?用法：bash scripts/check-readiness.sh APP_IMAGE}
[[ $# -eq 1 ]] || { echo '参数过多' >&2; exit 1; }
network=
database=
app=
cleanup() {
  if [[ -n $app ]]; then docker rm -fv "$app" >/dev/null 2>&1 || true; fi
  if [[ -n $database ]]; then docker rm -fv "$database" >/dev/null 2>&1 || true; fi
  if [[ -n $network ]]; then docker network rm "$network" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
trap 'exit 1' INT TERM

# 所有凭据仅用于本次隔离测试。
export DB_USERNAME=smoketest
DB_PASSWORD=$(openssl rand -hex 24)
POSTGRES_PASSWORD=$(openssl rand -hex 24)
CRYPTO_KEY=$(openssl rand -base64 32)
INITIAL_ADMIN_PASSWORD=$(openssl rand -hex 24)
export DB_PASSWORD POSTGRES_PASSWORD CRYPTO_KEY INITIAL_ADMIN_PASSWORD
export POSTGRES_DB=smoketest INITIAL_ADMIN_USERNAME=smoketest
export DB_URL='jdbc:postgresql://database:5432/smoketest'
export SPRING_FLYWAY_ENABLED=true
suffix=$(openssl rand -hex 8)
network=$(docker network create "readiness-$suffix")
database=$(docker create --pull=never --network "$network" --network-alias database \
  --mount "type=bind,source=$PWD/postgres-init.sql,target=/docker-entrypoint-initdb.d/10-init.sql,readonly" \
  --env POSTGRES_DB --env POSTGRES_PASSWORD --env DB_USERNAME --env DB_PASSWORD pgvector/pgvector:pg17)
docker start "$database" >/dev/null
for ((attempt=0; attempt<120; attempt++)); do
  if docker exec "$database" pg_isready -q -h 127.0.0.1 -U postgres -d "$POSTGRES_DB"; then break; fi
  sleep 1
done
result=$(docker exec -i "$database" sh -ec '
  export PGPASSWORD="$DB_PASSWORD"
  exec psql -XAt -v ON_ERROR_STOP=1 -h 127.0.0.1 -U "$DB_USERNAME" -d "$POSTGRES_DB"
' <<'SQL'
SELECT NOT rolsuper AND ('[1,2]'::vector <-> '[4,6]'::vector) = 5
FROM pg_roles WHERE rolname = current_user;
SQL
)
[[ $result == t ]] || {
  echo '数据库应用角色或 pgvector 验证失败' >&2
  exit 1
}

app=$(docker create --pull=never --network "$network" --publish 127.0.0.1::8080 \
  --env DB_URL --env DB_USERNAME --env DB_PASSWORD --env CRYPTO_KEY \
  --env INITIAL_ADMIN_USERNAME --env INITIAL_ADMIN_PASSWORD --env SPRING_FLYWAY_ENABLED "$image")
docker start "$app" >/dev/null
wait_healthy() {
  local container=$1 health= attempt
  for ((attempt=0; attempt<240; attempt++)); do
    health=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$container")
    if [[ $health == healthy ]]; then return; fi
    if [[ $(docker inspect --format '{{.State.Running}}' "$container") != true ]]; then
      echo '容器提前退出' >&2
      exit 1
    fi
    sleep 1
  done
  echo '容器健康检查超时' >&2
  exit 1
}
wait_healthy "$app"
binding=$(docker port "$app" 8080/tcp)
[[ $binding =~ ^127\.0\.0\.1:[0-9]+$ ]] || { echo '应用端口映射异常' >&2; exit 1; }
base="http://$binding"

request() {
  curl --noproxy '*' -sS --max-time 8 -w '%{http_code}' "$base$1"
}
expect_response() {
  local response=$1 status=$2 body=$3
  [[ ${response: -3} == "$status" && ${response%???} == "$body" ]] || {
    echo 'HTTP 响应不符合预期' >&2
    exit 1
  }
}
expect_response "$(request /api/health/ready)" 200 READY
home=$(request /)
[[ ${home: -3} == 200 && ${home%???} == *'<div id="root">'* ]] || {
  echo '首页异常' >&2
  exit 1
}
for page in login change-password providers models knowledge-bases skills mcp-servers channels agents playground runs users login-logs; do
  expect_response "$(request "/$page")" 200 "${home%???}"
done
asset=$(printf '%s\n' "${home%???}" | sed -n 's/.*src="\([^"]*\.js\)".*/\1/p' | head -n 1)
[[ $asset == /assets/* ]] || { echo '未找到前端 JS 资源' >&2; exit 1; }
js=$(request "$asset")
[[ ${js: -3} == 200 && ${js%???} != *'<!doctype html>'* ]] || {
  echo '前端 JS 资源异常' >&2
  exit 1
}
missing=$(request /assets/missing.js)
[[ ${missing: -3} == 404 ]] || { echo '缺失的资源未返回 404' >&2; exit 1; }
for path in /api/admin/providers /api/unknown; do
  api=$(request "$path")
  [[ ${api: -3} == 401 && $api == *UNAUTHENTICATED* ]] || { echo "匿名请求 $path 未返回认证错误" >&2; exit 1; }
done

node scripts/check-postgres.mjs "$base"

docker stop "$database" >/dev/null
expect_response "$(request /api/health/ready)" 503 NOT_READY
for ((attempt=0; attempt<100; attempt++)); do
  health=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$app")
  if [[ $health == unhealthy ]]; then break; fi
  sleep 1
done
[[ $health == unhealthy ]] || { echo '数据库停止后健康检查未失败' >&2; exit 1; }
echo '集成冒烟检查通过'
