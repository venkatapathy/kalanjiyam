#!/bin/bash
# Full production deployment for siddhasagaram.in/kalanjiyam
#
# Usage:
#   ./deploy/prod/deploy.sh          # build + start all services
#   ./deploy/prod/deploy.sh migrate  # run DB migrations only
#   ./deploy/prod/deploy.sh verify   # check the running services, change nothing
#   ./deploy/prod/deploy.sh restart  # recreate services on the current image
#   ./deploy/prod/deploy.sh stop     # stop all services
#   ./deploy/prod/deploy.sh logs     # tail logs
#
# The steps live in lib.sh, shared with deploy-ci.sh. Network failures are
# retried, and a deploy that fails verification goes back to the previous image
# and exits non-zero. Set NO_CACHE=1 to rebuild every layer.
#
# Prerequisites:
#   - .env file exists in the repo root (copy .env.example and fill in values)
#   - Docker + Docker Compose installed
#   - Nginx config at deploy/prod/nginx.conf included in siddhasagaram.in server block
#
# Required .env values for production:
#   FLASK_ENV=production
#   APPLICATION_URL_PREFIX=/kalanjiyam
#   SECRET_KEY=<strong random string>
#   SQLALCHEMY_DATABASE_URI=postgresql://kalanjiyam:<pass>@kalanjiyam-db/kalanjiyam
#   FLASK_UPLOAD_FOLDER=/srv/kalanjiyam/uploads
#   SENTRY_DSN=<your sentry dsn>
#   SENTRY_BROWSER_DSN=<optional: separate DSN for browser JS errors; defaults to SENTRY_DSN>
#   KALANJIYAM_BOT_PASSWORD=<strong random string>
#   POSTGRES_PASSWORD=<strong random string>
#   REDIS_URL=redis://kalanjiyam-redis:6379/0
#   KALANJIYAM_HOST_IP=127.0.0.1
#   KALANJIYAM_HOST_PORT=5000
#
# Storage (S3-compatible, served by the bundled Versity Gateway):
#   STORAGE_BACKEND=s3
#   S3_BUCKET=uploads
#   S3_ACCESS_KEY_ID=<strong random string>
#   S3_SECRET_ACCESS_KEY=<strong random string>
# Set STORAGE_BACKEND=local to keep the legacy direct-filesystem mode.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
COMPOSE_FILE="${SCRIPT_DIR}/docker-compose.yml"
ENV_FILE="${REPO_ROOT}/.env"
PROJECT="kalanjiyam-prod"

# shellcheck source=deploy/prod/lib.sh
source "${SCRIPT_DIR}/lib.sh"
cd "${REPO_ROOT}"

image_name() {
    local branch
    branch="$(git rev-parse --abbrev-ref HEAD | sed 's#[^A-Za-z0-9_.-]#-#g')"
    echo "kalanjiyam:v0.1-${branch}-$(git rev-parse --short HEAD)"
}

use_current_image() {
    KALANJIYAM_IMAGE="$(current_image)"
    [[ -n "${KALANJIYAM_IMAGE}" ]] || { fail "no deployed image found; run a full deploy first"; exit 1; }
    export KALANJIYAM_IMAGE
}

CMD="${1:-deploy}"

case "${CMD}" in
  deploy)
    load_env
    take_lock
    mkdir -p "${KALANJIYAM_DATA_DIR:-${HOME}/kalanjiyam-data}/uploads"
    IMAGE="$(image_name)"
    build_image "${IMAGE}"
    deploy "${IMAGE}"
    echo ""
    echo "✔  Kalanjiyam is running at https://siddhasagaram.in/kalanjiyam"
    echo "   Logs: ./deploy/prod/deploy.sh logs"
    echo "   Stop: ./deploy/prod/deploy.sh stop"
    ;;

  migrate)
    load_env
    take_lock
    KALANJIYAM_IMAGE="$(image_name)"
    export KALANJIYAM_IMAGE
    build_image "${KALANJIYAM_IMAGE}"
    start_infra
    run_migrations
    ;;

  verify)
    load_env
    use_current_image
    verify
    ;;

  stop)
    load_env
    take_lock
    use_current_image
    docker tag "${KALANJIYAM_IMAGE}" "${CURRENT_TAG}"  # so `restart` can find it
    compose stop
    compose rm -f
    log "✔ Services stopped"
    ;;

  restart)
    load_env
    take_lock
    use_current_image
    start_infra
    start_app
    verify
    ;;

  logs)
    load_env
    use_current_image
    compose logs -f
    ;;

  *)
    echo "Usage: $0 [deploy|migrate|verify|stop|restart|logs]"
    exit 1
    ;;
esac
