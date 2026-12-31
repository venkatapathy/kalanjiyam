# shellcheck shell=bash
# Production deploy pipeline, shared by deploy.sh (manual) and deploy-ci.sh (CI)
# so that both get the same retries, checks and rollback. Source it; don't run it.
#
# Callers set PROJECT, COMPOSE_FILE, ENV_FILE and REPO_ROOT.

APP_SERVICES=(
    kalanjiyam-web
    kalanjiyam-celery
    kalanjiyam-celery-pdf
    kalanjiyam-celery-ocr
    kalanjiyam-celery-translation
    kalanjiyam-celery-batch
    kalanjiyam-celery-metadata
)
INFRA_SERVICES=(kalanjiyam-db kalanjiyam-redis kalanjiyam-versitygw kalanjiyam-search)

RETRY_ATTEMPTS="${RETRY_ATTEMPTS:-6}"
RETRY_DELAY="${RETRY_DELAY:-10}"           # seconds; doubles each time, up to 120
BUILD_TIMEOUT="${BUILD_TIMEOUT:-1200}"     # seconds, per build attempt
VERIFY_TIMEOUT="${VERIFY_TIMEOUT:-180}"    # seconds for all services to pass
SETTLE_SECONDS="${SETTLE_SECONDS:-20}"     # then watch for crash loops this long

# Last image that passed verification. Prod-only: kalanjiyam-rel:latest is also
# written by the local and staging scripts, so it can point at another branch.
CURRENT_TAG="${CURRENT_TAG:-kalanjiyam-prod:current}"

# Failures worth retrying. Anything else (bad lockfile, compile error) fails at once.
NETWORK_ERRORS='HTTP response to HTTPS client|TLS|SSL|handshake|wrong version number'
NETWORK_ERRORS+='|connection (reset|refused|timed out|closed)|could not connect|i/o timeout'
NETWORK_ERRORS+='|unexpected EOF|temporary failure|could not resolve|no such host'
NETWORK_ERRORS+='|failed to (fetch|download)|unable to fetch|error sending request'
NETWORK_ERRORS+='|ECONNRESET|ECONNREFUSED|ETIMEDOUT|EAI_AGAIN|EPROTO|ENOTFOUND|socket hang up|network'
NETWORK_ERRORS+='|(429|500|502|503|504) (Too Many|Internal|Bad Gateway|Service Unavailable|Gateway)'
NETWORK_ERRORS+='|toomanyrequests|curl: \([0-9]+\)'

log()  { echo "[$(date +%H:%M:%S)] $*"; }
fail() { log "ERROR: $*" >&2; return 1; }

compose() {
    docker compose --env-file "${ENV_FILE}" -p "${PROJECT}" -f "${COMPOSE_FILE}" "$@"
}

# retry <description> <command...>: retries network failures with backoff.
retry() {
    local what="$1" attempt delay="${RETRY_DELAY}" out rc
    shift
    out="$(mktemp)"
    for ((attempt = 1; ; attempt++)); do
        log "${what} (attempt ${attempt}/${RETRY_ATTEMPTS})"
        rc=0
        "$@" 2>&1 | tee "${out}" || rc="${PIPESTATUS[0]}"
        if ((rc == 0)); then
            rm -f "${out}"
            return 0
        fi
        # 124 is `timeout` expiring, i.e. a stalled download.
        if ((rc != 124)) && ! tail -n 60 "${out}" | grep -qiE "${NETWORK_ERRORS}"; then
            rm -f "${out}"
            fail "${what} failed (exit ${rc}); not a network error, so not retrying"
            return 1
        fi
        if ((attempt >= RETRY_ATTEMPTS)); then
            rm -f "${out}"
            fail "${what} still failing after ${attempt} attempts"
            return 1
        fi
        log "${what} hit a network error; retrying in ${delay}s"
        sleep "${delay}"
        delay=$((delay * 2 > 120 ? 120 : delay * 2))
    done
}

load_env() {
    local var required=(SECRET_KEY SQLALCHEMY_DATABASE_URI FLASK_UPLOAD_FOLDER
                        POSTGRES_PASSWORD KALANJIYAM_BOT_PASSWORD)
    [[ -f "${ENV_FILE}" ]] || { fail "${ENV_FILE} not found (copy .env.example and fill it in)"; return 1; }
    set -a
    # shellcheck disable=SC1090
    source "${ENV_FILE}"
    set +a
    if [[ "${STORAGE_BACKEND:-s3}" == "s3" ]]; then
        required+=(S3_ACCESS_KEY_ID S3_SECRET_ACCESS_KEY)
    fi
    for var in "${required[@]}"; do
        [[ -n "${!var:-}" ]] || { fail "${var} is not set in .env"; return 1; }
    done
    [[ "${FLASK_ENV:-}" == "production" ]] || { fail "FLASK_ENV must be 'production' in .env"; return 1; }
    [[ "${APPLICATION_URL_PREFIX:-}" == "/kalanjiyam" ]] || {
        fail "APPLICATION_URL_PREFIX must be '/kalanjiyam' in .env"; return 1; }
    log "✔ .env OK"
}

