#!/usr/bin/env bash
set -Eeuo pipefail

# AEGIS NEXUS backend upgrade installer (FIN-1.0 financial module): API image 0.16.2-working
# with OpenAPI contract 0.22.0-working and migrations 0001-0017 -> API image built from the release
# commit (OpenAPI contract 0.23.0-working) and migration 0018 (financial parameters of business
# services and control sets, annual risk frequencies). Only the API container is rebuilt and
# recreated. PostgreSQL, the frontend and the HTTPS edge are never touched. The ONLY migration
# applied is 0018 (migrations/0018_financial_parameters.sql, one transaction, forward-only, applied
# by the migration superuser POSTGRES_USER); the registry must be exactly 0001-0017 (upgrade) or
# 0001-0018 (re-run). See README_RELEASE_BACKEND_0_23_0.md.
#
# Migration 0018 is NEVER rolled back: it is additive (new tables, two new nullable columns, two
# functions that are not SECURITY DEFINER), the 0.22.0 API works on it (its INSERT/SELECT on
# risk_assessment list their columns; it never touches the new tables), and the backup taken
# before the migration stays as the only way back to the 0017 schema (a manual decision).
#
# /api/v1/version keeps reporting 0.16.2-working (app_version is not changed by this release).
# The label proves nothing, so the installer decides by what the running API really publishes
# (info.version and the canonical sha256 of /api/openapi.json, read inside the aegis-api
# container) compared with the contract file of the release
# (frontend/contract/openapi-0.23.0-working.json).
#
# The new image reuses the tag aegis-nexus-api:0.16.2-working, so the running image is
# tagged aegis-nexus-api:rollback-pre-0-23-0-<timestamp> before the build; that tag is the
# rollback reference. Any failure after the change restores the tag, the baseline checkout
# and the API container. The database keeps migration 0018 (see above).
#
# Layouts (detected): the HTTPS edge stand (aegis-edge running, .env edge variables;
# compose.cloud.yaml is added to the compose file set) and the LAN layout (base file set;
# compose.lan-hardening.yaml is added only when AEGIS_LAN_HARDENING=1 is exported or set
# in .env). The two overlays are never combined.
#
#   cd /opt/aegis-nexus && git fetch --prune origin
#   git show <RELEASE_SHA>:install_backend_0_23_0.sh > /root/install_backend_0_23_0.sh
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_backend_0_23_0.sh --preflight     # read-only checks
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_backend_0_23_0.sh --dry-run       # read-only checks + the exact plan
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       nohup setsid bash /root/install_backend_0_23_0.sh > /root/install_backend_0_23_0.log 2>&1 &
#
# Order: prechecks (read-only) -> backups (pg_dump -Fc, roles-only dump without passwords,
# SHA-256 manifest, API rollback image tag) -> checkout -> build API -> migration 0018 (skipped
# when registered) with the running 0.22.0 API checked on the new schema -> deploy API only ->
# runtime checks. The prepare worker stays off: compose.worker.yaml is never used.
#
# The script never prints passwords, keys, cookies or dataset content.

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis}"
LOCK_FILE="${AEGIS_INSTALL_LOCK:-/run/aegis-nexus-install.lock}"
RELEASE="${AEGIS_RELEASE_COMMIT:-}"
BASELINE="${AEGIS_BASELINE_COMMIT:-}"
EXPECTED_API_VERSION="0.16.2-working"
EXPECTED_API_IMAGE="aegis-nexus-api:0.16.2-working"
BASELINE_CONTRACT_VERSION="0.22.0-working"
EXPECTED_CONTRACT_VERSION="0.23.0-working"
CONTRACT_FILE="frontend/contract/openapi-0.23.0-working.json"
EXPECTED_SIMULATOR_VERSION="0.11.0"
EXPECTED_MULTIPART_VERSION="0.0.34"
EDGE_CONTAINER="aegis-edge"
WORKER_CONTAINER="aegis-ml-worker"
EDGE=0
LAN_HARDENING=0
# The release defines exactly EXPECTED_MIGRATIONS; the database holds BASELINE_MIGRATIONS (upgrade)
# or EXPECTED_MIGRATIONS (migration already applied). Migration 0018 is the only one applied here.
BASELINE_MIGRATIONS="0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017"
EXPECTED_MIGRATIONS="$BASELINE_MIGRATIONS 0018"
MIGRATION_VERSION="0018"
MIGRATION_FILE="migrations/0018_financial_parameters.sql"
MIGRATION_SHA256="31a40445cb2f340bcbd4787a8b52675f6a10ee93be0c6dba1be12603e612b3a2"
FUNCTION_OWNER="aegis_function_owner"
# 0014 (10) + 0017 (7) SECURITY DEFINER functions, all owned by aegis_function_owner; 0018 adds none.
EXPECTED_DEFINERS="17|aegis_function_owner"
FIN_ROUTES=("/api/v1/models/{model_id}/business-services/financials"
    "/api/v1/models/{model_id}/business-services/{service_id}/financials"
    "/api/v1/control-sets/{control_set_id}/financials")
# An unauthenticated request must be answered by the router (401/403), not by "no such route" (404).
FIN_PROBE_PATH="/api/v1/models/00000000-0000-0000-0000-000000000000/business-services/financials"
BASELINE_BRANCHES=(origin/main)
RELEASE_TREE=("$CONTRACT_FILE" compose.yaml compose.backend.yaml compose.cloud.yaml backend/Dockerfile
    backend/requirements-resolved.txt backend/src/aegis_nexus/simulation_engine.py "$MIGRATION_FILE" README_RELEASE_BACKEND_0_23_0.md)
# API and frontend definitions only (the frontend is never rebuilt or recreated). No compose.worker.yaml.
COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)
MIN_FREE_KB=$((5 * 1024 * 1024))
STAMP="$(date +%Y%m%d_%H%M%S)"
PREFLIGHT=0
DRY_RUN=0

CHECKED_OUT=0
BUILD_STARTED=0
MIGRATION_STARTED=0
MIGRATION_PENDING=0
DEPLOY_STARTED=0
BACKUP_DIR=""
API_ROLLBACK_REF=""
API_BASELINE_IMAGE_ID=""
OPENAPI_BEFORE=""
NOTHING_PENDING=0

log() { printf '%s\n' "$*"; }
section() { printf '\n=== %s ===\n' "$*"; }
plan() { printf 'DRY RUN: %s\n' "$*"; }

# The classic BuildKit path is used for the build: the bake session failed once on
# this server ("only one connection allowed"). BuildKit cache mounts still apply.
export COMPOSE_BAKE="${COMPOSE_BAKE:-false}"
export DOCKER_BUILDKIT=1

