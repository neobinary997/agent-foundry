#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

jars=(target/backend-*.jar)
if [[ ${#jars[@]} != 1 || ! -s ${jars[0]} ]]; then
  echo '需要唯一的后端 JAR，请检查 target。' >&2
  exit 1
fi
entries=$(jar tf "${jars[0]}")
if grep -Eq '(^|/)(application-local\.[^/]+|\.env(\.[^/]+)?)$' <<< "$entries"; then
  echo 'JAR 含本地配置，停止打包。' >&2
  exit 1
fi
for item in application.yml db/check-vector.sql db/postgresql/V1__init.sql db/postgresql/V2__model_types.sql \
    db/postgresql/V3__knowledge.sql db/postgresql/V4__agent_knowledge.sql db/postgresql/V5__chunking_strategy.sql \
    db/postgresql/V6__agent_knowledge_mode.sql db/postgresql/V7__mcp_tools_count.sql \
    db/postgresql/V8__skills.sql mapper/SkillMapper.xml mapper/ChannelMapper.xml com/agentfoundry/Application.class; do
  grep -Fxq "BOOT-INF/classes/$item" <<< "$entries" || { echo "JAR 缺少 $item" >&2; exit 1; }
done
echo "JAR 校验通过 · ${jars[0]}"