# Only one deploy at a time from this account.
take_lock() {
    exec 9>"${HOME}/.${PROJECT}-deploy.lock"
    flock -n 9 || { fail "another ${PROJECT} deploy is already running"; return 1; }
}

# Layers that completed are cached, so a retry resumes where the last one broke.
build_image() {
    local image="$1"
    local args=(build -t "${image}" -f "${REPO_ROOT}/build/containers/Dockerfile.final")
    [[ -z "${NO_CACHE:-}" ]] || args+=(--no-cache)
    retry "Building ${image}" timeout "${BUILD_TIMEOUT}" docker "${args[@]}" "${REPO_ROOT}" || return 1
    check_image "${image}"
}

# Catches an image that built but is incomplete, before production is touched.
check_image() {
    docker run --rm --network none "$1" sh -ec '
        for tool in gunicorn celery alembic; do
            command -v "$tool" >/dev/null || { echo "missing: $tool"; exit 1; }
        done
        for asset in style.css main.js; do
            test -s "kalanjiyam/static/gen/$asset" || { echo "missing asset: $asset"; exit 1; }
        done
        python -c "import kalanjiyam, kalanjiyam.database, celery, flask"
    ' || { fail "image $1 is incomplete"; return 1; }
    log "✔ Image $1 is complete"
}

start_infra() {
    retry "Starting infrastructure" compose up -d "${INFRA_SERVICES[@]}" || return 1
    local i
    for ((i = 0; i < 60; i++)); do
        # -h: the first-boot init server listens on the socket only, not on TCP.
        if compose exec -T kalanjiyam-db pg_isready -q -h 127.0.0.1 -U kalanjiyam; then
            log "✔ Postgres is ready"
            return 0
        fi
        sleep 1
    done
    fail "Postgres did not become ready within 60s"
}

run_in_image() {
    docker run --rm \
        --network "${PROJECT}_default" \
        --env-file "${ENV_FILE}" \
        -e FLASK_ENV=production \
        -e REDIS_URL=redis://kalanjiyam-redis:6379/0 \
        -e SQLALCHEMY_DATABASE_URI="postgresql://kalanjiyam:${POSTGRES_PASSWORD}@kalanjiyam-db/kalanjiyam" \
        "${KALANJIYAM_IMAGE}" "$@"
}

run_migrations() {
    log "Applying migrations"
    run_in_image alembic upgrade head || { fail "migrations failed"; return 1; }
    log "Seeding lookup tables"
    run_in_image python -m kalanjiyam.seed.lookup || { fail "seeding failed"; return 1; }
    log "✔ Database is up to date"
}

container_id() { compose ps -a -q "$1" 2>/dev/null | head -n 1; }

# The image production should be on: what web runs now, else the last good one.
current_image() {
    local id
    id="$(KALANJIYAM_IMAGE="${KALANJIYAM_IMAGE:-unused}" container_id kalanjiyam-web)"
    if [[ -n "${id}" ]]; then
        docker inspect -f '{{.Config.Image}}' "${id}"
    elif docker image inspect "${CURRENT_TAG}" >/dev/null 2>&1; then
        echo "${CURRENT_TAG}"
    fi
}

# Every service is running, app services are on KALANJIYAM_IMAGE, none restarted.
check_containers() {
    local svc id state image restarts want
    want="$(docker image inspect -f '{{.Id}}' "${KALANJIYAM_IMAGE}")" || return 1
    for svc in "${INFRA_SERVICES[@]}" "${APP_SERVICES[@]}"; do
        id="$(container_id "${svc}")"
        [[ -n "${id}" ]] || { echo "${svc}: no container"; return 1; }
        read -r state restarts image < <(
            docker inspect -f '{{.State.Status}} {{.RestartCount}} {{.Image}}' "${id}")
        [[ "${state}" == "running" ]] || { echo "${svc}: ${state}"; return 1; }
        if [[ " ${APP_SERVICES[*]} " == *" ${svc} "* ]]; then
            [[ "${image}" == "${want}" ]] || { echo "${svc}: still on another image"; return 1; }
            [[ "${restarts}" == "0" ]] || { echo "${svc}: crashed and restarted ${restarts}x"; return 1; }
        fi
    done
}