# The worker flag and split key ID come from .env only: a value exported in the
# operator's shell would override .env in compose interpolation, so it is removed.
compose() {
    (cd "$PROJECT_DIR" && env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID \
        docker compose "${COMPOSE_FILES[@]}" "$@")
}

health_of() { docker inspect "$1" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || echo missing; }

# Image ID behind a tag ("absent" when the tag does not exist).
tag_id() { docker image inspect "$1" --format '{{.Id}}' 2>/dev/null || echo absent; }

wait_healthy() {
    local container="$1" attempts="$2" status="starting"
    for ((i = 1; i <= attempts; i++)); do
        status="$(health_of "$container")"
        log "$container health $i/$attempts: $status"
        [[ "$status" == "healthy" ]] && return 0
        [[ "$status" == "unhealthy" || "$status" == "missing" ]] && return 1
        sleep 3
    done
    return 1
}

# Python inside the API container: no published API port is needed (the HTTPS edge layout
# publishes none), and the answer is what the API itself serves.
api_inside() { docker exec aegis-api python -c "$1"; }

api_version() {
    api_inside 'import json, urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5))["version"])'
}

api_ready() {
    api_inside 'import urllib.request as u; r = u.urlopen("http://127.0.0.1:8000/api/v1/health/ready", timeout=5); print(r.status)'
}

# Canonical sha256 of a JSON document (keys sorted): the published OpenAPI and the contract
# file of the release are compared with the same function as in the other installers.
canonical_digest() {
    python3 -c 'import json,sys,hashlib; print(hashlib.sha256(json.dumps(json.load(sys.stdin), sort_keys=True).encode()).hexdigest())'
}

# The OpenAPI document exactly as the API publishes it (read inside the aegis-api container).
openapi_raw() {
    api_inside 'import sys, urllib.request as u; sys.stdout.buffer.write(u.urlopen("http://127.0.0.1:8000/api/openapi.json", timeout=10).read())'
}

openapi_digest() { openapi_raw | canonical_digest; }

openapi_version() {
    openapi_raw | python3 -c 'import json,sys; print(json.load(sys.stdin)["info"]["version"])'
}

# Where the simulator version is observable: the module constant of the engine (it is also
# written into every simulation run as simulator.version).
simulator_version() {
    api_inside 'from aegis_nexus.simulation_engine import SIMULATOR_VERSION; print(SIMULATOR_VERSION)'
}

multipart_version() {
    api_inside 'import importlib.metadata as m; print(m.version("python-multipart"))'
}

# Value of NAME in .env (read, never sourced; the last assignment wins).
env_value() {
    awk -F= -v name="$1" '$1 ~ "^[[:space:]]*" name "[[:space:]]*$" {v=$2} END{gsub(/[[:space:]"'\'']/, "", v); print v}' "$PROJECT_DIR/.env"
}

# The site through the edge (certificate not verified here: the stand uses a local CA that
# root's curl does not trust; the edge is addressed by name, as a browser does).
edge_code() {
    curl -sS --noproxy '*' -k --max-time 10 --resolve "${EDGE_HOST}:443:${EDGE_ADDR}" \
        -o /dev/null -w '%{http_code}' "https://${EDGE_HOST}$1"
}

psql_scalar() {
    docker exec aegis-postgres sh -c \
        'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' sh "$1"
}

