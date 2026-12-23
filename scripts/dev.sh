#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export LC_ALL=C
run="$PWD/.run"
readiness_path='/api/health/ready'

# 记录启动时间，防止旧 PID 被其他进程复用。
start_time() {
  ps -p "$1" -o lstart= | sed 's/[[:space:]]*$//'
}

managed() {
  local file="$run/$1.pid" pid started
  [[ -s $file ]] || return 1
  read -r pid started < "$file" || return 1
  [[ $pid =~ ^[1-9][0-9]+$ && -n $started ]] || return 1
  [[ $(start_time "$pid") == "$started" ]]
}

assert_stopped() {
  if managed frontend || managed backend; then
    echo '开发服务仍在运行，请先 make stop。' >&2
    exit 1
  fi
}

stop_one() {
  local pid i
  managed "$1" || return 0
  read -r pid _ < "$run/$1.pid"
  kill -TERM "$pid" || return 1
  for ((i=0; i<40; i++)); do
    managed "$1" || { echo "$1 已停止"; return 0; }
    sleep 1
  done
  echo "$1 未在 40 秒内停止，请检查 PID $pid。" >&2
  return 1
}

stop_all() {
  local result=0
  stop_one frontend || result=1
  stop_one backend || result=1
  return "$result"
}

ready() {
  local port=8080 response
  if [[ $1 == frontend ]]; then
    port=5173
    curl -fsS --max-time 2 -o /dev/null "http://127.0.0.1:$port/" || return 1
  fi
  response=$(curl -fsS --max-time 2 -w ' %{http_code}' "http://127.0.0.1:$port$readiness_path") || return 1
  [[ $response == 'READY 200' ]]
}

launch() {
  local service=$1 workdir=$2 pid started i
  shift 2
  (cd "$workdir" && exec nohup "$@") </dev/null >>"$run/$service.log" 2>&1 &
  pid=$!
  started=$(start_time "$pid")
  printf '%s %s\n' "$pid" "$started" > "$run/$service.pid"
  for ((i=0; i<60; i++)); do
    managed "$service" || break
    if ready "$service" 2>/dev/null && managed "$service"; then
      echo "$service 就绪 (PID $pid)"
      return 0
    fi
    sleep 1
  done
  echo "启动失败，请检查 $run/$service.log" >&2
  return 1
}

case ${1:-} in
  start)
    mkdir -p "$run"
    mkdir "$run/starting" || { echo '已有启动任务，请检查 .run/starting。' >&2; exit 1; }
    trap 'rmdir "$run/starting"' EXIT
    assert_stopped
    for port in 8080 5173; do
      if (: >/dev/tcp/127.0.0.1/"$port") 2>/dev/null; then
        echo "端口 $port 已被占用。" >&2
        exit 1
      fi
    done
    [[ -x frontend/node_modules/.bin/vite ]] || { echo '请先 make setup。' >&2; exit 1; }
    # 仅后端运行时需要首位管理员的初始化凭据。
    (unset AGENTFOUNDRY_INITIAL_ADMIN_USERNAME AGENTFOUNDRY_INITIAL_ADMIN_PASSWORD; make backend)
    trap 'stop_all; rmdir "$run/starting"' EXIT
    trap 'exit 1' INT TERM
    launch backend . java -jar "$PWD"/target/agentfoundry-backend-*.jar \
      --server.address=127.0.0.1 --server.port=8080 \
      --agentfoundry.auth.local-development=true \
      "--spring.flyway.enabled=${MIGRATE:-false}" \
      '--spring.config.additional-location=optional:file:./.env[.properties],optional:file:./src/main/resources/application-local.yml'
    unset AGENTFOUNDRY_INITIAL_ADMIN_USERNAME AGENTFOUNDRY_INITIAL_ADMIN_PASSWORD
    launch frontend frontend node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort
    trap 'rmdir "$run/starting"' EXIT
    echo 'http://127.0.0.1:5173'
    ;;
  stop) stop_all ;;
  assert-stopped) assert_stopped ;;
  status)
    for name in backend frontend; do
      if ! managed "$name"; then echo "$name 未由脚本运行"
      elif ready "$name" 2>/dev/null; then echo "$name 就绪"
      else echo "$name 运行中，接口未就绪"; fi
    done
    ;;
  *) echo '用法：dev.sh start|stop|status' >&2; exit 2 ;;
esac
