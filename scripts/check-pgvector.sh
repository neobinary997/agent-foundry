#!/usr/bin/env bash
set +x
set -euo pipefail
cd "$(dirname "$0")/.."

database=
cleanup() {
  if [[ -n $database ]]; then docker rm -fv "$database" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
trap 'exit 1' INT TERM

if ! docker image inspect pgvector/pgvector:pg17 >/dev/null 2>&1; then
  docker pull pgvector/pgvector:pg17
fi

# 所有凭据仅用于本次隔离测试。
export POSTGRES_DB=knowledge_test
export DB_USERNAME=knowledgetest
DB_PASSWORD=$(openssl rand -hex 24)
POSTGRES_PASSWORD=$(openssl rand -hex 24)
export DB_PASSWORD POSTGRES_PASSWORD

database=$(docker create --pull=never --publish 127.0.0.1::5432 \
  --mount "type=bind,source=$PWD/postgres-init.sql,target=/docker-entrypoint-initdb.d/10-init.sql,readonly" \
  --env POSTGRES_DB --env POSTGRES_PASSWORD --env DB_USERNAME --env DB_PASSWORD \
  pgvector/pgvector:pg17)
docker start "$database" >/dev/null

ready=
for ((attempt=0; attempt<120; attempt++)); do
  if docker exec "$database" pg_isready -q -h 127.0.0.1 -U postgres -d "$POSTGRES_DB"; then
    result=$(docker exec -i "$database" sh -ec '
      export PGPASSWORD="$DB_PASSWORD"
      exec psql -XAt -v ON_ERROR_STOP=1 -h 127.0.0.1 -U "$DB_USERNAME" -d "$POSTGRES_DB"
    ' <<'SQL' 2>/dev/null || true
SELECT NOT rolsuper AND ('[1,2]'::vector <-> '[4,6]'::vector) = 5
FROM pg_roles WHERE rolname = current_user;
SQL
    )
    if [[ $result == t ]]; then
      ready=1
      break
    fi
  fi
  if [[ $(docker inspect --format '{{.State.Running}}' "$database") != true ]]; then
    echo 'pgvector 容器提前退出' >&2
    exit 1
  fi
  sleep 1
done

[[ -n $ready ]] || {
  echo 'pgvector 测试数据库未在超时前就绪或角色权限验证失败' >&2
  exit 1
}

binding=$(docker port "$database" 5432/tcp | head -n 1)
[[ $binding =~ ^127\.0\.0\.1:([0-9]+)$ ]] || {
  echo 'pgvector 端口映射异常' >&2
  exit 1
}
port=${BASH_REMATCH[1]}

report=target/surefire-reports/TEST-com.agentfoundry.knowledge.KnowledgePostgresTest.xml
rm -f "$report"

export TEST_PGVECTOR_URL="jdbc:postgresql://127.0.0.1:${port}/knowledge_test"
export TEST_PGVECTOR_USER="$DB_USERNAME"
export TEST_PGVECTOR_PASSWORD="$DB_PASSWORD"

mvn -B -ntp -Dtest=KnowledgePostgresTest -DfailIfNoTests=true test

[[ -s $report ]] || {
  echo '未生成 KnowledgePostgresTest 测试报告' >&2
  exit 1
}
header=$(grep -m 1 '<testsuite ' "$report" || true)
tests=$(sed -n 's/.* tests="\([0-9][0-9]*\)".*/\1/p' <<< "$header")
skipped=$(sed -n 's/.* skipped="\([0-9][0-9]*\)".*/\1/p' <<< "$header")
failures=$(sed -n 's/.* failures="\([0-9][0-9]*\)".*/\1/p' <<< "$header")
errors=$(sed -n 's/.* errors="\([0-9][0-9]*\)".*/\1/p' <<< "$header")

if [[ -z $tests || $tests -le 0 || ${skipped:-1} -ne 0 || ${failures:-1} -ne 0 || ${errors:-1} -ne 0 ]]; then
  echo "KnowledgePostgresTest 未完整执行：tests=${tests:-?} skipped=${skipped:-?} failures=${failures:-?} errors=${errors:-?}" >&2
  exit 1
fi

echo "pgvector 知识库集成测试通过 · ${tests} 个用例"