registry() { psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations"; }

# Migration 0018 objects: 2 tables + 2 risk_assessment columns + 2 functions = 6 when applied, 0 before.
fin_objects() {
    psql_scalar "/* q:fin_objects */ SELECT (SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relname IN ('business_service_financials', 'control_set_financials')) + (SELECT count(*) FROM pg_attribute WHERE attrelid = to_regclass('public.risk_assessment') AND attname IN ('annual_frequency', 'residual_annual_frequency') AND NOT attisdropped) + (SELECT count(*) FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND proname IN ('financials_row_guard', 'financials_model_not_archived'))"
}

# SECURITY DEFINER functions: count and owner(s). 0018 adds none, so this must not change.
definer_owners() {
    psql_scalar "/* q:definer_owners */ SELECT count(*) || '|' || coalesce(string_agg(DISTINCT pg_get_userbyid(p.proowner), ','), '-') FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%'"
}

# Grants of aegis_app on the two new tables: SELECT, INSERT, UPDATE and nothing else (no DELETE,
# TRUNCATE, REFERENCES, TRIGGER); nothing for PUBLIC; nothing for aegis_worker.
fin_grants() {
    psql_scalar "/* q:fin_grants */ SELECT coalesce(string_agg(t || ':' || CASE WHEN has_table_privilege('aegis_app', t, 'SELECT') AND has_table_privilege('aegis_app', t, 'INSERT') AND has_table_privilege('aegis_app', t, 'UPDATE') AND NOT has_table_privilege('aegis_app', t, 'DELETE') AND NOT has_table_privilege('aegis_app', t, 'TRUNCATE') AND NOT has_table_privilege('aegis_app', t, 'REFERENCES') AND NOT has_table_privilege('aegis_app', t, 'TRIGGER') AND NOT EXISTS (SELECT 1 FROM pg_class c, aclexplode(coalesce(c.relacl, acldefault('r', c.relowner))) a WHERE c.oid = t::regclass AND a.grantee = 0) AND (NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_worker') OR NOT has_table_privilege('aegis_worker', t, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')) THEN 'ok' ELSE 'bad' END, ',' ORDER BY t), 'none') FROM unnest(ARRAY['business_service_financials', 'control_set_financials']) AS t"
}

# The two functions of 0018: not SECURITY DEFINER; the count and the owner are printed.
fin_functions() {
    psql_scalar "/* q:fin_functions */ SELECT count(*) || '|' || coalesce(string_agg(DISTINCT pg_get_userbyid(proowner), ','), '-') FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND proname IN ('financials_row_guard', 'financials_model_not_archived') AND NOT prosecdef"
}

# Routes of the financial module in the published OpenAPI, and the router answering (401/403) without a session.
fin_routes_present() {
    openapi_raw | python3 -c 'import json,sys; paths = json.load(sys.stdin)["paths"]; sys.exit(0 if all(p in paths for p in sys.argv[1:]) else 1)' "${FIN_ROUTES[@]}"
}
fin_probe_status() {
    api_inside "import urllib.request as u, urllib.error as e
try:
    print(u.urlopen('http://127.0.0.1:8000${FIN_PROBE_PATH}', timeout=5).status)
except e.HTTPError as x:
    print(x.code)"
}

# Everything that proves 0018 and the new API belong together (read-only).
verify_financials() {
    [[ "$(fin_objects)" == "6" ]] || fail "migration 0018 objects are missing or incomplete (expected 2 tables, 2 columns, 2 functions)"
    [[ "$(fin_grants)" == "business_service_financials:ok,control_set_financials:ok" ]] \
        || fail "grants on the financial tables differ from the approved set (aegis_app: select, insert, update; no delete): $(fin_grants)"
    [[ "$(fin_functions)" == "2|${MIGRATION_OWNER}" ]] || fail "the two functions of 0018 are not plain (not SECURITY DEFINER) functions of $MIGRATION_OWNER: $(fin_functions)"
    [[ "$(definer_owners)" == "$EXPECTED_DEFINERS" ]] || fail "SECURITY DEFINER functions are '$(definer_owners)', expected $EXPECTED_DEFINERS"
    log "PASS: 2 tables, 2 risk_assessment columns, 2 functions of 0018; aegis_app has select, insert, update and no delete on both tables, PUBLIC and aegis_worker nothing"
    log "PASS: the 2 functions of 0018 are not SECURITY DEFINER (owner $MIGRATION_OWNER); $EXPECTED_DEFINERS SECURITY DEFINER functions unchanged"
}

rollback_runtime() {
    local exit_code="${1:-1}"
    # set -E propagates the ERR trap into command substitutions: roll back only
    # once, in the main shell (the failing subshell just reports its status).
    if (( BASH_SUBSHELL > 0 )); then exit "$exit_code"; fi
    trap - ERR INT TERM
    set +e
    echo "ERROR: backend 0.23.0 installation failed (exit code ${exit_code})." >&2
    if [[ "$CHECKED_OUT" == "1" ]]; then
        echo "Rolling back source checkout to baseline ${BASELINE}" >&2
        (cd "$PROJECT_DIR" && git checkout --quiet --force --detach "$BASELINE")
    fi
    if [[ "$BUILD_STARTED" == "1" ]]; then
        # The build reuses the tag 0.16.2-working: it must point at the previous image again,
        # even when no container was replaced yet.
        echo "Restoring the API image tag $EXPECTED_API_IMAGE from $API_ROLLBACK_REF" >&2
        [[ -n "$API_ROLLBACK_REF" ]] && docker tag "$API_ROLLBACK_REF" "$EXPECTED_API_IMAGE"
    fi
    if [[ "$DEPLOY_STARTED" == "1" ]]; then
        echo "Restoring the baseline API container" >&2
        compose up -d --no-build --force-recreate --no-deps api
        wait_healthy aegis-api 40 || echo "WARNING: baseline API is not healthy after rollback" >&2
        local back
        back="$(openapi_version 2>/dev/null)"
        if [[ "$back" == "$BASELINE_CONTRACT_VERSION" ]]; then
            echo "Rollback verified: the API publishes the contract $back again." >&2
        else
            echo "WARNING: after the rollback the API publishes '${back:-nothing}', expected $BASELINE_CONTRACT_VERSION" >&2
        fi
    else
        echo "Running containers were not replaced." >&2
    fi
    if [[ "$MIGRATION_STARTED" == "1" ]]; then
        local after
        after="$(registry 2>/dev/null)"
        if [[ ",$after," == *",$MIGRATION_VERSION,"* ]]; then
            echo "Migration $MIGRATION_VERSION STAYS applied (forward-only, additive: new tables, nullable columns; the previous API works on it). It is not reverted." >&2
        else
            echo "Migration $MIGRATION_VERSION is not registered: its transaction did not commit, the database is as before (registry: ${after:-unknown})." >&2
        fi
    else
        echo "No migration was applied by this run; the database was not changed." >&2
    fi
    echo "Postgres, the frontend and the edge were not recreated." >&2
    if [[ -n "$BACKUP_DIR" ]]; then
        echo "Backups: $BACKUP_DIR" >&2
        echo "Next: read the log above; the stand runs the previous API. Do NOT restore the database: the backup is only for a manual decision (README_RELEASE_BACKEND_0_23_0.md)." >&2
        echo "Retry after fixing the cause: re-run this installer with the same AEGIS_RELEASE_COMMIT / AEGIS_BASELINE_COMMIT." >&2
    fi
    exit "$exit_code"
}

fail() {
    echo "ERROR: $*" >&2
    rollback_runtime 1
}

trap 'rollback_runtime $?' ERR
trap 'rollback_runtime 130' INT TERM

for argument in "$@"; do
    case "$argument" in
        --preflight) PREFLIGHT=1 ;;
        --dry-run) DRY_RUN=1 ;;
        *) fail "unknown argument: $argument" ;;
    esac
done

# ----------------------------------------------------------------- prechecks
section "PRECHECKS"
[[ "$(id -u)" == "0" ]] || fail "run the installer as root"
for tool in git docker curl sha256sum awk flock python3 cmp df; do
    command -v "$tool" >/dev/null || fail "required tool is missing: $tool"
done
docker compose version >/dev/null || fail "docker compose plugin is required"
[[ -d "$PROJECT_DIR/.git" ]] || fail "Git repository not found at $PROJECT_DIR"
exec 9>"$LOCK_FILE"
flock -n 9 || fail "another AEGIS installation is running"

[[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]] || fail "AEGIS_RELEASE_COMMIT must be a full 40-character commit SHA"
[[ "$BASELINE" =~ ^[0-9a-f]{40}$ ]] || fail "AEGIS_BASELINE_COMMIT must be a full 40-character commit SHA"

cd "$PROJECT_DIR"
git cat-file -e "${RELEASE}^{commit}" 2>/dev/null || fail "release commit is not present; run git fetch origin"
git cat-file -e "${BASELINE}^{commit}" 2>/dev/null || fail "baseline commit is not present; run git fetch origin"
git rev-parse --verify --quiet origin/main >/dev/null || fail "origin/main is unknown; run git fetch origin"
git merge-base --is-ancestor "$RELEASE" origin/main \
    || fail "release commit is not merged into origin/main (unreviewed code is not deployed)"

echo "--- release integrity ---"
SELF_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
git show "${RELEASE}:install_backend_0_23_0.sh" | cmp -s - "$SELF_PATH" \
    || fail "this installer differs from install_backend_0_23_0.sh in the release commit"
for file in "${RELEASE_TREE[@]}"; do
    git cat-file -e "${RELEASE}:${file}" 2>/dev/null || fail "release commit lacks $file"
done
RELEASE_COMPOSE="$(git show "${RELEASE}:compose.backend.yaml")"
grep -q "image: ${EXPECTED_API_IMAGE}\$" <<<"$RELEASE_COMPOSE" \
    || fail "compose.backend.yaml in the release commit does not pin ${EXPECTED_API_IMAGE}"
grep -q "AEGIS_APP_VERSION: ${EXPECTED_API_VERSION}\$" <<<"$RELEASE_COMPOSE" \
    || fail "compose.backend.yaml in the release commit does not set AEGIS_APP_VERSION ${EXPECTED_API_VERSION}"
