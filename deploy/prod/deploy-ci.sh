#!/usr/bin/env bash
# CI entry point (.github/workflows/deploy.yml). The steps live in lib.sh.
#
#   KALANJIYAM_IMAGE=<tag> deploy-ci.sh build    # build and check the image
#   KALANJIYAM_IMAGE=<tag> deploy-ci.sh deploy   # migrate, start, verify
set -Eeuo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/deploy/prod/docker-compose.yml"
ENV_FILE="/home/pranav/kalanjiyam/.env"
PROJECT="kalanjiyam-prod"

: "${KALANJIYAM_IMAGE:?Missing KALANJIYAM_IMAGE}"
IMAGE="$KALANJIYAM_IMAGE"

# shellcheck source=deploy/prod/lib.sh
source "$REPO_ROOT/deploy/prod/lib.sh"

case "${1:-deploy}" in
  build)
    build_image "$IMAGE"
    ;;
  deploy)
    load_env
    take_lock
    deploy "$IMAGE"
    ;;
  *)
    echo "Usage: $0 [build|deploy]"
    exit 1
    ;;
esac