# Runs inside web, so it uses the network and settings the app itself uses.
check_app() {
    local svc id workers=()
    for svc in "${APP_SERVICES[@]}"; do
        [[ "${svc}" == kalanjiyam-celery* ]] || continue
        id="$(container_id "${svc}")"
        workers+=("${svc}=$(docker inspect -f '{{.Config.Hostname}}' "${id}")")
    done
    timeout 90 docker compose --env-file "${ENV_FILE}" -p "${PROJECT}" -f "${COMPOSE_FILE}" \
        exec -T kalanjiyam-web python - "${workers[@]}" <<'PY'
import json, os, subprocess, sys, urllib.error, urllib.request


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


def web():
    status, _ = get("http://127.0.0.1:5000/kalanjiyam/")
    assert status == 200, f"home page returned {status}"


def database():
    def revisions(cmd):
        out = subprocess.run(["alembic", cmd], capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr.strip()[-300:]
        return {line.split()[0] for line in out.stdout.splitlines() if line.strip()}

    current, heads = revisions("current"), revisions("heads")
    assert current == heads, f"schema at {current}, code expects {heads}"


def search():
    _, body = get(os.environ["OPENSEARCH_URL"] + "/_cluster/health")
    status = json.loads(body)["status"]
    assert status in ("green", "yellow"), f"cluster is {status}"


def storage():
    if os.environ.get("STORAGE_BACKEND", "s3") != "s3":
        return
    # Unsigned, so 403 is the healthy answer; this only proves it is serving.
    status, _ = get(os.environ["S3_ENDPOINT_URL"])
    assert status < 500, f"gateway returned {status}"


def workers():
    from kalanjiyam.tasks import app

    replies = app.control.inspect(timeout=10).ping() or {}
    online = {name.split("@", 1)[1] for name in replies}
    missing = [s for s, host in (a.split("=") for a in sys.argv[1:]) if host not in online]
    assert not missing, "not responding: " + ", ".join(missing)


ok = True
for check in (web, database, search, storage, workers):
    try:
        check()
        print(f"  ok    {check.__name__}")
    except Exception as e:
        ok = False
        print(f"  FAIL  {check.__name__}: {e}")
sys.exit(not ok)
PY
}

verify() {
    local deadline=$((SECONDS + VERIFY_TIMEOUT)) out
    log "Verifying services (up to ${VERIFY_TIMEOUT}s)"
    until out="$(check_containers 2>&1 && check_app 2>&1)"; do
        if ((SECONDS >= deadline)); then
            echo "${out}"
            fail "services did not pass verification within ${VERIFY_TIMEOUT}s"
            return 1
        fi
        sleep 5
    done
    echo "${out}"
    sleep "${SETTLE_SECONDS}"
    out="$(check_containers 2>&1)" || { echo "${out}"; fail "a service failed after starting"; return 1; }
    log "✔ All ${#APP_SERVICES[@]} app and ${#INFRA_SERVICES[@]} infrastructure services verified"
}

start_app() {
    log "Starting app services on ${KALANJIYAM_IMAGE}"
    compose up -d --no-deps "${APP_SERVICES[@]}"
}

show_failures() {
    compose ps -a || true
    compose logs --no-color --tail 40 "${APP_SERVICES[@]}" || true
}

# deploy <image>: infrastructure, migrations, app, verification. If the app
# doesn't verify, goes back to the previous image and still returns failure.
# Migrations are not reversed.
deploy() {
    local image="$1" previous
    previous="$(current_image)"
    log "Current image: ${previous:-none}"
    export KALANJIYAM_IMAGE="${image}"

    start_infra || return 1
    run_migrations || { log "App services were not changed"; return 1; }

    if start_app && verify; then
        docker tag "${image}" "${CURRENT_TAG}"
        log "✔ Deployed ${image}"
        return 0
    fi

    show_failures
    if [[ -z "${previous}" ]] || ! docker image inspect "${previous}" >/dev/null 2>&1 ||
        [[ "$(docker image inspect -f '{{.Id}}' "${previous}")" == "$(docker image inspect -f '{{.Id}}' "${image}")" ]]; then
        fail "deploy failed and there is no earlier image to go back to"
        return 1
    fi
    log "Rolling back to ${previous} (migrations are kept)"
    export KALANJIYAM_IMAGE="${previous}"
    # The old code doesn't know newer migrations, so check containers only.
    if start_app && sleep "${SETTLE_SECONDS}" && check_containers; then
        fail "deploy of ${image} failed; ${previous} is running again"
    else
        fail "deploy of ${image} failed AND the rollback to ${previous} failed; needs attention now"
    fi
    return 1
}