git show "${RELEASE}:backend/src/aegis_nexus/simulation_engine.py" | grep "^SIMULATOR_VERSION = \"${EXPECTED_SIMULATOR_VERSION}\"\$" >/dev/null \
    || fail "the release commit does not define SIMULATOR_VERSION ${EXPECTED_SIMULATOR_VERSION}"
git show "${RELEASE}:backend/requirements-resolved.txt" | grep "^python-multipart==${EXPECTED_MULTIPART_VERSION}\$" >/dev/null \
    || fail "backend/requirements-resolved.txt in the release commit does not pin python-multipart==${EXPECTED_MULTIPART_VERSION}"
CONTRACT_RELEASE_VERSION="$(git show "${RELEASE}:${CONTRACT_FILE}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["info"]["version"])')"
[[ "$CONTRACT_RELEASE_VERSION" == "$EXPECTED_CONTRACT_VERSION" ]] \
    || fail "${CONTRACT_FILE} in the release commit is $CONTRACT_RELEASE_VERSION, expected $EXPECTED_CONTRACT_VERSION"
CONTRACT_DIGEST="$(git show "${RELEASE}:${CONTRACT_FILE}" | canonical_digest)"
# The release must define exactly 0001-0018: a newer migration (0019+) needs its own installer.
RELEASE_MIGRATIONS="$(git ls-tree --name-only "${RELEASE}" migrations/ | sed -e 's#^migrations/##' | grep -oE '^[0-9]{4}' | sort -u | paste -sd' ' - || true)"
[[ "$RELEASE_MIGRATIONS" == "$EXPECTED_MIGRATIONS" ]] \
    || fail "the release defines migrations '$RELEASE_MIGRATIONS', this installer expects exactly '$EXPECTED_MIGRATIONS' and applies only $MIGRATION_VERSION (a release with another migration needs its own installer)"
[[ "$(git show "${RELEASE}:${MIGRATION_FILE}" | sha256sum | awk '{print $1}')" == "$MIGRATION_SHA256" ]] \
    || fail "${MIGRATION_FILE} in the release commit does not have the approved sha256 ${MIGRATION_SHA256}"
# Migrations 0001-0017 are immutable: between the baseline and the release only 0018 may appear.
MIGRATION_CHANGES="$(git diff --name-status "$BASELINE" "$RELEASE" -- migrations/ | paste -sd' ' - || true)"
[[ -z "$MIGRATION_CHANGES" || "$MIGRATION_CHANGES" == $'A\t'"${MIGRATION_FILE}" ]] \
    || fail "migrations differ between the baseline and the release beyond the addition of ${MIGRATION_FILE}: ${MIGRATION_CHANGES}"
log "installer sha256: $(sha256sum "$SELF_PATH" | awk '{print $1}') (matches release commit)"
log "release commit:   $RELEASE"
log "release tree:     $(git rev-parse "${RELEASE}^{tree}")"
log "release contract: ${CONTRACT_FILE} (canonical sha256 ${CONTRACT_DIGEST})"
log "release migrations: $RELEASE_MIGRATIONS (only $MIGRATION_VERSION is applied, sha256 $MIGRATION_SHA256)"
if [[ "${AEGIS_REQUIRE_SIGNED_COMMIT:-0}" == "1" ]]; then
    git verify-commit "$RELEASE" >/dev/null 2>&1 || fail "release commit signature is not valid"
    log "release signature: valid"
fi

echo "--- baseline ---"
HEAD_COMMIT="$(git rev-parse HEAD)"
# On a re-run after the installation HEAD is the release commit itself.
[[ "$HEAD_COMMIT" == "$BASELINE" || "$HEAD_COMMIT" == "$RELEASE" ]] \
    || fail "server HEAD ${HEAD_COMMIT} differs from AEGIS_BASELINE_COMMIT ${BASELINE}"
# An upgrade only moves forward: a release older than (or beside) the running
# baseline would be a silent downgrade, even when both are on origin/main.
git merge-base --is-ancestor "$BASELINE" "$RELEASE" \
    || fail "release commit must be a descendant of the baseline"
log "release descends from the baseline"
BASELINE_BRANCH=""
for candidate in "${BASELINE_BRANCHES[@]}"; do
    if git rev-parse --verify --quiet "$candidate" >/dev/null \
        && git merge-base --is-ancestor "$BASELINE" "$candidate"; then
        BASELINE_BRANCH="$candidate"
        break
    fi
done
[[ -n "$BASELINE_BRANCH" ]] || fail "baseline is not on a reviewed line (${BASELINE_BRANCHES[*]})"
log "baseline reviewed on: $BASELINE_BRANCH"
if git symbolic-ref -q HEAD >/dev/null; then fail "server HEAD must be detached (found branch $(git symbolic-ref --short HEAD))"; fi
# Clean means: nothing staged, no untracked files and no content changes (line-ending-only
# differences of CRLF blobs are tolerated).
UNTRACKED="$(git ls-files --others --exclude-standard)"
if [[ -n "$UNTRACKED" ]] || ! git diff --cached --quiet \
        || ! git diff --quiet --ignore-cr-at-eol HEAD --; then
    echo "Uncommitted or untracked files (paths only):" >&2
    git status --porcelain --untracked-files=all | awk '{print "  " $2}' | head -50 >&2
    fail "Git worktree must be clean (see README_RELEASE_V14.md, Preconditions)"
fi
log "baseline: $HEAD_COMMIT (detached, clean worktree)"

echo "--- configuration and layout ---"
[[ -f "$PROJECT_DIR/.env" ]] || fail ".env with POSTGRES_DB/POSTGRES_USER is required"
# The worker stays off: the flag must be false or absent in .env. The value is read, never sourced.
ENV_FLAG="$(awk -F= '/^[[:space:]]*AEGIS_ML_WORKER_ENABLED[[:space:]]*=/{v=$2} END{gsub(/[[:space:]"'\'']/, "", v); print tolower(v)}' "$PROJECT_DIR/.env")"
[[ -z "$ENV_FLAG" || "$ENV_FLAG" == "false" ]] \
    || fail "AEGIS_ML_WORKER_ENABLED in .env must be false or absent (found '$ENV_FLAG'); this release does not change the worker"
