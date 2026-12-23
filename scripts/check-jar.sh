#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

jars=(backend/target/agentfoundry-backend-*.jar)
if [[ ${#jars[@]} != 1 || ! -s ${jars[0]} ]]; then
  echo '需要唯一的后端 JAR，请检查 backend/target。' >&2
  exit 1
fi
entries=$(jar tf "${jars[0]}")
if grep -Eq '(^|/)(application-local\.[^/]+|\.env(\.[^/]+)?)$' <<< "$entries"; then
  echo 'JAR 含本地配置，停止打包。' >&2
  exit 1
fi
for item in application.yml db/migration/V1__init.sql db/migration/V2__auth_and_playground_ownership.sql \
    mapper/ChannelMapper.xml com/agentfoundry/AgentFoundryApplication.class; do
  grep -Fxq "BOOT-INF/classes/$item" <<< "$entries" || { echo "JAR 缺少 $item" >&2; exit 1; }
done
echo "JAR 校验通过 · ${jars[0]}"
