#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

case "$GITHUB_REF" in
  refs/heads/main) tag=latest ;;
  refs/tags/v*) tag=$GITHUB_REF_NAME ;;
  *) echo '仅允许 main 或版本标签发布镜像。' >&2; exit 2 ;;
esac

owner=$(echo "$GITHUB_REPOSITORY_OWNER" | tr '[:upper:]' '[:lower:]')
for service in backend frontend; do
  image="ghcr.io/$owner/agent-foundry-$service"
  docker buildx build --target "$service" --platform linux/amd64,linux/arm64 \
    --label "org.opencontainers.image.source=$GITHUB_SERVER_URL/$GITHUB_REPOSITORY" \
    --label "org.opencontainers.image.revision=$GITHUB_SHA" \
    --tag "$image:sha-$GITHUB_SHA" --push .
  docker buildx imagetools inspect --raw "$image:sha-$GITHUB_SHA" |
    jq -e '[.manifests[].platform | select(.os == "linux") | .architecture] | contains(["amd64","arm64"])'
done

# 两个镜像均通过架构检查后再更新对外标签。
for service in backend frontend; do
  image="ghcr.io/$owner/agent-foundry-$service"
  docker buildx imagetools create --tag "$image:$tag" "$image:sha-$GITHUB_SHA"
  docker buildx imagetools inspect "$image:$tag"
done