log "worker flag in .env: ${ENV_FLAG:-absent} (worker stays disabled)"
HARDENING_FLAG="${AEGIS_LAN_HARDENING:-$(env_value AEGIS_LAN_HARDENING)}"
if [[ "$HARDENING_FLAG" == "1" || "$HARDENING_FLAG" == "true" ]]; then LAN_HARDENING=1; fi
# Layout: the overlay must be in the compose file set for every compose call below, otherwise
# the recreated API would get its published port back.
if [[ -n "$(docker ps -a --filter "name=^${EDGE_CONTAINER}\$" --format '{{.Names}}')" ]]; then
    EDGE=1
    [[ "$LAN_HARDENING" == "0" ]] || fail "AEGIS_LAN_HARDENING is set but $EDGE_CONTAINER exists; compose.lan-hardening.yaml is used instead of compose.cloud.yaml, never together"
    COMPOSE_FILES+=(-f compose.cloud.yaml)
    EDGE_HOST="$(env_value AEGIS_PUBLIC_HOSTNAME)"
    [[ -n "$EDGE_HOST" ]] || fail "$EDGE_CONTAINER exists but AEGIS_PUBLIC_HOSTNAME is not set in .env"
    [[ "$(env_value AEGIS_EDGE_MODE)" == "https" ]] \
        || fail "$EDGE_CONTAINER exists but AEGIS_EDGE_MODE in .env is not https"
    EDGE_ADDR="$(env_value AEGIS_EDGE_BIND_IPV4)"
    [[ -z "$EDGE_ADDR" || "$EDGE_ADDR" == "0.0.0.0" ]] && EDGE_ADDR="127.0.0.1"
    log "layout: HTTPS edge ($EDGE_CONTAINER, https://${EDGE_HOST} via ${EDGE_ADDR}, compose.cloud.yaml overlay); the API publishes no port"
elif [[ "$LAN_HARDENING" == "1" ]]; then
    [[ -f "$PROJECT_DIR/compose.lan-hardening.yaml" ]] || fail "AEGIS_LAN_HARDENING is set but the baseline checkout has no compose.lan-hardening.yaml (the stand cannot be running with it)"
    git cat-file -e "${RELEASE}:compose.lan-hardening.yaml" 2>/dev/null || fail "AEGIS_LAN_HARDENING is set but the release commit lacks compose.lan-hardening.yaml"
    COMPOSE_FILES+=(-f compose.lan-hardening.yaml)
    log "layout: LAN with compose.lan-hardening.yaml (API on 127.0.0.1:8000)"
else
    log "layout: LAN, base compose files (set AEGIS_LAN_HARDENING=1 to add compose.lan-hardening.yaml)"
fi
log "compose files: ${COMPOSE_FILES[*]}"
compose config --quiet || fail "baseline compose configuration is invalid"

echo "--- runtime ---"
for container in aegis-postgres aegis-api aegis-frontend; do
    [[ "$(health_of "$container")" == "healthy" ]] || fail "$container is not healthy"
done
if [[ "$EDGE" == "1" ]]; then
    [[ "$(health_of "$EDGE_CONTAINER")" == "healthy" ]] || fail "$EDGE_CONTAINER is not healthy"
    EDGE_CONTAINER_ID="$(docker inspect "$EDGE_CONTAINER" --format '{{.Id}}')"
fi
if [[ -n "$(docker ps -a --filter "name=^${WORKER_CONTAINER}\$" --format '{{.Names}}')" ]]; then
    fail "container $WORKER_CONTAINER exists; the backend is upgraded without a worker"
fi
log "no $WORKER_CONTAINER container"
CURRENT_VERSION="$(api_version)" || fail "cannot read the API version inside aegis-api"
[[ "$CURRENT_VERSION" == "$EXPECTED_API_VERSION" ]] \
    || fail "running API is $CURRENT_VERSION; this upgrade starts from $EXPECTED_API_VERSION (the label does not change)"
log "running API version: $CURRENT_VERSION"
SERVED_CONTRACT="$(openapi_version)" || fail "cannot read the OpenAPI document inside aegis-api"
OPENAPI_BEFORE="$(openapi_digest)"
log "published contract: $SERVED_CONTRACT (canonical sha256 $OPENAPI_BEFORE)"
case "$SERVED_CONTRACT" in
    "$BASELINE_CONTRACT_VERSION") ;;
    "$EXPECTED_CONTRACT_VERSION")
        [[ "$OPENAPI_BEFORE" == "$CONTRACT_DIGEST" ]] \
            || fail "the API publishes $EXPECTED_CONTRACT_VERSION but its digest ($OPENAPI_BEFORE) differs from ${CONTRACT_FILE} of the release ($CONTRACT_DIGEST)"
        NOTHING_PENDING=1 ;;
    *) fail "the API publishes the contract $SERVED_CONTRACT; this upgrade starts from $BASELINE_CONTRACT_VERSION (or re-runs on $EXPECTED_CONTRACT_VERSION)" ;;
esac
API_IMAGE_REF="$(docker inspect aegis-api --format '{{.Config.Image}}')"
[[ "$API_IMAGE_REF" == "$EXPECTED_API_IMAGE" ]] || fail "running API image is $API_IMAGE_REF, expected $EXPECTED_API_IMAGE"
API_BASELINE_IMAGE_ID="$(docker inspect aegis-api --format '{{.Image}}')"
# The rollback tag must name the API that really runs: the tag must still point at the running image.
[[ "$(tag_id "$EXPECTED_API_IMAGE")" == "$API_BASELINE_IMAGE_ID" ]] \
    || fail "$EXPECTED_API_IMAGE does not point at the running API image $API_BASELINE_IMAGE_ID"
API_CONTAINER_ID="$(docker inspect aegis-api --format '{{.Id}}')"
POSTGRES_CONTAINER_ID="$(docker inspect aegis-postgres --format '{{.Id}}')"
FRONTEND_CONTAINER_ID="$(docker inspect aegis-frontend --format '{{.Id}}')"
FRONTEND_IMAGE_REF="$(docker inspect aegis-frontend --format '{{.Config.Image}}')"
log "running API image: $API_BASELINE_IMAGE_ID ($API_IMAGE_REF); frontend $FRONTEND_IMAGE_REF is not touched"
RUNNING_SIMULATOR="$(simulator_version 2>/dev/null || echo unknown)"
RUNNING_MULTIPART="$(multipart_version 2>/dev/null || echo unknown)"
log "running simulator: $RUNNING_SIMULATOR; python-multipart: $RUNNING_MULTIPART"

echo "--- migration registry (read-only) ---"
REGISTERED="$(registry)"
log "registered migrations: $REGISTERED"
# A registered version is its four-digit number, optionally with a legacy suffix
# (0002-ml-foundation, 0003-risk-response). The set of numbers must equal the release's.
REGISTERED_NUMBERS="$(tr ',' '\n' <<<"$REGISTERED" | grep -oE '^[0-9]{4}' | sort -u | paste -sd' ' - || true)"
for version in ${REGISTERED//,/ }; do
    [[ "$version" =~ ^[0-9]{4}(-[a-z0-9-]+)?$ && " $EXPECTED_MIGRATIONS " == *" ${version:0:4} "* ]] \
        || fail "unknown migration $version in schema_migrations (the release defines only $EXPECTED_MIGRATIONS)"
done
case "$REGISTERED_NUMBERS" in
    "$BASELINE_MIGRATIONS") MIGRATION_PENDING=1 ;;
    "$EXPECTED_MIGRATIONS") MIGRATION_PENDING=0 ;;
    *) fail "migration registry '$REGISTERED_NUMBERS' is neither the baseline '$BASELINE_MIGRATIONS' nor the release '$EXPECTED_MIGRATIONS'; this installer applies only $MIGRATION_VERSION" ;;
