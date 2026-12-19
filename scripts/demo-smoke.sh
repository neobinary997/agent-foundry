#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

check_demo() {
    curl -fsS http://localhost:18090/ready >/dev/null
    curl -fsS http://localhost:18090/ >/dev/null
    docker compose exec -T api python - "$@" < scripts/demo_smoke.py
}

core=$(docker compose config --services | LC_ALL=C sort)
if [ "$core" != "$(printf 'api\ninit-db-access\nqueue-db')" ]; then
    echo "Expected only the API, database and one-time initializer" >&2
    exit 1
fi
docker compose --profile demo down
docker compose up -d --build --wait --wait-timeout 120
first=$(check_demo)
docker compose --profile demo up -d --build --wait --wait-timeout 120
second=$(check_demo --lab)
docker compose --profile demo down
docker compose up -d --wait --wait-timeout 120
third=$(check_demo)
if [ "$first" != "$second" ] || [ "$first" != "$third" ]; then
    echo "Demo changed after switching profiles or restarting" >&2
    exit 1
fi
echo "Core → demo → core preserved the example report"
