#!/usr/bin/env bash
set -euo pipefail
: "${GITHUB_REPOSITORY:?}"
: "${GITHUB_SHA:?}"
: "${GH_TOKEN:?}"
: "${QUALIFIED_IMAGE_REF:?}"
current=$(gh api "repos/$GITHUB_REPOSITORY/commits/main" --jq .sha)
if [[ "$current" != "$GITHUB_SHA" ]]; then
  echo 'Superseded qualified build retained; latest tag unchanged'
  exit 0
fi
image=$(docker image inspect "$QUALIFIED_IMAGE_REF" --format '{{.Id}}')
[[ "$(docker image inspect "$image" --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}')" = "$GITHUB_SHA" ]]
export DOCKER_CONFIG=$(mktemp -d "$RUNNER_TEMP/edge-channel-login.XXXXXX")
repository="ghcr.io/${GITHUB_REPOSITORY,,}/runtime"
channel="$repository:latest"
trap 'docker image rm "$channel" >/dev/null 2>&1 || true; rm -rf -- "$DOCKER_CONFIG"' EXIT
printf '%s' "$GH_TOKEN" | docker login ghcr.io -u "$GITHUB_ACTOR" --password-stdin
docker tag "$image" "$channel"
docker push "$channel"
candidate="$repository:sha-$GITHUB_SHA"
docker buildx imagetools create --prefer-index=false --tag "$candidate" "$channel"
[[ "$(docker buildx imagetools inspect "$candidate" --format '{{.Manifest.Digest}}')" = \
  "$(docker buildx imagetools inspect "$channel" --format '{{.Manifest.Digest}}')" ]]
docker pull "$channel"
[[ "$(docker image inspect "$channel" --format '{{.Id}}')" = "$image" ]]
[[ "$(docker image inspect "$channel" --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}')" = "$GITHUB_SHA" ]]
echo "$channel tracks qualified main $GITHUB_SHA" >> "$GITHUB_STEP_SUMMARY"