esac
if [[ "$MIGRATION_PENDING" == "1" ]]; then
    log "migration registry = 0001-0017: migration $MIGRATION_VERSION is pending"
else
    log "migration registry = 0001-0018: migration $MIGRATION_VERSION is already registered (skipped)"
fi

echo "--- database state (read-only) ---"
# Migration 0018 creates tables, functions and grants: it is applied by the migration superuser
# (POSTGRES_USER), exactly like 0001-0017. aegis_app must exist for the grants.
MIGRATION_ACCOUNT="$(psql_scalar "/* q:migration_account */ SELECT current_user || '|' || rolsuper::text FROM pg_roles WHERE rolname = current_user")"
MIGRATION_OWNER="${MIGRATION_ACCOUNT%%|*}"
[[ "${MIGRATION_ACCOUNT##*|}" == "true" ]] || fail "the migration account '$MIGRATION_OWNER' is not a superuser; $MIGRATION_VERSION cannot be applied"
[[ "$(psql_scalar "/* q:app_role */ SELECT count(*) FROM pg_roles WHERE rolname = 'aegis_app'")" == "1" ]] || fail "role aegis_app is missing"
DEFINERS_BEFORE="$(definer_owners)"
[[ "$DEFINERS_BEFORE" == "$EXPECTED_DEFINERS" ]] \
    || fail "SECURITY DEFINER functions are '$DEFINERS_BEFORE', expected $EXPECTED_DEFINERS (0014 and 0017 applied)"
FIN_BEFORE="$(fin_objects)"
if [[ "$MIGRATION_PENDING" == "1" ]]; then
    [[ "$FIN_BEFORE" == "0" ]] || fail "$MIGRATION_VERSION is not registered but $FIN_BEFORE of its 6 objects exist; resolve manually (nothing was changed)"
else
    [[ "$FIN_BEFORE" == "6" ]] || fail "$MIGRATION_VERSION is registered but only $FIN_BEFORE of its 6 objects exist; resolve manually (nothing was changed)"
fi
log "migration account: $MIGRATION_OWNER (superuser); aegis_app exists; SECURITY DEFINER functions: $DEFINERS_BEFORE; objects of $MIGRATION_VERSION present: $FIN_BEFORE of 6"

echo "--- disk ---"
DOCKER_ROOT="$(docker info --format '{{.DockerRootDir}}')"
BACKUP_PARENT="$BACKUP_ROOT"
while [[ ! -d "$BACKUP_PARENT" ]]; do BACKUP_PARENT="$(dirname "$BACKUP_PARENT")"; done
for path in "$BACKUP_PARENT" "$DOCKER_ROOT"; do
    free_kb="$(df -Pk "$path" | awk 'NR==2 {print $4}')"
    (( free_kb > MIN_FREE_KB )) || fail "less than 5 GiB free on $path"
done
log "disk space: OK, >= 5 GiB ($BACKUP_PARENT, $DOCKER_ROOT)"

if [[ "$NOTHING_PENDING" == "1" ]]; then
    # The same read-only checks as after an installation, no change.
    [[ "$RUNNING_SIMULATOR" == "$EXPECTED_SIMULATOR_VERSION" ]] || fail "the API publishes $EXPECTED_CONTRACT_VERSION but runs simulator $RUNNING_SIMULATOR, expected $EXPECTED_SIMULATOR_VERSION"
    [[ "$RUNNING_MULTIPART" == "$EXPECTED_MULTIPART_VERSION" ]] || fail "the API publishes $EXPECTED_CONTRACT_VERSION but has python-multipart $RUNNING_MULTIPART, expected $EXPECTED_MULTIPART_VERSION"
    [[ "$MIGRATION_PENDING" == "0" ]] || fail "the API publishes $EXPECTED_CONTRACT_VERSION but migration $MIGRATION_VERSION is not registered"
    fin_routes_present || fail "the published OpenAPI lacks the financial routes"
    PROBE="$(fin_probe_status)" || fail "cannot probe the financial route inside aegis-api"
    [[ "$PROBE" == "401" || "$PROBE" == "403" ]] || fail "unauthenticated GET ${FIN_PROBE_PATH} answered $PROBE, expected 401 or 403"
    log "PASS: financial routes published and answered by the router ($PROBE without a session)"
    verify_financials
    trap - ERR INT TERM
    section "NOTHING PENDING (the API already publishes $EXPECTED_CONTRACT_VERSION, simulator $RUNNING_SIMULATOR, python-multipart $RUNNING_MULTIPART; no changes made)"
    log "Next: see README_RELEASE_BACKEND_0_23_0.md (frontend: the installer of the frontend release that requires contract 0.23.0-working)."
    exit 0
fi

if [[ "$PREFLIGHT" == "1" ]]; then
    trap - ERR INT TERM
    section "PREFLIGHT PASSED (no changes made)"
    exit 0
fi

API_ROLLBACK_REF="aegis-nexus-api:rollback-pre-0-23-0-${STAMP}"
BACKUP_DIR="$BACKUP_ROOT/${STAMP}"

