#!/usr/bin/env bash
set -euo pipefail

# JRE 镜像没有 HTTP 客户端。HTTP/1.0 关闭连接后读取完整正文，避免把 HTML 回退页判为就绪。
fetch() {
  local response
  exec 3<>/dev/tcp/127.0.0.1/8080
  printf 'GET %s HTTP/1.0\r\nHost: 127.0.0.1:8080\r\nConnection: close\r\n\r\n' "$1" >&3
  response=$(cat <&3)
  exec 3>&-
  [[ $response == HTTP/1.?' 200 '* && $response == *$'\r\n\r\n'* ]]
  body=${response#*$'\r\n\r\n'}
}

fetch /api/health/ready
[[ $body == READY ]]
fetch /
[[ $body == *'<div id="root">'* ]]
