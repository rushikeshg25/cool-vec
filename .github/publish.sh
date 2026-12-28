#!/usr/bin/env bash
set -euo pipefail
[[ "$CHECKS" == success && "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]
revision="$IMAGE:$GITHUB_SHA"
case "$GITHUB_REF" in
  refs/heads/main) tags=(main latest) ;;
  refs/tags/v*)
    version="${GITHUB_REF#refs/tags/v}"
    [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-][a-zA-Z0-9.-]+)?$ ]]
    tags=("$version") ;;
  *) exit 1 ;;
esac

# Retry an interrupted promotion from the existing immutable image.
if ! info=$(docker buildx imagetools inspect "$revision" 2>&1); then
  case "$info" in
    *"not found"*|*"manifest unknown"*) ;;
    *) echo "Cannot check revision tag" >&2; exit 1 ;;
  esac
  docker buildx build --platform linux/amd64 --push -t "$revision" \
    --label "org.opencontainers.image.revision=$GITHUB_SHA" .
fi
digest=$(docker buildx imagetools inspect "$revision" | awk '$1=="Digest:" && !seen++ {print $2}')
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
for tag in "${tags[@]}"; do
  if [[ "$GITHUB_REF" == refs/heads/main ]]; then
    current=$(gh api "repos/$GITHUB_REPOSITORY/commits/main" --jq .sha)
    if [[ "$current" != "$GITHUB_SHA" ]]; then
      echo "Skipping superseded revision"
      exit 0
    fi
  fi
  docker buildx imagetools create -t "$IMAGE:$tag" "$IMAGE@$digest"
done