if [[ "$DRY_RUN" == "1" ]]; then
    trap - ERR INT TERM
    BACKUP_DIR_PLAN="$BACKUP_DIR"
    BACKUP_DIR=""
    section "DRY RUN (preflight passed; nothing below is executed)"
    plan "backup: mkdir -m 0700 $BACKUP_DIR_PLAN"
    plan "backup: pg_dump -Fc -> $BACKUP_DIR_PLAN/aegis_nexus.dump"
    plan "backup: pg_dumpall --roles-only --no-role-passwords -> $BACKUP_DIR_PLAN/roles.sql"
    plan "backup: SHA-256 manifest -> $BACKUP_DIR_PLAN/SHA256SUMS (plus the served OpenAPI and MANIFEST.txt)"
    plan "backup: docker tag $API_BASELINE_IMAGE_ID $API_ROLLBACK_REF"
    plan "checkout: git checkout --force --detach $RELEASE"
    plan "build: docker compose ${COMPOSE_FILES[*]} build --pull api -> $EXPECTED_API_IMAGE (only the API is built)"
    if [[ "$MIGRATION_PENDING" == "1" ]]; then
        plan "migration: psql as $MIGRATION_OWNER (superuser) -v ON_ERROR_STOP=1 < $MIGRATION_FILE (sha256 $MIGRATION_SHA256; one transaction, forward-only; registers $MIGRATION_VERSION); then the running 0.22.0 API must stay healthy and ready on the new schema"
    else
        plan "migration: $MIGRATION_VERSION already registered: skipped"
    fi
    plan "deploy: docker compose ${COMPOSE_FILES[*]} up -d --no-build --force-recreate --no-deps api (postgres, frontend, edge not recreated)"
    plan "runtime checks: /api/v1/health/ready ok; version $EXPECTED_API_VERSION; OpenAPI info.version $EXPECTED_CONTRACT_VERSION with canonical sha256 $CONTRACT_DIGEST and the routes ${FIN_ROUTES[*]} (unauthenticated probe 401/403); simulator $EXPECTED_SIMULATOR_VERSION; python-multipart $EXPECTED_MULTIPART_VERSION; schema_migrations = 0001-0018; aegis_app select, insert, update and no delete on business_service_financials and control_set_financials; $EXPECTED_DEFINERS SECURITY DEFINER functions unchanged; api healthy; postgres/frontend/edge container IDs unchanged"
    if [[ "$EDGE" == "1" ]]; then
        plan "edge: curl -k --resolve ${EDGE_HOST}:443:${EDGE_ADDR} https://${EDGE_HOST}/api/v1/health/ready = 200"
    fi
    plan "rollback on failure: docker tag $API_ROLLBACK_REF $EXPECTED_API_IMAGE; checkout $BASELINE; up -d --no-build --force-recreate --no-deps api; contract back to $BASELINE_CONTRACT_VERSION; migration $MIGRATION_VERSION is NOT reverted (additive; the $BASELINE_CONTRACT_VERSION API works on it)"
    section "DRY RUN COMPLETE (no changes made)"
    exit 0
fi

# ------------------------------------------------------------------- backups
section "BACKUPS"
(umask 077 && install -d -m 0700 "$BACKUP_ROOT" "$BACKUP_DIR")
chmod 0700 "$BACKUP_DIR"
(umask 077 && docker exec aegis-postgres sh -c \
    'pg_dump --format=custom --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' > "$BACKUP_DIR/aegis_nexus.dump")
[[ "$(head -c 5 "$BACKUP_DIR/aegis_nexus.dump")" == "PGDMP" ]] || fail "the database dump is not a pg_dump custom archive"
# Roles only, never with passwords.
(umask 077 && docker exec aegis-postgres sh -c \
    'pg_dumpall --roles-only --no-role-passwords --username="$POSTGRES_USER"' > "$BACKUP_DIR/roles.sql")
[[ -s "$BACKUP_DIR/roles.sql" ]] || fail "the roles dump is empty"
! grep -qiE "PASSWORD '" "$BACKUP_DIR/roles.sql" || fail "the roles dump contains a password"
(umask 077 && openapi_raw > "$BACKUP_DIR/openapi-served-before.json")
(umask 077 && {
    printf 'baseline=%s\nrelease=%s\nstamp=%s\nrollback_image=%s\nrunning_image_id=%s\nregistry=%s\n' \
        "$BASELINE" "$RELEASE" "$STAMP" "$API_ROLLBACK_REF" "$API_BASELINE_IMAGE_ID" "$REGISTERED" > "$BACKUP_DIR/MANIFEST.txt"
})
(cd "$BACKUP_DIR" && umask 077 && sha256sum aegis_nexus.dump roles.sql openapi-served-before.json MANIFEST.txt > SHA256SUMS)
(cd "$BACKUP_DIR" && sha256sum --check --quiet SHA256SUMS) || fail "the backup manifest does not verify"
log "backup directory: $BACKUP_DIR (mode 0700)"
(cd "$BACKUP_DIR" && cat SHA256SUMS)
docker tag "$API_BASELINE_IMAGE_ID" "$API_ROLLBACK_REF"
log "API rollback image: $API_ROLLBACK_REF -> $API_BASELINE_IMAGE_ID (the running $EXPECTED_API_IMAGE)"

# ------------------------------------------------------------------ checkout
section "CHECKOUT RELEASE"
# -f is safe here: the precheck proved that only line endings differ.
git checkout --quiet --force --detach "$RELEASE"
CHECKED_OUT=1
log "HEAD: $(git rev-parse HEAD)"
compose config --quiet || fail "release compose configuration is invalid"

# --------------------------------------------------------------------- build
section "BUILD API"
# Only the API is built. The image reuses the tag $EXPECTED_API_IMAGE; the rollback tag above keeps the previous image.
BUILD_STARTED=1
compose build --pull api
[[ "$(tag_id "$EXPECTED_API_IMAGE")" != "$API_BASELINE_IMAGE_ID" ]] \
    || fail "the build did not produce a new image for $EXPECTED_API_IMAGE"
log "new API image: $(tag_id "$EXPECTED_API_IMAGE")"

# ----------------------------------------------------------------- migration
section "MIGRATION $MIGRATION_VERSION"
# Forward-only and never reverted. The file is one transaction (BEGIN ... COMMIT) and runs with
# ON_ERROR_STOP: it either registers $MIGRATION_VERSION completely or changes nothing. It is applied
# from the release checkout whose sha256 was verified before. The running API (still the previous
# one) must work on the new schema before it is replaced.
if [[ "$MIGRATION_PENDING" == "1" ]]; then
    [[ "$(sha256sum "$PROJECT_DIR/$MIGRATION_FILE" | awk '{print $1}')" == "$MIGRATION_SHA256" ]] || fail "$MIGRATION_FILE in the checkout does not have the approved sha256"
    MIGRATION_STARTED=1
    log "applying $MIGRATION_FILE sha256=$MIGRATION_SHA256 as $MIGRATION_OWNER"
    docker exec -i aegis-postgres sh -c \
        'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        < "$PROJECT_DIR/$MIGRATION_FILE" >/dev/null
    [[ ",$(registry)," == *",$MIGRATION_VERSION,"* ]] || fail "migration $MIGRATION_VERSION is not registered after the apply"
    log "migration $MIGRATION_VERSION registered"
else
    log "migration $MIGRATION_VERSION already registered: skipped"
fi
[[ "$(registry | tr ',' '\n' | grep -oE '^[0-9]{4}' | sort -u | paste -sd' ' - || true)" == "$EXPECTED_MIGRATIONS" ]] || fail "the migration registry is not 0001-0018 after the migration"
verify_financials
[[ "$(health_of aegis-api)" == "healthy" ]] || fail "the running API is not healthy on the migrated schema"
[[ "$(api_ready)" == "200" ]] || fail "the running API is not ready on the migrated schema"
log "PASS: the running $BASELINE_CONTRACT_VERSION API is healthy and ready on the 0001-0018 schema"

# -------------------------------------------------------------------- deploy
section "DEPLOY API"
DEPLOY_STARTED=1
compose up -d --no-build --force-recreate --no-deps api
wait_healthy aegis-api 40 || fail "the API did not become healthy"
log "api: $EXPECTED_API_IMAGE healthy"

# ------------------------------------------------------------ runtime checks
section "RUNTIME CHECKS"
echo "--- release checkout ---"
[[ "$(git rev-parse HEAD)" == "$RELEASE" ]] || fail "HEAD is not the release commit"
if git symbolic-ref -q HEAD >/dev/null; then fail "HEAD is not detached"; fi
[[ -z "$(git status --porcelain --untracked-files=all)" ]] || fail "worktree is not clean after the checkout"
log "PASS: HEAD $RELEASE (detached, clean)"

echo "--- API ---"
[[ "$(docker inspect aegis-api --format '{{.Config.Image}}')" == "$EXPECTED_API_IMAGE" ]] || fail "aegis-api does not run $EXPECTED_API_IMAGE"
[[ "$(docker inspect aegis-api --format '{{.Id}}')" != "$API_CONTAINER_ID" ]] || fail "the API container was not recreated"
READY=""
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if READY="$(api_ready 2>/dev/null)" && [[ "$READY" == "200" ]]; then break; fi
    READY=""
    log "/api/v1/health/ready not ready ($attempt/10)"
    sleep 3
done
[[ "$READY" == "200" ]] || fail "/api/v1/health/ready does not answer 200 inside aegis-api"
[[ "$(api_version)" == "$EXPECTED_API_VERSION" ]] || fail "API version is not $EXPECTED_API_VERSION"
log "PASS: health/ready 200, version $EXPECTED_API_VERSION"

echo "--- contract ---"
[[ "$(openapi_version)" == "$EXPECTED_CONTRACT_VERSION" ]] || fail "the API does not publish OpenAPI info.version $EXPECTED_CONTRACT_VERSION"
OPENAPI_AFTER="$(openapi_digest)"
[[ "$OPENAPI_AFTER" == "$CONTRACT_DIGEST" ]] \
    || fail "published OpenAPI ($OPENAPI_AFTER) differs from ${CONTRACT_FILE} of the release ($CONTRACT_DIGEST)"
log "PASS: OpenAPI $EXPECTED_CONTRACT_VERSION, canonical sha256 $OPENAPI_AFTER (= ${CONTRACT_FILE})"

echo "--- financial module ---"
fin_routes_present || fail "the published OpenAPI lacks the financial routes ${FIN_ROUTES[*]}"
PROBE="$(fin_probe_status)" || fail "cannot probe the financial route inside aegis-api"
[[ "$PROBE" == "401" || "$PROBE" == "403" ]] || fail "unauthenticated GET ${FIN_PROBE_PATH} answered $PROBE, expected 401 or 403 (route missing or API broken)"
log "PASS: routes ${FIN_ROUTES[*]} are published; the router answers $PROBE without a session"
verify_financials

echo "--- simulator and dependencies ---"
[[ "$(simulator_version)" == "$EXPECTED_SIMULATOR_VERSION" ]] || fail "simulator version in the image is not $EXPECTED_SIMULATOR_VERSION"
[[ "$(multipart_version)" == "$EXPECTED_MULTIPART_VERSION" ]] || fail "python-multipart in the image is not $EXPECTED_MULTIPART_VERSION"
log "PASS: simulator $EXPECTED_SIMULATOR_VERSION, python-multipart $EXPECTED_MULTIPART_VERSION"

echo "--- migration registry, frontend and edge ---"
REGISTRY_AFTER="$(registry)"
[[ "$(tr ',' '\n' <<<"$REGISTRY_AFTER" | grep -oE '^[0-9]{4}' | sort -u | paste -sd' ' - || true)" == "$EXPECTED_MIGRATIONS" ]] || fail "schema_migrations is not 0001-0018: $REGISTRY_AFTER"
[[ ",$REGISTRY_AFTER," == *",$MIGRATION_VERSION,"* ]] || fail "migration $MIGRATION_VERSION is not registered"
[[ "$(docker inspect aegis-postgres --format '{{.Id}}')" == "$POSTGRES_CONTAINER_ID" ]] || fail "the postgres container was recreated"
[[ "$(docker inspect aegis-frontend --format '{{.Id}}')" == "$FRONTEND_CONTAINER_ID" ]] || fail "the frontend container was recreated"
[[ "$(docker inspect aegis-frontend --format '{{.Config.Image}}')" == "$FRONTEND_IMAGE_REF" ]] || fail "the frontend image changed"
[[ "$(health_of aegis-postgres)" == "healthy" ]] || fail "postgres is not healthy"
[[ "$(health_of aegis-frontend)" == "healthy" ]] || fail "the frontend is not healthy"
[[ "$(health_of aegis-api)" == "healthy" ]] || fail "the API is not healthy"
if [[ "$EDGE" == "1" ]]; then
    [[ "$(docker inspect "$EDGE_CONTAINER" --format '{{.Id}}')" == "$EDGE_CONTAINER_ID" ]] || fail "the edge container was recreated"
    [[ "$(health_of "$EDGE_CONTAINER")" == "healthy" ]] || fail "the edge is not healthy"
    EDGE_STATUS=""
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
        if EDGE_STATUS="$(edge_code /api/v1/health/ready)" && [[ "$EDGE_STATUS" == "200" ]]; then break; fi
        log "edge https://${EDGE_HOST}/api/v1/health/ready not ready ($attempt/10): ${EDGE_STATUS:-no answer}"
        EDGE_STATUS=""
        sleep 3
    done
    [[ "$EDGE_STATUS" == "200" ]] || fail "https://${EDGE_HOST}/api/v1/health/ready through the edge is not 200"
    log "PASS: https://${EDGE_HOST}/api/v1/health/ready = 200 through the edge"
fi
log "PASS: schema_migrations = 0001-0018; postgres, frontend and edge containers not recreated"

# ------------------------------------------------------------------ complete
trap - ERR INT TERM
section "INSTALLATION COMPLETE"
log "API: $EXPECTED_API_IMAGE, version label $EXPECTED_API_VERSION, contract $EXPECTED_CONTRACT_VERSION, simulator $EXPECTED_SIMULATOR_VERSION, python-multipart $EXPECTED_MULTIPART_VERSION"
log "Database: migration $MIGRATION_VERSION applied in this run: $([[ "$MIGRATION_PENDING" == "1" ]] && echo yes || echo "no (already registered)"). It is forward-only and is NOT reverted by any rollback. Backups: $BACKUP_DIR"
log "Rollback image: $API_ROLLBACK_REF (manual rollback: README_RELEASE_BACKEND_0_23_0.md)"
log "Note: the financial parameters are empty after the installation (NULL = not set); the frontend that uses them is installed separately."
log "Next: install the frontend release that requires contract $EXPECTED_CONTRACT_VERSION (README_RELEASE_BACKEND_0_23_0.md)."
