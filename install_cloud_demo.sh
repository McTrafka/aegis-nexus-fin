#!/usr/bin/env bash
# AEGIS NEXUS — fresh install of the cloud demo on Rocky Linux 9 or AlmaLinux 9 x86_64 (README_DEPLOY_CLOUD_DEMO.md).
#
#   AEGIS_RELEASE_COMMIT=<40-hex> AEGIS_PUBLIC_HOSTNAME=<fqdn> AEGIS_EXPECTED_PUBLIC_IP=<ipv4> \
#       bash install_cloud_demo.sh --preflight            # read-only checks
#   ... bash install_cloud_demo.sh --dry-run              # read-only checks + the exact plan
#   ... bash install_cloud_demo.sh                        # install / safe re-run (edge stays in bootstrap)
#   ... AEGIS_ACME_EMAIL=<email> bash install_cloud_demo.sh --issue-certificate [--acme-staging]
#   ... bash install_cloud_demo.sh --verify               # read-only post-install checks
#   optional: --harden-ssh (sshd drop-in: keys only; reload, never restart)
#   opt-in, on a finished installation of the same release (combine with --preflight, --dry-run
#   or --verify to check without changing anything):
#   ... AEGIS_OLLAMA_IMAGE=<repo@sha256:digest> bash install_cloud_demo.sh --enable-llm
#                                                         # local AI explanation (CPU, offline weights)
#   ... bash install_cloud_demo.sh --enable-worker        # ML prepare worker (internal network, no egress)
#   ... bash install_cloud_demo.sh --enable-worker --enable-training   # + experimental training switch
#   An add-on run that stopped halfway is continued by running the same flag again; a plain re-run
#   stops with a message until then (README_DEPLOY_CLOUD_DEMO.md sections 11 and 12).
#   Move a finished installation to a newer commit of the same history, keeping data, secrets, .env,
#   certificate, firewall, timer and the recorded add-ons (README_DEPLOY_CLOUD_DEMO.md section 13); run the
#   install_cloud_demo.sh OF THE TARGET COMMIT, AEGIS_RELEASE_COMMIT = the target:
#   ... bash install_cloud_demo.sh --upgrade --preflight  # read-only checks
#   ... bash install_cloud_demo.sh --upgrade --dry-run    # read-only checks + the exact plan
#   ... bash install_cloud_demo.sh --upgrade              # backup, build, migrate, recreate; rolls back images/checkout on failure
#   ... bash install_cloud_demo.sh --upgrade --rollback-upgrade   # put the previous release back after an interrupted upgrade
#
# Stack: PostgreSQL 17, API 0.16.2-working, frontend 0.12.1-working, migrations 0001-0018, the
# cloud overlay (compose.cloud.yaml) with the edge proxy as the only published service (80/443).
# By default the prepare worker, the LLM draft and the AI explanation stay off; compose.llm.yaml is
# never used (--enable-llm adds compose.cloud-llm.yaml; --enable-worker adds compose.worker.yaml and
# compose.cloud-worker.yaml, both only on the internal network, always behind compose.cloud.yaml).
# Secrets are generated once into files (0600), never passed as arguments, never
# printed. A re-run converges to the same state and STOPS on any drift (commit, migrations,
# configuration, units, firewall rich rules) instead of silently "fixing" it.
set -Eeuo pipefail
umask 077
SELF="$(readlink -f "${BASH_SOURCE[0]}")"

# ------------------------------------------------------------------------------ constants
readonly SCRIPT_VERSION="cloud-demo-install-1"
readonly API_VERSION="0.16.2-working"
readonly API_IMAGE="aegis-nexus-api:0.16.2-working"
readonly FRONTEND_IMAGE="aegis-nexus-frontend:0.12.1-working"
readonly POSTGRES_IMAGE="postgres:17-alpine"
readonly EDGE_IMAGE="nginxinc/nginx-unprivileged:1.27.5-alpine@sha256:65e3e85dbaed8ba248841d9d58a899b6197106c23cb0ff1a132b7bfe0547e4c0"
readonly CONTRACT_FILE="frontend/contract/openapi-0.23.0-working.json"
readonly MIN_COMPOSE="2.24.0"
readonly MIN_FREE_GIB=20
readonly CERT_MIN_DAYS=30
readonly CERT_NAME="aegis-cloud-demo"
readonly DB_NAME="aegis_nexus"
readonly DB_OWNER="aegis_db_owner"
readonly TIMER_UNIT="aegis-certbot-renew.timer"
readonly SERVICE_UNIT="aegis-certbot-renew.service"
readonly SSH_DROPIN="01-aegis-cloud-demo.conf"
readonly CONTAINERS=(aegis-postgres aegis-api aegis-frontend aegis-edge)
readonly SECRETS=(postgres_admin_password app_db_password ml_fingerprint_key)
# Opt-in extras (--enable-llm): the container and the model that compose.cloud-llm.yaml runs.
readonly OLLAMA_CONTAINER="aegis-ollama"
readonly WORKER_CONTAINER="aegis-ml-worker"
readonly OLLAMA_MODEL="qwen2.5:7b-instruct"
readonly OLLAMA_MODEL_MANIFEST="manifests/registry.ollama.ai/library/qwen2.5/7b-instruct"
readonly ALL_KNOWN_CONTAINERS=(aegis-postgres aegis-api aegis-frontend aegis-edge aegis-ml-worker aegis-ollama)

# Migrations, strictly in this order: file | marker | sha256 of the file at the release.
# marker "v:<version>" = row in schema_migrations; "t:<table>" = the file registers nothing
# itself (0004 registers it later), so the table it creates proves it ran.
readonly MIGRATIONS=(
  "0001_foundation/0001_foundation.up.sql|v:0001|3ef96ca8d51975145df3db6641c217dab5d3ab25cab5717a3487d868c5136a12"
  "0002_simulation/0002_simulation.up.sql|v:0002|e2abe9a61474de8ef5adcba7c9dd8bce8003483bf38cefea8364160cecdab276"
  "0002_ml_foundation.sql|t:ml_dataset|8b03ad1566c8ca84de96463788bd55c63e8acbe1861a4e31f500833a3b04d40e"
  "0003_risk_response.sql|t:risk_register_entry|26376e7422cedaff29769053d2f6d0b3bdd74273643feee0b303ef47ecb10bb0"
  "0004_migration_registry_repair.sql|v:0004|0dc0fe91b05d235e7ba0b9b43eea08d8b171ed1a9fdac80c92450f9b7e7b3dab"
  "0005_external_ml_dataset_foundation.sql|v:0005|9c90e59952ef9ed269b69caf89f308f0c83f003874f53a00ddd6140e0d15cec1"
  "0006_external_dataset_validation_jobs.sql|v:0006|3adbf5c3eea61047159e0d5d51cadd8492804f79175983ea244468538f535865"
  "0007_dataset_privacy_quality_provenance.sql|v:0007|ad3b33fc3c632cc8b7db8f51f8417dceb947871fde595798e750dbc5a3bfde6c"
  "0008_external_dataset_approval.sql|v:0008|29c4896d0726a9ffe89c314d7da0ce3c4d84c5d8a97d3dba38bab8576877a004"
  "0009_external_training_mapping.sql|v:0009|873168fe093c120bfce6d74e9bd61734e1a221cfb61ad89dd27db2e0e6c8b277"
  "0010_external_mapping_continuous_target.sql|v:0010|93cc8c97c7162611c8576e8a6fbde65c004b903bef8211a2f15122c4de7f0a74"
  "0011_external_dataset_reprofiling.sql|v:0011|80acbfc4546040551ef674ba3619f9b66a9f357fa005d54780874bf0f92796bc"
  "0012_external_training_prep_worker.sql|v:0012|3c3e07c8a2da4f7a54511f383cddf3cd459b078d431eb9a371df063a7e28ecde"
  "0013_security_definer_hardening.sql|v:0013|3c65d282887b808259df4bd1707a6631382a9cc45eee76ee3160f88ae75afc9e"
  "0014_security_definer_owner_hardening.sql|v:0014|0e5d45aedeca4c901a7e94b4c70e97c8939e6709f4bcf43a204470dee767a905"
  "0015_dataset_use_infrastructure_import.sql|v:0015|bf848c0a9c4083da0d70c2285df0e5186e723746eab694ff2ae6940e3e00c684"
  "0016_import_dataset_commit_guard.sql|v:0016|405002d2230f6a266e95586e385bc5998b16cef372cb5077d0561576a9139d66"
  "0017_experimental_external_training.sql|v:0017|5e03e3c0f3c772c0c4f5c1c748539417e855182c28bb993a587d28b59293c69b"
  "0018_financial_parameters.sql|v:0018|31a40445cb2f340bcbd4787a8b52675f6a10ee93be0c6dba1be12603e612b3a2"
)
readonly EXPECTED_REGISTRY="0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014,0015,0016,0017,0018"

# ------------------------------------------------------------------------------ parameters
RELEASE="${AEGIS_RELEASE_COMMIT:-}"
HOST="${AEGIS_PUBLIC_HOSTNAME:-}"
EXPECTED_IP="${AEGIS_EXPECTED_PUBLIC_IP:-}"
ACME_EMAIL="${AEGIS_ACME_EMAIL:-}"
REPO_URL="${AEGIS_REPO_URL:-https://github.com/McTrafka/aegis-nexus.git}"
OLLAMA_IMAGE="${AEGIS_OLLAMA_IMAGE:-}"

# Paths. The production values are fixed by the base compose files (absolute bind mounts under
# /opt/aegis-nexus and /var/lib/aegis-nexus); other values are accepted only in test mode.
TEST_MODE="${AEGIS_INSTALL_TEST_MODE:-0}"
PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
STATE_DIR="${AEGIS_STATE_DIR:-/var/lib/aegis-nexus}"
LOG_ROOT="${AEGIS_LOG_DIR:-/var/log/aegis-nexus}"
LOCK_FILE="${AEGIS_LOCK_FILE:-/run/lock/aegis-cloud-install.lock}"
SYSTEMD_DIR="${AEGIS_SYSTEMD_DIR:-/etc/systemd/system}"
SSHD_DROPIN_DIR="${AEGIS_SSHD_DROPIN_DIR:-/etc/ssh/sshd_config.d}"
OS_RELEASE="${AEGIS_OS_RELEASE:-/etc/os-release}"
LETSENCRYPT_DIR="${AEGIS_LETSENCRYPT_DIR:-/etc/letsencrypt}"
DOCKER_DATA_DIR="${AEGIS_DOCKER_DATA_DIR:-/var/lib/docker}"
FIREWALLD_DIR="${AEGIS_FIREWALLD_DIR:-/etc/firewalld}"
CERTBOT="${AEGIS_CERTBOT:-certbot}"

MODE=install
ISSUE_CERT=0
ACME_STAGING=0
HARDEN_SSH=0
ENABLE_LLM=0
ENABLE_WORKER=0
ENABLE_TRAINING=0
UPGRADE=0
ROLLBACK_UPGRADE=0

usage() { sed -n '2,/^set -E/p' "$0" | sed -n '/^#/p' | sed 's/^# \{0,1\}//'; }

while (( $# )); do
    case "$1" in
        --preflight) MODE=preflight ;;
        --dry-run) MODE=dry-run ;;
        --verify) MODE=verify ;;
        --issue-certificate) ISSUE_CERT=1 ;;
        --acme-staging) ACME_STAGING=1 ;;
        --harden-ssh) HARDEN_SSH=1 ;;
        --enable-llm) ENABLE_LLM=1 ;;
        --enable-worker) ENABLE_WORKER=1 ;;
        --enable-training) ENABLE_TRAINING=1 ;;
        --upgrade) UPGRADE=1 ;;
        --rollback-upgrade) ROLLBACK_UPGRADE=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown argument: $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
done
# An add-on flag alone changes a finished installation; with --preflight/--dry-run/--verify it only checks.
if (( ENABLE_LLM || ENABLE_WORKER || ENABLE_TRAINING )) && [[ "$MODE" == install ]]; then MODE=addon; fi
# --upgrade alone changes a finished installation; with --preflight/--dry-run it only checks (--verify stays plain).
if (( UPGRADE )) && [[ "$MODE" == install ]]; then MODE=upgrade; fi

# ------------------------------------------------------------------------------ output
LOG_FILE=""
STEP="start"
FAILURES=0
STARTED_BY_RUN=()

say() { echo "$*"; }
section() { STEP="$1"; echo; echo "=== $1 ==="; }
ok() { echo "  ok: $*"; }
warn() { echo "  WARNING: $*"; }
plan() { echo "  plan: $*"; }
fail() { echo "STOP [$STEP]: $*" >&2; exit 1; }
# check NAME CONDITION...: used by read-only modes to collect every failure instead of stopping.
check() {
    local name="$1"; shift
    if "$@"; then ok "$name"; else echo "  FAIL: $name" >&2; FAILURES=$((FAILURES + 1)); fi
}

# ------------------------------------------------------------------------------ validation
valid_commit() { [[ "$1" =~ ^[0-9a-f]{40}$ ]]; }
valid_hostname() {
    local h="$1" label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    (( ${#h} >= 4 && ${#h} <= 253 )) && [[ "$h" =~ ^(${label}\.)+[a-z]{2,63}$ ]]
}
valid_ipv4() {
    local o='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
    [[ "$1" =~ ^${o}\.${o}\.${o}\.${o}$ ]]
}
valid_email() {
    local label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    (( ${#1} <= 254 )) && [[ "$1" =~ ^[A-Za-z0-9._%+-]{1,64}@(${label}\.)+[a-z]{2,63}$ ]]
}
valid_repo_url() {
    [[ "$1" =~ ^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._/-]+$ || "$1" =~ ^file:///[A-Za-z0-9._/-]+$ ]] \
        && [[ "$1" != *..* ]]
}
valid_path() { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* && "$1" != */ ]]; }
# An image reference pinned by digest: repository[:tag]@sha256:<64 hex>. A bare tag is refused.
valid_ollama_image() { [[ "$1" =~ ^[a-z0-9][a-z0-9._/:-]{0,200}@sha256:[0-9a-f]{64}$ ]]; }

validate_parameters() {
    valid_commit "$RELEASE" || fail "AEGIS_RELEASE_COMMIT must be a full 40-character lowercase commit SHA"
    valid_hostname "$HOST" || fail "AEGIS_PUBLIC_HOSTNAME must be a lowercase fully qualified DNS name"
    valid_ipv4 "$EXPECTED_IP" || fail "AEGIS_EXPECTED_PUBLIC_IP must be an IPv4 address"
    valid_repo_url "$REPO_URL" || fail "AEGIS_REPO_URL must be an https:// URL without special characters"
    if (( ISSUE_CERT )); then
        valid_email "$ACME_EMAIL" || fail "--issue-certificate needs AEGIS_ACME_EMAIL (a plain e-mail address)"
    elif [[ -n "$ACME_EMAIL" ]]; then
        valid_email "$ACME_EMAIL" || fail "AEGIS_ACME_EMAIL is not a plain e-mail address"
    fi
    (( ACME_STAGING == 0 || ISSUE_CERT == 1 )) || fail "--acme-staging is only meaningful with --issue-certificate"
    (( ! ROLLBACK_UPGRADE || UPGRADE )) || fail "--rollback-upgrade is used together with --upgrade"
    if (( UPGRADE )); then
        [[ "$MODE" != verify ]] || fail "--upgrade does not combine with --verify: run --verify on its own after the upgrade"
        (( ! ENABLE_LLM && ! ENABLE_WORKER && ! ENABLE_TRAINING && ! ISSUE_CERT && ! HARDEN_SSH )) \
            || fail "--upgrade does not combine with --enable-*, --issue-certificate or --harden-ssh (run them separately)"
    fi
    if (( ENABLE_LLM || ENABLE_WORKER || ENABLE_TRAINING )); then
        (( ! ISSUE_CERT && ! HARDEN_SSH )) \
            || fail "--enable-llm/--enable-worker/--enable-training do not combine with --issue-certificate or --harden-ssh (run them separately)"
    fi
    [[ -z "$OLLAMA_IMAGE" ]] || ! (( ENABLE_LLM )) || valid_ollama_image "$OLLAMA_IMAGE" \
        || fail "AEGIS_OLLAMA_IMAGE must be pinned by digest (repository@sha256:<64 hex>)"
    local name
    for name in PROJECT_DIR STATE_DIR LOG_ROOT LOCK_FILE SYSTEMD_DIR SSHD_DROPIN_DIR OS_RELEASE LETSENCRYPT_DIR DOCKER_DATA_DIR FIREWALLD_DIR; do
        valid_path "${!name}" || fail "$name is not a plain absolute path"
    done
    if [[ "$TEST_MODE" != 1 ]]; then
        [[ "$PROJECT_DIR" == /opt/aegis-nexus && "$STATE_DIR" == /var/lib/aegis-nexus ]] \
            || fail "PROJECT_DIR and STATE_DIR are fixed by the compose files (/opt/aegis-nexus, /var/lib/aegis-nexus)"
    fi
    # CI must never reach the production ACME service.
    if (( ISSUE_CERT && ! ACME_STAGING )) && [[ "${GITHUB_ACTIONS:-}" == true || "${CI:-}" == true ]] \
       && [[ "$(command -v "$CERTBOT" || true)" == /usr/* ]]; then
        fail "refusing to request a production certificate from CI"
    fi
}

# ------------------------------------------------------------------------------ helpers
TLS_DIR() { echo "$STATE_DIR/edge-tls"; }
ACME_DIR() { echo "$STATE_DIR/acme-webroot"; }
INSTALL_STATE() { echo "$STATE_DIR/cloud-install/state"; }

# Opt-in overlays, set from the recorded install state (load_overlay_state) or by the step that
# enables them. Off on a default installation: then the files are exactly the three below.
LLM_ON=0
WORKER_ON=0
TRAINING_ON=0
# Resume of an add-on run that started and did not finish (see load_overlay_state): the unfinished
# part is not held to the finished-installation checks, everything else still is.
LLM_RESUME=0
TRAINING_RESUME=0
# --upgrade: OLD_RELEASE is the commit recorded as completed; VERIFY_PHASE "previous" checks the stack of
# that release with the constants of this (newer) installer relaxed where they name the new release only.
OLD_RELEASE=""
UPGRADE_KIND=""
UPGRADE_REASON=""
UPGRADE_NEEDS_FETCH=0
UPGRADE_ACTIVE=0
VERIFY_PHASE=current
PROBE_IMAGE=""

# compose.worker.yaml (its ml-worker is in the "worker" profile) is only ever loaded before
# compose.cloud.yaml and compose.cloud-worker.yaml, so the api never publishes a port or loses Secure cookies.
compose() {
    local files=(-f "$PROJECT_DIR/compose.yaml" -f "$PROJECT_DIR/compose.backend.yaml") profile=()
    if (( WORKER_ON )); then files+=(-f "$PROJECT_DIR/compose.worker.yaml"); profile=(--profile worker); fi
    files+=(-f "$PROJECT_DIR/compose.cloud.yaml")
    if (( WORKER_ON )); then files+=(-f "$PROJECT_DIR/compose.cloud-worker.yaml"); fi
    if (( LLM_ON )); then files+=(-f "$PROJECT_DIR/compose.cloud-llm.yaml"); fi
    docker compose --project-directory "$PROJECT_DIR" --env-file "$PROJECT_DIR/.env" "${files[@]}" "${profile[@]}" "$@"
}

# Containers that belong to the stack as configured now, and the opt-in ones that must be absent.
refresh_containers() {
    ACTIVE_CONTAINERS=("${CONTAINERS[@]}")
    INACTIVE_CONTAINERS=()
    if (( WORKER_ON )); then ACTIVE_CONTAINERS+=("$WORKER_CONTAINER"); else INACTIVE_CONTAINERS+=("$WORKER_CONTAINER"); fi
    if (( LLM_ON )); then
        ACTIVE_CONTAINERS+=("$OLLAMA_CONTAINER")
    elif (( ! LLM_RESUME )); then   # a resumed --enable-llm may find its own stopped container
        INACTIVE_CONTAINERS+=("$OLLAMA_CONTAINER")
    fi
}
refresh_containers

load_overlay_state() {
    if [[ "$(state_value llm)" == enabled ]]; then
        LLM_ON=1
        [[ -n "$OLLAMA_IMAGE" ]] || OLLAMA_IMAGE="$(env_value AEGIS_OLLAMA_IMAGE)"
    fi
    if [[ "$(state_value worker)" == enabled ]]; then WORKER_ON=1; fi
    if [[ "$(state_value training)" == enabled ]]; then TRAINING_ON=1; fi
    # An earlier run of the same flag started the add-on and stopped before recording it: llm_image is
    # written before aegis-ollama starts, training_started before the flag and the database switch change.
    if (( ! LLM_ON && ENABLE_LLM )) && [[ -n "$(state_value llm_image)" ]]; then
        LLM_RESUME=1
        [[ -n "$OLLAMA_IMAGE" ]] || OLLAMA_IMAGE="$(state_value llm_image)"
    fi
    if (( WORKER_ON && ! TRAINING_ON && ENABLE_TRAINING )) && [[ -n "$(state_value training_started)" ]]; then
        TRAINING_RESUME=1
    fi
    refresh_containers
    # compose.cloud-llm.yaml refuses to render without the image; the shell value wins over .env.
    if [[ -n "$OLLAMA_IMAGE" ]]; then export AEGIS_OLLAMA_IMAGE="$OLLAMA_IMAGE"; fi
    return 0
}

version_ge() { [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" == "$2" ]]; }

container_running() { [[ "$(docker container inspect -f '{{.State.Running}}' "$1" 2>/dev/null || true)" == true ]]; }
container_exists() { docker container inspect "$1" >/dev/null 2>&1; }
container_health() { docker container inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$1" 2>/dev/null || echo missing; }

wait_healthy() {
    local name="$1" timeout="${2:-180}" waited=0 status
    while (( waited < timeout )); do
        status="$(container_health "$name")"
        [[ "$status" == healthy ]] && { ok "$name healthy"; return 0; }
        [[ "$status" == unhealthy || "$status" == missing ]] && break
        sleep 2; waited=$((waited + 2))
    done
    fail "$name is not healthy (status: $(container_health "$name"))"
}

# psql inside the postgres container as the database owner; SQL on stdin, never in arguments.
psql_in() {
    docker exec -i aegis-postgres sh -c 'exec psql -X -q -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' psql "$@"
}
sql_scalar() { printf '%s\n' "$1" | psql_in; }

# Two statements on purpose: PostgreSQL resolves every table named in a statement, even in a
# branch that never runs, so a single CASE over a missing schema_migrations fails on a new database.
registry_versions() {
    [[ "$(sql_scalar "SELECT to_regclass('public.schema_migrations') IS NOT NULL")" == t ]] || { echo ""; return 0; }
    sql_scalar "SELECT coalesce(string_agg(version, ',' ORDER BY version), '') FROM schema_migrations"
}

env_value() { sed -n "s/^$1=//p" "$PROJECT_DIR/.env" 2>/dev/null | tail -1; }

# Replace one KEY=value line of .env atomically (same directory, mode 0600).
set_env_value() {
    local key="$1" value="$2" tmp
    tmp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
    awk -v k="$key" -v v="$value" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; next } { print }' \
        "$PROJECT_DIR/.env" > "$tmp"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$PROJECT_DIR/.env"
}

# Replace the KEY=value line of .env, or append it (atomic, mode 0600).
ensure_env_value() {
    local key="$1" value="$2" tmp
    tmp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
    awk -v k="$key" -v v="$value" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; done = 1; next } { print } END { if (!done) print k "=" v }' \
        "$PROJECT_DIR/.env" > "$tmp"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$PROJECT_DIR/.env"
}

# record_state KEY VALUE [KEY VALUE ...] [-KEY ...]: all pairs land in the state file (and the -KEY ones are removed) with one rename(2).
record_state() {
    local file tmp key
    file="$(INSTALL_STATE)"
    install -d -m 0700 "$(dirname "$file")"
    touch "$file"; chmod 0600 "$file"
    tmp="$(mktemp "$file.XXXXXX")"
    cp "$file" "$tmp"
    while (( $# )); do
        if [[ "$1" == -* ]]; then   # -KEY: remove the key (an upgrade clears its working keys in the same rename)
            grep -v "^${1#-}=" "$tmp" > "$tmp.next" || true
            mv -f "$tmp.next" "$tmp"
            shift
            continue
        fi
        (( $# >= 2 )) || break
        key="$1"
        grep -v "^$key=" "$tmp" > "$tmp.next" || true
        echo "$key=$2" >> "$tmp.next"
        mv -f "$tmp.next" "$tmp"
        shift 2
    done
    chmod 0600 "$tmp"
    mv -f "$tmp" "$file"
}
state_value() { sed -n "s/^$1=//p" "$(INSTALL_STATE)" 2>/dev/null | tail -1; }



# ------------------------------------------------------------------------------ installation state
dir_empty() { [[ ! -e "$1" ]] || { [[ -d "$1" && ! -L "$1" ]] && [[ -z "$(ls -A "$1")" ]]; }; }

# fresh | resume | installed | conflict: <reason>
installation_state() {
    local name
    if dir_empty "$PROJECT_DIR"; then
        dir_empty "$STATE_DIR/postgres/data" || { echo "conflict: $STATE_DIR/postgres/data has data but $PROJECT_DIR is empty"; return; }
        for name in "${ALL_KNOWN_CONTAINERS[@]}"; do
            container_exists "$name" && { echo "conflict: container $name exists but $PROJECT_DIR is empty"; return; }
        done
        echo fresh; return
    fi
    [[ -d "$PROJECT_DIR/.git" && ! -L "$PROJECT_DIR" ]] || { echo "conflict: $PROJECT_DIR exists and is not a Git checkout"; return; }
    local head recorded
    if [[ -n "$(state_value upgrade_started)" ]]; then
        echo "conflict: an upgrade from $(state_value upgrade_from) to $(state_value upgrade_to) did not finish: run the installer of $(state_value upgrade_to) with --upgrade to continue it, or with --upgrade --rollback-upgrade to put the previous release back (README_DEPLOY_CLOUD_DEMO.md section 13)"
        return
    fi
    head="$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || true)"
    [[ "$head" == "$RELEASE" ]] || { echo "conflict: $PROJECT_DIR is at ${head:-?}, not $RELEASE (a plain run does not move the checkout: use --upgrade with the installer of the target commit, README_DEPLOY_CLOUD_DEMO.md section 13)"; return; }
    git -C "$PROJECT_DIR" symbolic-ref -q HEAD >/dev/null && { echo "conflict: $PROJECT_DIR is on a branch, expected a detached checkout"; return; }
    local unexpected
    unexpected="$(checkout_unexpected)"
    [[ -z "$unexpected" ]] || { echo "conflict: $PROJECT_DIR has local changes: $unexpected"; return; }
    installer_matches_release || { echo "conflict: this installer ($SELF) differs from install_cloud_demo.sh in $RELEASE"; return; }
    git -C "$PROJECT_DIR" merge-base --is-ancestor "$RELEASE" refs/remotes/origin/main 2>/dev/null \
        || { echo "conflict: $RELEASE is not in the local origin/main of $PROJECT_DIR"; return; }
    recorded="$(state_value commit)"
    [[ -z "$recorded" || "$recorded" == "$RELEASE" ]] || { echo "conflict: the install state records commit $recorded"; return; }
    if [[ "$(state_value completed)" == "$RELEASE" ]]; then echo installed; else echo resume; fi
}

# Tracked changes, and every untracked or ignored file outside the runtime allowlist (.env, the
# three secret files, the two worker secrets of --enable-worker, the API's import directory). Prints up to five offending paths.
checkout_unexpected() {
    local changed path bad=()
    changed="$(git --no-optional-locks -C "$PROJECT_DIR" status --porcelain --untracked-files=no | head -5 | xargs)"
    [[ -z "$changed" ]] || { echo "tracked: $changed"; return; }
    while IFS= read -r -d '' path; do
        case "$path" in
            .env|secrets/postgres_admin_password|secrets/app_db_password|secrets/ml_fingerprint_key|import/?*) ;;
            secrets/worker_db_password|secrets/ml_split_key) ;;   # generated by --enable-worker (v14_6b_worker_activate.sh --prepare)
            *) bad+=("$path") ;;
        esac
    done < <(git -C "$PROJECT_DIR" ls-files --others -z)   # untracked AND ignored (no exclude rules)
    (( ${#bad[@]} == 0 )) || echo "untracked or ignored: ${bad[*]:0:5}"
}

# The script being run must be the installer of the release it installs.
installer_matches_release() {
    cmp -s <(git -C "$PROJECT_DIR" show "$RELEASE:install_cloud_demo.sh" 2>/dev/null) "$SELF"
}

# The release tree must be exactly what this installer was written for.
verify_release_tree() {
    local entry file sum want
    for file in compose.yaml compose.backend.yaml compose.cloud.yaml compose.cloud-llm.yaml compose.worker.yaml compose.cloud-worker.yaml deploy/cloud/require-compose.sh \
                deploy/cloud/certbot/deploy-hook.sh deploy/cloud/edge/bootstrap/edge.conf.template \
                deploy/cloud/edge/https/edge.conf.template deploy/cloud/systemd/$SERVICE_UNIT \
                deploy/cloud/systemd/$TIMER_UNIT deploy/cloud/ssh/$SSH_DROPIN "$CONTRACT_FILE" \
                scripts/v14_6b1_security_checks.sql scripts/v14_6b2_security_checks.sql scripts/v14_6b_release_checks.sql \
                scripts/v14_6b_worker_activate.sh scripts/v14_6b_split_key_id.py scripts/v14_6b_role_password.py; do
        [[ -f "$PROJECT_DIR/$file" && ! -L "$PROJECT_DIR/$file" ]] || fail "release file missing: $file"
    done
    [[ -x "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh" ]] || fail "deploy hook is not executable"
    for entry in "${MIGRATIONS[@]}"; do
        IFS='|' read -r file _ want <<<"$entry"
        sum="$(sha256sum "$PROJECT_DIR/migrations/$file" 2>/dev/null | cut -d' ' -f1)"
        [[ "$sum" == "$want" ]] || fail "migration $file differs from the verified release (sha256 ${sum:-missing})"
    done
    grep -qx "    image: $API_IMAGE" "$PROJECT_DIR/compose.backend.yaml" || fail "compose.backend.yaml does not use $API_IMAGE"
    grep -qx "    image: $FRONTEND_IMAGE" "$PROJECT_DIR/compose.backend.yaml" || fail "compose.backend.yaml does not use $FRONTEND_IMAGE"
    grep -qx "    image: $POSTGRES_IMAGE" "$PROJECT_DIR/compose.yaml" || fail "compose.yaml does not use $POSTGRES_IMAGE"
    grep -qx "    image: $EDGE_IMAGE" "$PROJECT_DIR/compose.cloud.yaml" || fail "compose.cloud.yaml does not pin the edge image"
    grep -q "\"version\": \"0.12.1-working\"" "$PROJECT_DIR/frontend/package.json" || fail "frontend/package.json is not 0.12.1-working"
    grep -q "contract/${CONTRACT_FILE##*/}" "$PROJECT_DIR/frontend/package.json" || fail "frontend types are not generated from $CONTRACT_FILE"
    ok "release tree: files, migration checksums (${#MIGRATIONS[@]}), image versions, contract"
}

# What the compose check expects of the training flag: 1, 0, or "any" while --enable-training is resumed.
training_expect() { if (( TRAINING_RESUME )); then echo any; else echo "$TRAINING_ON"; fi; }

# Only the edge publishes ports; exactly the four services (plus aegis-ollama when the LLM is on);
# flags and images as expected. The LLM service may only sit on the internal network.
check_compose_config() {
    local config
    config="$(compose config --format json)" || return 1
    python3 -c '
import json, sys
doc = json.loads(sys.stdin.read())
c = doc["services"]
llm, llm_image, worker, training = sys.argv[5] == "1", sys.argv[6], sys.argv[7] == "1", sys.argv[8]
api, edge = c["api"]["environment"], c["edge"]
base = ["postgres", "api", "frontend", "edge"]
assert set(c) == set(base) | ({"ollama"} if llm else set()) | ({"ml-worker"} if worker else set()), sorted(c)
published = {n: s["ports"] for n, s in c.items() if s.get("ports")}
assert set(published) == {"edge"}, published
assert sorted((p["published"], p["target"]) for p in published["edge"]) == [("443", 8443), ("80", 8080)], published
assert api["AEGIS_COOKIE_SECURE"] == "true" and api["AEGIS_LLM_DRAFT_ENABLED"] == "false"
if worker:
    w = c["ml-worker"]
    assert w["image"] == sys.argv[2], w["image"]
    assert api["AEGIS_ML_WORKER_ENABLED"] in ("true", "false") and w["environment"]["AEGIS_ML_WORKER_ENABLED"] == api["AEGIS_ML_WORKER_ENABLED"]
    assert w["environment"]["AEGIS_ML_EXTERNAL_TRAINING_ENABLED"] == api["AEGIS_ML_EXTERNAL_TRAINING_ENABLED"]
    flag = api["AEGIS_ML_EXTERNAL_TRAINING_ENABLED"]
    if training == "any":   # a resumed --enable-training: the flag in .env may or may not be on yet
        assert flag in ("true", "false"), flag
    else:
        assert flag == ("true" if training == "1" else "false"), flag
    assert list(w.get("networks") or {}) == ["aegis-internal"], w.get("networks")
    assert not w.get("ports") and not w.get("expose")
    assert w.get("read_only") is True and w.get("cap_drop") == ["ALL"] and w.get("user") == "10001:10001"
    assert [v for v in w.get("volumes") or [] if not v.get("read_only")] == [], w.get("volumes")
    assert not any(x.get("source") == "ml_split_key" for x in api.get("secrets") or []), "split key mounted into the api"
    assert doc["networks"]["aegis-internal"].get("internal") is True
else:
    assert api["AEGIS_ML_WORKER_ENABLED"] == "false"
    assert "AEGIS_ML_EXTERNAL_TRAINING_ENABLED" not in api, "training switched on"
images = {n: c[n]["image"] for n in base}
assert images == dict(zip(base, sys.argv[1:5])), images
if llm:
    ollama = c["ollama"]
    assert ollama["image"] == llm_image, ollama["image"]
    assert list(ollama.get("networks") or {}) == ["aegis-internal"], ollama.get("networks")
    assert doc["networks"]["aegis-internal"].get("internal") is True
    assert not ollama.get("ports") and not ollama.get("expose")
    assert ollama.get("read_only") is True and ollama.get("cap_drop") == ["ALL"] and ollama.get("user") == "10001:10001"
    assert [v for v in ollama["volumes"] if not v.get("read_only")] == [], ollama["volumes"]
    assert api["AEGIS_LLM_EXPLAIN_ENABLED"] == "true" and api["AEGIS_LLM_EXPLAIN_FINANCIAL_ENABLED"] == "true"
    assert api["AEGIS_LLM_BASE_URL"] == "http://ollama:11434"
else:
    assert "AEGIS_LLM_EXPLAIN_ENABLED" not in api and "AEGIS_LLM_EXPLAIN_FINANCIAL_ENABLED" not in api, "explanation switched on"
' "$POSTGRES_IMAGE" "$API_IMAGE" "$FRONTEND_IMAGE" "$EDGE_IMAGE" "$LLM_ON" "$OLLAMA_IMAGE" "$WORKER_ON" "$(training_expect)" <<<"$config"
}

# One line per add-on run that started and did not finish, when this run does not continue it. A plain
# re-run (and a run of another add-on) stops on it instead of treating the leftovers as drift to ignore.
unfinished_addons() {
    if (( ! LLM_ON && ! LLM_RESUME )) && [[ -n "$(state_value llm_image)" ]] && container_exists "$OLLAMA_CONTAINER"; then
        echo "an earlier --enable-llm did not finish ($OLLAMA_CONTAINER exists but llm=enabled is not recorded): run the installer again with --enable-llm (AEGIS_OLLAMA_IMAGE=$(state_value llm_image)) to finish it, or roll it back as README_DEPLOY_CLOUD_DEMO.md section 11 describes"
    fi
    if (( ! TRAINING_ON && ! TRAINING_RESUME )) && [[ -n "$(state_value training_started)" ]]; then
        echo "an earlier --enable-training did not finish (the flag in .env and the database switch may already be on): run the installer again with --enable-training to finish it, or roll it back as README_DEPLOY_CLOUD_DEMO.md section 12 describes"
    fi
}

# ------------------------------------------------------------------------------ preflight
existing_ancestor() { local p="$1"; while [[ ! -e "$p" ]]; do p="$(dirname "$p")"; done; echo "$p"; }
free_gib() { df -Pk "$(existing_ancestor "$1")" | awk 'NR == 2 { print int($4 / 1048576) }'; }

endpoint_reachable() {
    local url="$1" code
    code="$(curl -sS -o /dev/null --proto '=https' --max-time 15 -w '%{http_code}' "$url" 2>/dev/null || true)"
    [[ "$code" =~ ^(200|204|301|302|401|403)$ ]]
}

repo_reachable() {
    GIT_TERMINAL_PROMPT=0 git ls-remote --exit-code "$REPO_URL" refs/heads/main >/dev/null 2>&1
}

dns_matches() {
    local addresses
    addresses="$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{ print $1 }' | sort -u | xargs)"
    [[ "$addresses" == "$EXPECTED_IP" ]]
}

ports_free_or_edge() {
    local listening
    listening="$(ss -Htln 2>/dev/null | awk '{ print $4 }' | grep -E '(^|:)(80|443)$' || true)"
    [[ -z "$listening" ]] || container_running aegis-edge
}

docker_selinux() { docker info --format '{{json .SecurityOptions}}' 2>/dev/null | grep -q 'name=selinux'; }
compose_version_ok() {
    local v; v="$(docker compose version --short 2>/dev/null || true)"; v="${v#v}"
    [[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+ ]] && version_ge "${BASH_REMATCH[0]}" "$MIN_COMPOSE"
}
os_field() { sed -n "s/^$1=//p" "$OS_RELEASE" 2>/dev/null | tr -d '"' | tail -1; }   # parsed, never sourced
os_version_is_9() { local v; v="$(os_field VERSION_ID)"; [[ "$v" == 9 || "$v" == 9.* ]]; }
# Rocky Linux 9 and AlmaLinux 9 are the same family (RHEL 9 rebuilds): same checks, same installer.
os_is_el9() { [[ "$(os_field ID)" == rocky || "$(os_field ID)" == almalinux ]] && os_version_is_9; }
sshd_on_22() { [[ "$(sshd -T 2>/dev/null | awk '$1 == "port" { print $2 }' | xargs)" == 22 ]]; }

# ------------------------------------------------------------------------------ LLM (opt-in)
ollama_dir() { echo "$STATE_DIR/ollama/models"; }
# The weights are filled offline (docs/llm_draft/RUNBOOK_LINUX.md): a real directory with the blobs
# and the manifest of the model that compose.cloud-llm.yaml names.
ollama_weights_ok() {
    local dir; dir="$(ollama_dir)"
    [[ -d "$dir" && ! -L "$dir" && -d "$dir/blobs" && -f "$dir/$OLLAMA_MODEL_MANIFEST" && ! -L "$dir/$OLLAMA_MODEL_MANIFEST" ]] \
        && [[ -n "$(ls -A "$dir/blobs" 2>/dev/null)" ]]
}
ollama_image_present() { docker image inspect "$OLLAMA_IMAGE" >/dev/null 2>&1; }
# The stack with compose.cloud-llm.yaml renders, and only aegis-ollama is added, on the internal network.
llm_stack_renders() {
    local saved="$LLM_ON" rc=0
    LLM_ON=1
    check_compose_config || rc=1
    LLM_ON="$saved"
    return "$rc"
}

preflight_llm() {
    check "LLM: AEGIS_OLLAMA_IMAGE is pinned by digest (repository@sha256:<64 hex>)" valid_ollama_image "$OLLAMA_IMAGE"
    if valid_ollama_image "$OLLAMA_IMAGE"; then
        check "LLM: image $OLLAMA_IMAGE is present locally (loaded offline; never pulled by this installer)" ollama_image_present
    fi
    check "LLM: weights in $(ollama_dir) hold blobs and the manifest of $OLLAMA_MODEL (loaded offline)" ollama_weights_ok
    if valid_ollama_image "$OLLAMA_IMAGE" && [[ -f "$PROJECT_DIR/compose.cloud-llm.yaml" ]]; then
        check "LLM: compose config with compose.cloud-llm.yaml: ollama only on aegis-internal, no ports, read-only weights; api keeps Secure cookies" llm_stack_renders
    fi
}

# ------------------------------------------------------------------------------ worker (opt-in)
worker_files_present() {
    local file
    for file in compose.worker.yaml compose.cloud-worker.yaml scripts/v14_6b_worker_activate.sh \
                scripts/v14_6b_split_key_id.py scripts/v14_6b_role_password.py; do
        [[ -f "$PROJECT_DIR/$file" && ! -L "$PROJECT_DIR/$file" ]] || return 1
    done
}
worker_secrets_present() { [[ -f "$PROJECT_DIR/secrets/worker_db_password" && -f "$PROJECT_DIR/secrets/ml_split_key" ]]; }
worker_stack_renders() {
    local saved="$WORKER_ON" rc=0
    WORKER_ON=1
    check_compose_config || rc=1
    WORKER_ON="$saved"
    return "$rc"
}

preflight_worker() {
    if (( ENABLE_TRAINING && ! ENABLE_WORKER && ! WORKER_ON )); then
        check "training: --enable-training needs the worker (--enable-worker in this run or an earlier one)" false
    fi
    check "worker: release files (compose.worker.yaml, compose.cloud-worker.yaml, activation script and helpers) are in the checkout" worker_files_present
    check "worker: $STATE_DIR/ml-quarantine exists (mounted read-only into the worker)" test -d "$STATE_DIR/ml-quarantine"
    if (( WORKER_ON )); then
        say "  info: the worker is already enabled; the compose config check above covers its overlay"
    elif worker_secrets_present && [[ -f "$PROJECT_DIR/compose.cloud-worker.yaml" ]]; then
        check "worker: compose config with compose.worker.yaml + compose.cloud-worker.yaml: ml-worker only on aegis-internal, no ports, api keeps Secure cookies" worker_stack_renders
    else
        say "  info: the worker secrets do not exist yet; the rendered worker stack is checked by the activation script (--prepare) after they are generated"
    fi
}

# ------------------------------------------------------------------------------ network and firewall
# The public interface is the one of the IPv4 default route; its firewalld zone (runtime and
# permanent must agree; an unassigned interface uses the default zone) is the zone that must end
# up with exactly ssh/http/https. Several default-route interfaces are ambiguous: stop. IPv6 is
# not supported yet: a global IPv6 address or an IPv6 default route stops the installer.
default_route_iface() {
    local devs
    devs="$(ip -4 route show default 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "dev") print $(i + 1) }' | sort -u | xargs)"
    [[ -n "$devs" && "$devs" != *" "* ]] || return 1
    echo "$devs"
}
ipv6_absent() { [[ -z "$(ip -6 route show default 2>/dev/null)" && -z "$(ip -6 addr show scope global 2>/dev/null)" ]]; }

external_zone() {
    local iface default runtime permanent
    iface="$(default_route_iface)" || return 1
    default="$(firewall-cmd --get-default-zone 2>/dev/null)" || return 1
    runtime="$(firewall-cmd --get-zone-of-interface="$iface" 2>/dev/null)" || runtime="$default"
    permanent="$(firewall-cmd --permanent --get-zone-of-interface="$iface" 2>/dev/null)" || permanent="$default"
    [[ -n "$runtime" && "$runtime" == "$permanent" ]] || return 1
    echo "$runtime"
}

fw() { firewall-cmd --permanent --zone="$ZONE" "$@"; }
zone_services() { fw --list-services | tr ' ' '\n' | sed '/^$/d' | sort | xargs; }

# Every zone setting that can open access, except services and ports (which the installer manages).
zone_problems() {
    local target problems=() zone line other
    target="$(fw --get-target)"
    [[ "$target" == default || "$target" == DROP || "$target" == "%%REJECT%%" || "$target" == REJECT ]] \
        || problems+=("target $target")
    [[ -z "$(fw --list-rich-rules)" ]] || problems+=("rich rules")
    [[ -z "$(fw --list-source-ports | xargs)" ]] || problems+=("source ports: $(fw --list-source-ports | xargs)")
    [[ -z "$(fw --list-forward-ports | xargs)" ]] || problems+=("forward ports: $(fw --list-forward-ports | xargs)")
    [[ -z "$(fw --list-protocols | xargs)" ]] || problems+=("protocols: $(fw --list-protocols | xargs)")
    if fw --query-masquerade >/dev/null 2>&1; then problems+=("masquerade"); fi
    # another active zone bound to source addresses could accept traffic before this zone
    zone=""
    while IFS= read -r line; do
        if [[ "$line" != " "* ]]; then zone="$line"; continue; fi
        other="$(xargs <<<"$line")"
        [[ "$zone" != "$ZONE" && "$other" == sources:* ]] && problems+=("zone $zone has $other")
    done < <(firewall-cmd --get-active-zones 2>/dev/null)
    echo "${problems[*]}"
}

firewall_plan() {
    echo "zone=$ZONE (interface $(default_route_iface 2>/dev/null)) services=[$(zone_services)] ports=[$(fw --list-ports | xargs)] target=[http https ssh] ports-target=[]"
}

preflight() {
    section "PREFLIGHT (read-only)"
    say "  installer $SCRIPT_VERSION ($SELF, sha256 $(sha256sum "$SELF" | cut -d' ' -f1)), release $RELEASE, host $HOST -> $EXPECTED_IP, repo $REPO_URL"
    check "running as root" test "$(id -u)" = 0
    check "architecture x86_64" test "$(uname -m)" = x86_64
    check "Rocky Linux 9 or AlmaLinux 9 ($OS_RELEASE)" os_is_el9
    check "SELinux Enforcing" test "$(getenforce 2>/dev/null || true)" = Enforcing
    check "Docker daemon reachable" docker info --format '{{.ServerVersion}}'
    check "Docker runs with SELinux support (selinux-enabled)" docker_selinux
    check "Docker Compose >= $MIN_COMPOSE (!reset support)" compose_version_ok
    check "clock synchronised (NTP)" test "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)" = yes
    check "DNS: $HOST resolves only to $EXPECTED_IP" dns_matches
    local url
    for url in "https://registry-1.docker.io/v2/" "https://registry.npmjs.org/" "https://pypi.org/simple/" \
               "https://acme-v02.api.letsencrypt.org/directory"; do
        check "reachable: $url" endpoint_reachable "$url"
    done
    check "ports 80/443 free (or held by aegis-edge)" ports_free_or_edge
    check "free space >= $MIN_FREE_GIB GiB under $STATE_DIR ($(free_gib "$STATE_DIR") GiB)" \
        test "$(free_gib "$STATE_DIR")" -ge "$MIN_FREE_GIB"
    check "free space >= $MIN_FREE_GIB GiB under $DOCKER_DATA_DIR ($(free_gib "$DOCKER_DATA_DIR") GiB)" \
        test "$(free_gib "$DOCKER_DATA_DIR")" -ge "$MIN_FREE_GIB"
    check "certbot installed" command -v "$CERTBOT"
    local tool
    for tool in openssl git curl python3 flock ss getent sha256sum; do check "$tool installed" command -v "$tool"; done
    check "firewalld running" test "$(firewall-cmd --state 2>/dev/null || true)" = running
    check "exactly one IPv4 default-route interface ($(default_route_iface 2>/dev/null || echo ambiguous))" default_route_iface
    check "no global IPv6 address and no IPv6 default route (IPv6 is not supported yet)" ipv6_absent
    if ZONE="$(external_zone)"; then
        ok "firewalld zone of the public interface: $ZONE (runtime = permanent)"
        local problems; problems="$(zone_problems)"
        check "zone $ZONE: target not ACCEPT, no rich rules/source ports/forward ports/protocols/masquerade, no source-bound zones${problems:+ (found: $problems)}" test -z "$problems"
    else
        check "firewalld zone of the public interface resolved (runtime = permanent)" false
    fi
    check "sshd listens on port 22 (firewall keeps the ssh service)" sshd_on_22
    local state
    if (( UPGRADE )); then
        upgrade_check
        state="$UPGRADE_KIND${UPGRADE_REASON:+: $UPGRADE_REASON}"
    else
        state="$(installation_state)"
    fi
    check "installation state: $state" test "${state%%:*}" != conflict
    local unfinished
    while IFS= read -r unfinished; do check "add-on: $unfinished" false; done < <(unfinished_addons)
    # Only a fresh install clones. A resume or re-run works from the verified local checkout
    # (detached at RELEASE, in its origin/main, clean, same installer): no remote, no credentials.
    if [[ "$state" == fresh ]]; then
        check "repository: git ls-remote $REPO_URL refs/heads/main (GIT_ASKPASS if set; credentials never printed)" repo_reachable
    elif [[ "$state" == resume || "$state" == installed ]]; then
        say "  info: repository not contacted: the local checkout is verified (no Git credentials needed)"
    fi
    if [[ "$state" == resume || "$state" == installed ]]; then
        check "compose config: only edge publishes ports, $(( ${#ACTIVE_CONTAINERS[@]} )) services, flags and images" check_compose_config
    elif (( UPGRADE )); then
        say "  info: the compose config of the installed release is not judged by the constants of the target installer; the target tree's config is checked right after its checkout, before anything is built"
    else
        say "  info: compose config is checked by the install before any container starts (no checkout yet)"
    fi
    [[ -n "${ZONE:-}" ]] && say "  firewall now: $(firewall_plan 2>/dev/null || echo unknown)"
    if (( UPGRADE )) && [[ "${state%%:*}" != conflict ]]; then preflight_upgrade; fi
    if (( ENABLE_LLM || ENABLE_WORKER || ENABLE_TRAINING )); then
        check "add-on: the installation of $RELEASE is complete (state: $state); add-ons never run on a fresh or half-done install" test "$state" = installed
        if [[ "$state" == installed ]]; then
            if (( ENABLE_LLM )); then preflight_llm; fi
            if (( ENABLE_WORKER || ENABLE_TRAINING )); then preflight_worker; fi
        fi
    fi
    if (( FAILURES )); then
        echo "PREFLIGHT: $FAILURES check(s) failed" >&2
        return 1
    fi
    say "PREFLIGHT: all checks passed (nothing was changed)"
}

# ------------------------------------------------------------------------------ dry-run
dry_run_plan() {
    section "DRY-RUN PLAN (nothing is changed)"
    local state entry file marker
    state="$(installation_state)"
    say "  installation state: $state"
    say "  release: $RELEASE from $REPO_URL (detached checkout in $PROJECT_DIR; must be in origin/main)"
    say "  images: $POSTGRES_IMAGE, $API_IMAGE (build), $FRONTEND_IMAGE (build), $EDGE_IMAGE"
    say "  compose: docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml (never compose.llm.yaml; compose.worker.yaml and compose.cloud-*.yaml only with the add-on flags)"
    plan "lock $LOCK_FILE; log and evidence in $LOG_ROOT/cloud-install-<utc>/ (0700, files 0600, no secrets)"
    if [[ "$state" == fresh ]]; then
        plan "git clone --no-checkout $REPO_URL $PROJECT_DIR; git checkout --detach $RELEASE"
    else
        plan "keep the checkout at $RELEASE (verified: detached, clean)"
    fi
    plan "verify release tree: migration checksums, image versions, deploy files"
    plan "directories (0700): $STATE_DIR/{postgres/data,ml-quarantine,acme-webroot,edge-tls,cloud-install}, $PROJECT_DIR/{secrets,import}"
    plan "secrets in $PROJECT_DIR/secrets (0600, generated once with openssl rand, never printed): ${SECRETS[*]}"
    plan "$PROJECT_DIR/.env (0600): POSTGRES_DB=$DB_NAME POSTGRES_USER=$DB_OWNER AEGIS_PUBLIC_HOSTNAME=$HOST AEGIS_EDGE_MODE=bootstrap AEGIS_EDGE_HSTS_MAX_AGE=0 AEGIS_ML_WORKER_ENABLED=false AEGIS_LLM_DRAFT_ENABLED=false"
    plan "check: docker compose config -> ports only on edge (80->8080, 443->8443)"
    plan "compose up -d postgres; wait healthy"
    plan "role aegis_app LOGIN (password from secrets/app_db_password via stdin) if missing"
    for entry in "${MIGRATIONS[@]}"; do
        IFS='|' read -r file marker _ <<<"$entry"
        plan "migration $file (applied unless ${marker/v:/registry has }${marker/t:/table exists: }) with ON_ERROR_STOP=1"
    done
    plan "expect schema_migrations = $EXPECTED_REGISTRY; run v14_6b1/v14_6b2 security checks and v14_6b release checks (worker_login=0)"
    plan "compose build --pull api frontend (only when an image is missing); compose up -d --no-build api frontend; wait healthy"
    plan "edge: AEGIS_EDGE_MODE=bootstrap until a certificate exists; compose up -d --no-build edge"
    if (( ISSUE_CERT )); then
        plan "$CERTBOT certonly --webroot -w $(ACME_DIR) -d $HOST --cert-name $CERT_NAME --non-interactive --agree-tos -m <AEGIS_ACME_EMAIL>$( (( ACME_STAGING )) && echo ' --staging') --deploy-hook deploy/cloud/certbot/deploy-hook.sh (only without a valid certificate)"
        plan "then AEGIS_EDGE_MODE=https (HSTS stays 0); recreate edge"
    else
        plan "no certificate request without --issue-certificate (edge stays in bootstrap)"
    fi
    plan "systemd: $SYSTEMD_DIR/$SERVICE_UNIT and $TIMER_UNIT from deploy/cloud/systemd; daemon-reload; enable --now $TIMER_UNIT"
    plan "firewalld ${ZONE:+$(firewall_plan 2>/dev/null)} -> snapshot $FIREWALLD_DIR, remove extra services and ports, add missing, --reload; on any error restore the snapshot and reload"
    if (( HARDEN_SSH )); then
        plan "sshd drop-in $SSHD_DROPIN_DIR/$SSH_DROPIN (keys only), sshd -t, systemctl reload sshd (sessions stay open)"
    else
        plan "sshd unchanged (no --harden-ssh)"
    fi
    plan "verify: health, version, OpenAPI digest, SPA routes, closed API docs, TLS, ports, migrations, timer"
    plan "administrators: created interactively by the operator afterwards (see README_DEPLOY_CLOUD_DEMO.md)"
    if (( ENABLE_LLM )); then dry_run_llm; fi
    if (( ENABLE_WORKER )); then dry_run_worker; fi
    if (( ENABLE_TRAINING )); then dry_run_training; fi
    say "DRY-RUN: plan complete (nothing was changed)"
}

dry_run_worker() {
    say "  --- add-on --enable-worker (only on a finished installation; the plan above is then converge-only)"
    plan "verify the stack before any change (drift stops the run); compose files: compose.yaml compose.backend.yaml compose.worker.yaml compose.cloud.yaml compose.cloud-worker.yaml (always behind compose.cloud.yaml: no published api port, Secure cookies)"
    plan "AEGIS_ACTIVATE_STACK=cloud scripts/v14_6b_worker_activate.sh --prepare: secrets/worker_db_password and secrets/ml_split_key generated here (0400, uid 10001, never printed), split key ID into .env, isolation checks, trial run, no-egress probe"
    plan "... --enable: backup (deploy/cloud/backup.sh), role aegis_worker LOGIN (SCRAM verifier through a pipe), AEGIS_ML_WORKER_ENABLED=true, api recreated with the cloud files"
    plan "... --enable --start-worker: aegis-ml-worker on aegis-internal only, 1 CPU, 512 MiB, quarantine read-only; it exits with code 3 when the internet is reachable"
    plan "verify: worker healthy, internal network only, no egress, api flag and role aegis_worker LOGIN, split key ID, no split key in the api, then record worker=enabled"
}

dry_run_training() {
    say "  --- add-on --enable-training (needs the worker; experimental, synthetic data only)"
    plan "AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true in .env; SELECT aegis_set_external_training(true, <note>) as the database owner (migration 0017); api and ml-worker recreated"
    plan "NOT done here: the experimental_ml grant of one account (docs/experimental_training/DESIGN.md) and the dataset/mapping workflow"
    plan "from the first training run on, the v14_6b security checks of a re-run are skipped (they assert ml_training_run = 0)"
    plan "training_started is recorded before the flag changes; if the run stops halfway, --enable-training again resumes (the training flag and the health of aegis-ml-worker are not required before the resume; everything else must still verify)"
}

dry_run_llm() {
    say "  --- add-on --enable-llm (only on a finished installation; the plan above is then converge-only)"
    plan "AEGIS_OLLAMA_IMAGE=${OLLAMA_IMAGE:-<unset>} must be pinned by digest and already loaded (docker image inspect; no pull)"
    plan "weights $(ollama_dir) (loaded offline per docs/llm_draft/RUNBOOK_LINUX.md) must hold the manifest of $OLLAMA_MODEL"
    plan "verify the stack before any change (drift stops the run); write AEGIS_OLLAMA_IMAGE to .env (0600); record llm_image in the install state"
    plan "compose files: compose.yaml compose.backend.yaml compose.cloud.yaml compose.cloud-llm.yaml (check: ollama only on aegis-internal, no ports, weights read-only)"
    plan "compose up -d --no-build ollama (6 CPUs, 12 GiB, OLLAMA_KEEP_ALIVE=24h); wait healthy; the API must list $OLLAMA_MODEL at http://ollama:11434"
    plan "compose up -d --no-build --force-recreate --no-deps api (the API container is recreated with AEGIS_LLM_EXPLAIN_ENABLED=true, AEGIS_LLM_EXPLAIN_FINANCIAL_ENABLED=true and AEGIS_LLM_TIMEOUT_SECONDS=300; draft stays off)"
    plan "warm-up: one tiny generation through the API container (loads the model; can take a minute or more on CPU)"
    plan "verify: ollama healthy, internal network only, no egress, API version and OpenAPI digest unchanged, explanation route mounted, then record llm=enabled"
    plan "a failure after the API was recreated puts the API back without the LLM overlay; running --enable-llm again then resumes (a stopped aegis-ollama of the same recorded image is allowed, everything else must still verify)"
}

# ------------------------------------------------------------------------------ install steps
# Owners: root for the database admin secret, the API user (uid 10001 in the image) for what the
# API reads. Test mode (unprivileged CI) maps both to AEGIS_TEST_OWNER.
OWNER_ROOT="0:0"
OWNER_API="10001:10001"
if [[ "$TEST_MODE" == 1 && -n "${AEGIS_TEST_OWNER:-}" ]]; then
    [[ "$AEGIS_TEST_OWNER" =~ ^[0-9]+:[0-9]+$ ]] || fail "AEGIS_TEST_OWNER must be uid:gid"
    OWNER_ROOT="$AEGIS_TEST_OWNER"
    OWNER_API="$AEGIS_TEST_OWNER"
fi

start_logging() {
    local stamp; stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    install -d -m 0700 "$LOG_ROOT"
    LOG_DIR="$LOG_ROOT/cloud-install-$stamp"
    install -d -m 0700 "$LOG_DIR"
    LOG_FILE="$LOG_DIR/install.log"
    : > "$LOG_FILE"; chmod 0600 "$LOG_FILE"
    exec > >(tee -a "$LOG_FILE") 2>&1
    TEE_PID=$!
    say "log: $LOG_FILE"
}

# Close our side of the pipe and wait for tee, so the last lines reach the console and the log.
finish_logging() {
    [[ -n "${TEE_PID:-}" ]] || return 0
    exec >&- 2>&-
    wait "$TEE_PID" 2>/dev/null || true
}

take_lock() {
    install -d -m 0755 "$(dirname "$LOCK_FILE")"
    exec 8>"$LOCK_FILE"
    flock -n 8 || fail "another install_cloud_demo.sh run holds $LOCK_FILE"
}

# Containers that this run started (and that were not running before) are the only ones a
# failed run stops. Data, secrets, images and applied migrations are never removed.
up_tracked() {
    local service before=() name
    for name in "${ACTIVE_CONTAINERS[@]}"; do container_running "$name" && before+=("$name"); done
    compose up -d --no-build "$@"
    for name in "${ACTIVE_CONTAINERS[@]}"; do
        if container_running "$name" && [[ " ${before[*]} " != *" $name "* ]]; then STARTED_BY_RUN+=("$name"); fi
    done
}

API_LLM_RECREATED=0
# The API was recreated with the LLM flags and the add-on did not finish: the flags would point at an
# ollama that is stopped, so the API goes back to the stack without compose.cloud-llm.yaml (best effort).
rollback_api_llm() {
    echo "rolling the API back to the stack without the LLM overlay (the AI explanation stays off until --enable-llm has finished)" >&2
    API_LLM_RECREATED=0
    LLM_ON=0
    if ! compose up -d --no-build --force-recreate --no-deps api >/dev/null 2>&1; then
        echo "WARNING: the API could not be recreated without the LLM overlay; do it by hand (README_DEPLOY_CLOUD_DEMO.md section 11)" >&2
        return 0
    fi
    local waited=0
    while (( waited < 120 )) && [[ "$(container_health aegis-api)" != healthy ]]; do sleep 2; waited=$((waited + 2)); done
    [[ "$(container_health aegis-api)" == healthy ]] || echo "WARNING: aegis-api is not healthy after the rollback (docker logs aegis-api)" >&2
    return 0
}

on_failure() {
    local code=$?
    trap - ERR EXIT
    (( code == 0 )) && return 0
    echo "INSTALL FAILED at step [$STEP] (exit $code)" >&2
    if (( ${#STARTED_BY_RUN[@]} )); then
        echo "stopping containers started by this run: ${STARTED_BY_RUN[*]} (data, secrets and images are kept)" >&2
        docker stop "${STARTED_BY_RUN[@]}" >/dev/null 2>&1 || true
    fi
    if (( API_LLM_RECREATED )); then rollback_api_llm; fi
    if (( UPGRADE_ACTIVE )); then
        if upgrade_rollback "step [$STEP] failed (exit $code)"; then
            echo "the previous release is running again and verifies; the upgrade can be started again with the same command (README_DEPLOY_CLOUD_DEMO.md section 13)" >&2
        else
            echo "CRITICAL: the previous release could not be put back and verified automatically; the upgrade state is kept: run the same command again to continue, or --upgrade --rollback-upgrade to retry the rollback (README_DEPLOY_CLOUD_DEMO.md section 13)" >&2
        fi
    fi
    if [[ "$MODE" == addon ]]; then
        echo "an add-on run that stopped halfway is continued by running the same --enable-* flag again; a plain re-run stops until then (README_DEPLOY_CLOUD_DEMO.md sections 11 and 12)" >&2
    fi
    [[ -n "$LOG_FILE" ]] && echo "diagnostic log: $LOG_FILE (no secrets). Fix the cause and run the installer again." >&2
    finish_logging
    exit "$code"
}

# A tree created by an earlier run under umask 077 has files 0600 / directories 0700: the nginx template and
# other COPY sources would be unreadable for the non-root container users. Only Git-tracked regular files
# get group/other read and their directories (and the project directory) group/other read+search. Untracked
# paths (.env, secrets/, import/), symlinks and .git are never touched. Idempotent.
normalize_tree_permissions() {
    git -C "$PROJECT_DIR" ls-files -z | python3 -c '
import os, stat, sys
root = sys.argv[1]
dirs = {root}
for rel in sys.stdin.buffer.read().split(b"\0"):
    if not rel:
        continue
    path = os.path.join(root.encode(), rel)
    st = os.lstat(path)
    if stat.S_ISREG(st.st_mode):
        os.chmod(path, stat.S_IMODE(st.st_mode) | 0o044)
    parent = os.path.dirname(rel)
    while parent:
        dirs.add(os.path.join(root.encode(), parent))
        parent = os.path.dirname(parent)
for d in dirs:
    st = os.lstat(d)
    if stat.S_ISDIR(st.st_mode):
        os.chmod(d, stat.S_IMODE(st.st_mode) | 0o055)
' "$PROJECT_DIR" || fail "could not normalise permissions of the release tree"
}

step_checkout() {
    section "CHECKOUT"
    if [[ "$INSTALL_KIND" == fresh ]]; then
        install -d -m 0755 "$(dirname "$PROJECT_DIR")"
        # The release tree is public source that the non-root container users (nginx uid 101, API uid 10001) must be able
        # to read after COPY: it is created under umask 022 (files 0644, directories 0755). Everything
        # else (secrets, .env, state, logs) keeps the global umask 077 and explicit modes.
        ( umask 022; git clone --quiet --no-checkout "$REPO_URL" "$PROJECT_DIR" ) || fail "git clone failed"
    fi
    git -C "$PROJECT_DIR" cat-file -e "$RELEASE^{commit}" 2>/dev/null || fail "commit $RELEASE is not in $REPO_URL"
    git -C "$PROJECT_DIR" merge-base --is-ancestor "$RELEASE" refs/remotes/origin/main \
        || fail "commit $RELEASE is not in origin/main"
    if [[ "$INSTALL_KIND" == fresh ]]; then
        ( umask 022; git -C "$PROJECT_DIR" -c advice.detachedHead=false checkout --quiet --detach "$RELEASE" ) || fail "git checkout failed"
    fi
    normalize_tree_permissions
    [[ "$(git -C "$PROJECT_DIR" rev-parse HEAD)" == "$RELEASE" ]] || fail "HEAD is not $RELEASE"
    installer_matches_release || fail "this installer ($SELF, sha256 $(sha256sum "$SELF" | cut -d' ' -f1)) differs from install_cloud_demo.sh in $RELEASE"
    local unexpected; unexpected="$(checkout_unexpected)"
    [[ -z "$unexpected" ]] || fail "$PROJECT_DIR has unexpected content: $unexpected"
    record_state commit "$RELEASE"
    ok "checkout $RELEASE (detached, in origin/main)"
    verify_release_tree
}

write_secret() {
    local name="$1" owner="$2" mode="$3" file="$PROJECT_DIR/secrets/$1" tmp
    if [[ -e "$file" || -L "$file" ]]; then
        [[ -f "$file" && ! -L "$file" && -s "$file" ]] || fail "secrets/$name is not a non-empty regular file"
        grep -qxE '[0-9a-f]{64}' "$file" || fail "secrets/$name has an unexpected format (kept unchanged)"
        [[ "$(stat -c '%u:%g %a' "$file")" == "$owner $mode" ]] || fail "secrets/$name has owner/mode $(stat -c '%u:%g %a' "$file"), expected $owner $mode (kept unchanged)"
        ok "secrets/$name exists (kept)"
        return
    fi
    dir_empty "$STATE_DIR/postgres/data" \
        || fail "secrets/$name is missing but the database already exists; restore the file instead of generating a new one"
    tmp="$(mktemp "$PROJECT_DIR/secrets/.new.XXXXXX")"
    openssl rand -hex 32 > "$tmp"
    chown "$owner" "$tmp"; chmod "$mode" "$tmp"
    mv -f "$tmp" "$file"
    ok "secrets/$name generated (owner $owner, mode $mode; value not shown)"
}

step_files() {
    section "DIRECTORIES, SECRETS, .env"
    install -d -m 0755 "$STATE_DIR"
    install -d -m 0700 "$STATE_DIR/postgres" "$STATE_DIR/postgres/data" "$STATE_DIR/cloud-install"
    install -d -m 0700 -o "${OWNER_API%%:*}" -g "${OWNER_API##*:}" "$STATE_DIR/ml-quarantine" "$PROJECT_DIR/import"
    install -d -m 0755 "$(ACME_DIR)"
    install -d -m 0700 "$PROJECT_DIR/secrets"
    write_secret postgres_admin_password "$OWNER_ROOT" 600
    write_secret app_db_password "$OWNER_API" 400
    write_secret ml_fingerprint_key "$OWNER_API" 400

    local env="$PROJECT_DIR/.env" key want got
    declare -A expected=(
        [POSTGRES_DB]="$DB_NAME" [POSTGRES_USER]="$DB_OWNER" [AEGIS_PUBLIC_HOSTNAME]="$HOST"
        [AEGIS_EDGE_BIND_IPV4]=0.0.0.0 [AEGIS_ML_WORKER_ENABLED]=false [AEGIS_LLM_DRAFT_ENABLED]=false
        [AEGIS_ML_SPLIT_KEY_ID]=""
    )
    if (( WORKER_ON )); then   # --enable-worker has written the flag and the split key ID (checked below)
        expected[AEGIS_ML_WORKER_ENABLED]=true
        unset 'expected[AEGIS_ML_SPLIT_KEY_ID]'
    fi
    if [[ ! -e "$env" ]]; then
        local tmp; tmp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
        {
            echo "# AEGIS NEXUS cloud demo — written by install_cloud_demo.sh ($SCRIPT_VERSION). Non-secret."
            for key in POSTGRES_DB POSTGRES_USER AEGIS_PUBLIC_HOSTNAME AEGIS_EDGE_BIND_IPV4 AEGIS_ML_WORKER_ENABLED \
                       AEGIS_LLM_DRAFT_ENABLED AEGIS_ML_SPLIT_KEY_ID; do
                echo "$key=${expected[$key]}"
            done
            echo "AEGIS_EDGE_MODE=bootstrap"
            echo "AEGIS_EDGE_HSTS_MAX_AGE=0"
        } > "$tmp"
        chmod 0600 "$tmp"; mv -f "$tmp" "$env"
        ok ".env written (0600)"
    else
        [[ -f "$env" && ! -L "$env" ]] || fail ".env is not a regular file"
        for key in POSTGRES_DB POSTGRES_USER AEGIS_PUBLIC_HOSTNAME AEGIS_EDGE_BIND_IPV4 AEGIS_ML_WORKER_ENABLED                    AEGIS_LLM_DRAFT_ENABLED AEGIS_ML_SPLIT_KEY_ID; do   # fixed order: the flag is reported before the key ID
            [[ -v "expected[$key]" ]] || continue
            got="$(env_value "$key")"; want="${expected[$key]}"
            [[ "$got" == "$want" ]] || fail ".env: $key is '$got', expected '$want' (not changed; fix or remove it deliberately)"
        done
        if (( WORKER_ON )); then
            [[ "$(env_value AEGIS_ML_SPLIT_KEY_ID)" =~ ^[0-9a-f]{64}$ ]] || fail ".env: AEGIS_ML_SPLIT_KEY_ID must be the 64-hex ID of the worker split key"
            [[ "$(env_value AEGIS_ML_SPLIT_KEY_ID)" == "$(state_value worker_split_key_id)" ]] || fail ".env: AEGIS_ML_SPLIT_KEY_ID differs from the recorded one (not changed)"
        fi
        if (( TRAINING_ON )); then
            [[ "$(env_value AEGIS_ML_EXTERNAL_TRAINING_ENABLED)" == true ]] || fail ".env: AEGIS_ML_EXTERNAL_TRAINING_ENABLED must be true (recorded by --enable-training)"
        fi
        [[ "$(env_value AEGIS_EDGE_MODE)" =~ ^(bootstrap|https)$ ]] || fail ".env: AEGIS_EDGE_MODE must be bootstrap or https"
        [[ "$(env_value AEGIS_EDGE_HSTS_MAX_AGE)" =~ ^[0-9]{1,9}$ ]] || fail ".env: AEGIS_EDGE_HSTS_MAX_AGE must be a number"
        [[ "$(stat -c '%a' "$env")" == 600 ]] || fail ".env must have mode 0600"
        ok ".env matches the expected settings (kept)"
    fi
    record_state started "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

step_compose_config() {
    section "COMPOSE CONFIG"
    check_compose_config || fail "compose config: only edge may publish ports; services, images and flags must match"
    ok "only edge publishes ports (80->8080, 443->8443); postgres, api, frontend, edge; worker and LLM off"
}

step_postgres() {
    section "POSTGRESQL"
    up_tracked postgres
    wait_healthy aegis-postgres 180
}

# A login with the password from secrets/app_db_password over TCP (scram), never via argv or the
# Docker environment: the password goes on stdin into a mktemp pgpass file inside the container,
# which is removed right after psql.
app_login_works() {
    local password
    password="$(cat "$PROJECT_DIR/secrets/app_db_password")"
    printf '127.0.0.1:5432:*:aegis_app:%s\n' "$password" | docker exec -i aegis-postgres sh -c '
        umask 077; f="$(mktemp)"; cat > "$f"
        PGPASSFILE="$f" psql -X -q -At -w -h 127.0.0.1 -U aegis_app -d "$POSTGRES_DB" -c "SELECT 1" >/dev/null 2>&1
        rc=$?; rm -f "$f"; exit "$rc"' >/dev/null 2>&1
}

check_app_role() {
    local attributes memberships
    attributes="$(sql_scalar "SELECT concat_ws('|', 'login=' || rolcanlogin, 'superuser=' || rolsuper, 'createdb=' || rolcreatedb, 'createrole=' || rolcreaterole, 'replication=' || rolreplication, 'bypassrls=' || rolbypassrls) FROM pg_roles WHERE rolname = 'aegis_app'")"
    [[ "$attributes" == "login=true|superuser=false|createdb=false|createrole=false|replication=false|bypassrls=false" ]] \
        || fail "aegis_app has unexpected attributes ($attributes); expected LOGIN only (not changed)"
    memberships="$(sql_scalar "SELECT coalesce(string_agg(g.rolname, ',' ORDER BY g.rolname), '') FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member JOIN pg_roles g ON g.oid = m.roleid WHERE r.rolname = 'aegis_app'")"
    [[ -z "$memberships" ]] || fail "aegis_app is a member of: $memberships (unexpected; not changed)"
    app_login_works || fail "aegis_app cannot log in with secrets/app_db_password (password mismatch or no CONNECT); not changed"
    ok "aegis_app: LOGIN, no SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS, no memberships, password verified by a login"
}

step_role() {
    section "ROLE aegis_app"
    local exists
    exists="$(sql_scalar "SELECT count(*) FROM pg_roles WHERE rolname = 'aegis_app'")"
    if [[ "$exists" == 1 ]]; then
        ok "aegis_app exists (never altered by the installer)"
    else
        local password
        password="$(cat "$PROJECT_DIR/secrets/app_db_password")"
        [[ "$password" =~ ^[0-9a-f]{64}$ ]] || fail "secrets/app_db_password has an unexpected format"
        # The password travels on stdin only; psql runs quietly and does not echo statements.
        printf "CREATE ROLE aegis_app LOGIN PASSWORD '%s';\n" "$password" | psql_in >/dev/null
        unset password
        ok "aegis_app created (LOGIN; password from secrets/app_db_password)"
    fi
    check_app_role
}

migration_applied() {
    local marker="$1" registry="$2"
    case "$marker" in
        v:*) [[ ",$registry," == *",${marker#v:},"* ]] ;;
        t:*) [[ "$(sql_scalar "SELECT to_regclass('public.${marker#t:}') IS NOT NULL")" == t ]] ;;
        *) return 1 ;;
    esac
}

step_migrations() {
    section "MIGRATIONS 0001-0018"
    local registry entry file marker version seen_pending=0 applied=0 skipped=0
    registry="$(registry_versions)"
    for version in ${registry//,/ }; do
        [[ ",$EXPECTED_REGISTRY," == *",$version,"* ]] || fail "unknown migration in the registry: $version"
    done
    for entry in "${MIGRATIONS[@]}"; do
        IFS='|' read -r file marker _ <<<"$entry"
        if migration_applied "$marker" "$registry"; then
            (( seen_pending )) && fail "migration $file is applied but an earlier one is not; the database is inconsistent"
            skipped=$((skipped + 1))
            continue
        fi
        seen_pending=1
        say "  applying $file"
        psql_in < "$PROJECT_DIR/migrations/$file" >/dev/null || fail "migration $file failed (ON_ERROR_STOP); later migrations were not run"
        registry="$(registry_versions)"
        migration_applied "$marker" "$registry" || fail "migration $file ran but its marker $marker is missing"
        applied=$((applied + 1))
    done
    registry="$(registry_versions)"
    [[ "$registry" == "$EXPECTED_REGISTRY" ]] || fail "schema_migrations is '$registry', expected '$EXPECTED_REGISTRY'"
    ok "registry: $registry (applied now: $applied, already applied: $skipped)"
    if (( TRAINING_ON )); then
        # The v14_6b checks assert ml_training_run = 0 (the state before issue #93): they cannot hold once training ran.
        warn "experimental training is on: the v14_6b security checks (ml_training_run = 0) are skipped; the registry check above ran"
    elif (( WORKER_ON )); then
        psql_in -v worker_login=1 < "$PROJECT_DIR/scripts/v14_6b1_security_checks.sql" >/dev/null || fail "v14_6b1 security checks failed"
        psql_in -v worker_login=1 -v expect_prep_jobs=-1 < "$PROJECT_DIR/scripts/v14_6b2_security_checks.sql" >/dev/null || fail "v14_6b2 security checks failed"
        psql_in -v worker_login=1 -v expect_prep_jobs=any < "$PROJECT_DIR/scripts/v14_6b_release_checks.sql" >/dev/null || fail "v14_6b release checks failed"
        ok "security checks v14_6b1, v14_6b2 and release checks v14_6b passed (worker LOGIN, any number of prepare jobs)"
    else
        psql_in -v worker_login=0 < "$PROJECT_DIR/scripts/v14_6b1_security_checks.sql" >/dev/null || fail "v14_6b1 security checks failed"
        psql_in -v worker_login=0 -v expect_prep_jobs=0 < "$PROJECT_DIR/scripts/v14_6b2_security_checks.sql" >/dev/null || fail "v14_6b2 security checks failed"
        psql_in -v worker_login=0 -v expect_prep_jobs=0 < "$PROJECT_DIR/scripts/v14_6b_release_checks.sql" >/dev/null || fail "v14_6b release checks failed"
        ok "security checks v14_6b1, v14_6b2 and release checks v14_6b passed (worker NOLOGIN)"
    fi
}

image_id() { docker image inspect -f '{{.Id}}' "$1" 2>/dev/null || true; }
container_image() { docker container inspect -f '{{.Image}}' "$1" 2>/dev/null || true; }

# The API and frontend images are trusted only when this installer built them from the verified
# checkout: their IDs are recorded with the commit. A tag that merely exists proves nothing.
images_match_record() {
    [[ "$(state_value image_commit)" == "$RELEASE" \
       && -n "$(state_value image_api)" && "$(image_id "$API_IMAGE")" == "$(state_value image_api)" \
       && -n "$(state_value image_frontend)" && "$(image_id "$FRONTEND_IMAGE")" == "$(state_value image_frontend)" ]]
}
containers_run_recorded_images() {
    local name want
    for name in aegis-api aegis-frontend; do
        want="$(state_value "image_${name#aegis-}")"
        [[ -n "$want" && "$(container_image "$name")" == "$want" ]] || return 1
    done
}

step_application() {
    section "API AND FRONTEND"
    local name
    if [[ -n "$(state_value image_api)$(state_value image_frontend)$(state_value image_commit)" ]]; then
        images_match_record || fail "image drift: $API_IMAGE / $FRONTEND_IMAGE no longer match the IDs recorded for $RELEASE (nothing rebuilt or retagged)"
        for name in aegis-api aegis-frontend; do
            if container_exists "$name" && [[ "$(container_image "$name")" != "$(state_value "image_${name#aegis-}")" ]]; then
                fail "$name runs an image other than the one recorded for $RELEASE (not recreated)"
            fi
        done
        ok "images verified against the install state (built from $RELEASE; not rebuilt)"
    else
        for name in aegis-api aegis-frontend; do
            container_exists "$name" && fail "$name exists but no build of $RELEASE is recorded; its image provenance is unknown"
        done
        # Always from the verified checkout: whatever the tags held before is replaced.
        compose build --pull api frontend || fail "image build failed"
        record_state image_commit "$RELEASE" image_api "$(image_id "$API_IMAGE")" image_frontend "$(image_id "$FRONTEND_IMAGE")"
        [[ -n "$(state_value image_api)" && -n "$(state_value image_frontend)" ]] || fail "built images have no ID"
        ok "built from $RELEASE: api $(state_value image_api), frontend $(state_value image_frontend) (recorded)"
    fi
    up_tracked api frontend
    wait_healthy aegis-api 180
    wait_healthy aegis-frontend 120
    containers_run_recorded_images || fail "the running API/frontend containers do not use the recorded images"
}

cert_file() { echo "$(TLS_DIR)/current/fullchain.pem"; }
cert_valid_for() { [[ -f "$(cert_file)" ]] && openssl x509 -noout -checkend "$(( $1 * 86400 ))" -in "$(cert_file)" >/dev/null 2>&1; }

step_edge() {
    section "EDGE"
    local mode want
    mode="$(env_value AEGIS_EDGE_MODE)"
    if [[ -f "$(cert_file)" ]]; then want=https; else want=bootstrap; fi
    [[ "$mode" == https && "$want" == bootstrap ]] && fail ".env says AEGIS_EDGE_MODE=https but there is no certificate in $(TLS_DIR)/current"
    if [[ "$mode" != "$want" ]]; then
        set_env_value AEGIS_EDGE_MODE "$want"
        up_tracked --force-recreate edge
        ok "edge switched to $want"
    else
        up_tracked edge
    fi
    wait_healthy aegis-edge 60
    ok "edge mode: $want (HSTS max-age $(env_value AEGIS_EDGE_HSTS_MAX_AGE))"
}

cert_is_staging() { [[ -f "$1" ]] && openssl x509 -noout -issuer -in "$1" 2>/dev/null | grep -q 'STAGING'; }

step_certificate() {
    section "CERTIFICATE"
    local replace_staging=0
    if (( ISSUE_CERT && ! ACME_STAGING )) && cert_is_staging "$(cert_file)"; then
        replace_staging=1
        say "  the active certificate comes from the Let's Encrypt STAGING service: requesting a production one"
    elif cert_valid_for "$CERT_MIN_DAYS"; then
        ok "the active certificate is valid for more than $CERT_MIN_DAYS days (not requested again)"
        return
    fi
    local live="$LETSENCRYPT_DIR/live/$CERT_NAME"
    if (( ! replace_staging )) && [[ -f "$live/fullchain.pem" ]] && ! cert_is_staging "$live/fullchain.pem" \
       && openssl x509 -noout -checkend "$(( CERT_MIN_DAYS * 86400 ))" -in "$live/fullchain.pem" >/dev/null 2>&1; then
        say "  certbot already holds a valid certificate; installing it with the deploy hook"
        RENEWED_LINEAGE="$live" AEGIS_EDGE_TLS_DIR="$(TLS_DIR)" "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh" \
            || fail "deploy hook failed; the previous pair (if any) stays active"
    elif (( ISSUE_CERT )); then
        local args=(certonly --webroot -w "$(ACME_DIR)" -d "$HOST" --cert-name "$CERT_NAME" --non-interactive
                    --agree-tos -m "$ACME_EMAIL" --deploy-hook "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh")
        (( ACME_STAGING )) && args+=(--staging)
        (( replace_staging )) && args+=(--force-renewal)
        say "  requesting a certificate for $HOST$( (( ACME_STAGING )) && echo ' (Let'"'"'s Encrypt STAGING)')"
        AEGIS_EDGE_TLS_DIR="$(TLS_DIR)" "$CERTBOT" "${args[@]}" || fail "certbot failed; the edge stays in bootstrap mode"
    else
        AWAITING_CERTIFICATE=1
        say "  no certificate yet: run the installer again with --issue-certificate (AEGIS_ACME_EMAIL) once DNS and ports are verified"
        return
    fi
    [[ -f "$(cert_file)" ]] || fail "no certificate in $(TLS_DIR)/current after certbot"
    # certbot exits 0 even when its deploy hook fails (it only warns), so check the active pair itself.
    local recovery="see the 'deploy-hook:' lines above (certbot also logs to /var/log/letsencrypt/letsencrypt.log); the previous pair stays active; fix the cause and run the installer with --issue-certificate again (README_DEPLOY_CLOUD_DEMO.md, errors section)"
    if [[ -f "$live/fullchain.pem" ]] && ! cmp -s "$live/fullchain.pem" "$(cert_file)"; then
        fail "the deploy hook did not install the certificate that certbot holds in $live: the active pair in $(TLS_DIR)/current differs from it; $recovery"
    fi
    if (( ! ACME_STAGING )) && cert_is_staging "$(cert_file)"; then
        fail "a production certificate was requested but the active pair in $(TLS_DIR)/current is still a Let's Encrypt STAGING one; $recovery"
    fi
    ok "certificate installed: $(openssl x509 -noout -subject -enddate -in "$(cert_file)" | tr '\n' ' ')"
    step_edge
}

install_unit() {
    local name="$1" src="$PROJECT_DIR/deploy/cloud/systemd/$1" dest="$SYSTEMD_DIR/$1"
    if [[ -e "$dest" ]]; then
        cmp -s "$src" "$dest" || fail "$dest differs from the release unit (not overwritten)"
        return 1
    fi
    install -m 0644 "$src" "$dest"
    return 0
}

step_systemd() {
    section "CERTBOT RENEWAL TIMER"
    local changed=0
    install -d -m 0755 "$SYSTEMD_DIR"
    install_unit "$SERVICE_UNIT" && changed=1
    install_unit "$TIMER_UNIT" && changed=1
    if (( changed )); then systemctl daemon-reload || fail "systemctl daemon-reload failed"; fi
    if [[ "$(systemctl is-enabled "$TIMER_UNIT" 2>/dev/null || true)" != enabled \
          || "$(systemctl is-active "$TIMER_UNIT" 2>/dev/null || true)" != active ]]; then
        systemctl enable --now "$TIMER_UNIT" || fail "systemctl enable --now $TIMER_UNIT failed"
    fi
    ok "$TIMER_UNIT enabled and active (units $( (( changed )) && echo installed || echo unchanged))"
}

FW_SNAPSHOT=""

firewall_snapshot() {
    FW_SNAPSHOT="$STATE_DIR/cloud-install/firewalld-before-$(date -u +%Y%m%dT%H%M%SZ)"
    install -d -m 0700 "$FW_SNAPSHOT"
    cp -a "$FIREWALLD_DIR/." "$FW_SNAPSHOT/"
}

# Back to the snapshot byte for byte: files created since are removed one by one (each path is
# inside FIREWALLD_DIR), the snapshot is copied back, then firewalld reloads it.
firewall_rollback() {
    local reason="$1" path rel restored=1
    echo "  firewall: $reason; restoring the snapshot $FW_SNAPSHOT" >&2
    while IFS= read -r -d '' path; do
        rel="${path#"$FIREWALLD_DIR"/}"
        [[ -e "$FW_SNAPSHOT/$rel" ]] || rm -f -- "$path"
    done < <(find "$FIREWALLD_DIR" -type f -print0)
    cp -a "$FW_SNAPSHOT/." "$FIREWALLD_DIR/" || restored=0
    diff -r "$FW_SNAPSHOT" "$FIREWALLD_DIR" >/dev/null 2>&1 || restored=0
    if (( restored )) && firewall-cmd --reload >/dev/null 2>&1; then
        fail "$reason; the previous firewall configuration was restored and reloaded"
    fi
    echo "CRITICAL: the firewall configuration could not be restored automatically." >&2
    echo "CRITICAL: restore it by hand: cp -a $FW_SNAPSHOT/. $FIREWALLD_DIR/ && firewall-cmd --reload" >&2
    fail "$reason; FIREWALL RESTORE FAILED (see CRITICAL above)"
}

step_firewall() {
    section "FIREWALL"
    ZONE="$(external_zone)" || fail "cannot resolve the firewalld zone of the IPv4 default-route interface (none, several, or runtime != permanent)"
    ipv6_absent || fail "IPv6 is configured (global address or default route); IPv6 is not supported by this installer yet"
    local problems; problems="$(zone_problems)"
    [[ -z "$problems" ]] || fail "zone $ZONE is not safe to manage: $problems (not changed)"
    local services ports service port extra=() missing=() ops=()
    services=" $(zone_services) "
    ports="$(fw --list-ports | xargs)"
    for service in $services; do [[ " ssh http https " == *" $service "* ]] || extra+=("$service"); done
    for service in ssh http https; do [[ "$services" == *" $service "* ]] || missing+=("$service"); done
    if (( ${#extra[@]} + ${#missing[@]} )) || [[ -n "$ports" ]]; then
        [[ "$INSTALL_KIND" != installed ]] \
            || fail "firewall drift in zone $ZONE (extra: ${extra[*]:-none}; missing: ${missing[*]:-none}; ports: ${ports:-none}); not changed"
        for service in "${missing[@]}"; do ops+=("--add-service=$service"); done
        for service in "${extra[@]}"; do ops+=("--remove-service=$service"); done
        for port in $ports; do ops+=("--remove-port=$port"); done
        firewall_snapshot
        local op
        for op in "${ops[@]}"; do
            fw "$op" >/dev/null 2>&1 || firewall_rollback "firewall-cmd $op failed"
        done
        firewall-cmd --reload >/dev/null 2>&1 || firewall_rollback "firewall-cmd --reload failed"
        ok "zone $ZONE: ${ops[*]} (snapshot $FW_SNAPSHOT)"
    else
        ok "zone $ZONE: services ssh http https, no ports (unchanged)"
    fi
    if ! runtime_firewall_ok; then
        # The new permanent configuration must not stay when the live firewall does not match it.
        [[ -n "$FW_SNAPSHOT" ]] && firewall_rollback "the runtime firewall of zone $ZONE does not match after the reload"
        fail "the runtime firewall of zone $ZONE does not match the permanent configuration (nothing was changed)"
    fi
}

runtime_firewall_ok() {
    [[ "$(firewall-cmd --zone="$ZONE" --list-services | tr ' ' '\n' | sed '/^$/d' | sort | xargs)" == "http https ssh" \
       && -z "$(firewall-cmd --zone="$ZONE" --list-ports | xargs)" ]]
}

sshd_effective_ok() {
    local effective
    effective="$(sshd -T 2>/dev/null)" || return 1
    grep -qx 'passwordauthentication no' <<<"$effective" \
        && grep -qx 'kbdinteractiveauthentication no' <<<"$effective" \
        && grep -qxE 'permitrootlogin (prohibit-password|without-password)' <<<"$effective"
}

# Puts the previous state back (the saved file, or no file), checks it with sshd -t and reloads it.
# Called from `cmd || ssh_rollback ...`, where set -e is off: every step is checked explicitly.
ssh_rollback() {
    local reason="$1" dest="$2" backup="$3" mode="$4" tmp="" restored=1
    if [[ -n "$backup" ]]; then
        if tmp="$(mktemp "$SSHD_DROPIN_DIR/.restore.XXXXXX")" \
           && cp -p -- "$backup" "$tmp" && chmod "$mode" -- "$tmp" && mv -f -- "$tmp" "$dest" \
           && cmp -s -- "$backup" "$dest" && [[ "$(stat -c '%a' "$dest")" == "$mode" ]]; then
            tmp=""
        else
            restored=0
        fi
        if [[ -n "$tmp" && -e "$tmp" ]]; then rm -f -- "$tmp" || true; fi
    else
        if ! rm -f -- "$dest" || [[ -e "$dest" || -L "$dest" ]]; then restored=0; fi
    fi
    if (( ! restored )); then
        echo "CRITICAL: the previous sshd drop-in could not be put back ($dest)$( [[ -n "$backup" ]] && echo "; the previous file is kept in $backup" ); do not close this session" >&2
        fail "$reason; SSHD RESTORE FAILED (see CRITICAL above)"
    fi
    if sshd -t >/dev/null 2>&1 && systemctl reload sshd >/dev/null 2>&1; then
        if [[ -n "$backup" ]]; then rm -f -- "$backup" || echo "  WARNING: could not remove the copy $backup" >&2; fi
        fail "$reason; the previous sshd configuration was restored and reloaded"
    fi
    echo "CRITICAL: the previous sshd configuration was put back but sshd -t or the reload failed; do not close this session${backup:+ (copy of the previous file: $backup)}" >&2
    fail "$reason; SSHD RESTORE NOT CONFIRMED (see CRITICAL above)"
}

step_ssh() {
    section "SSH HARDENING"
    local user home keys dest="$SSHD_DROPIN_DIR/$SSH_DROPIN" src="$PROJECT_DIR/deploy/cloud/ssh/$SSH_DROPIN"
    user="${SUDO_USER:-root}"
    home="$(getent passwd "$user" | cut -d: -f6)"
    keys="$home/.ssh/authorized_keys"
    [[ -n "$home" && -s "$keys" ]] || fail "$user has no ~/.ssh/authorized_keys; key login must work before passwords are disabled"
    if [[ -e "$dest" ]] && cmp -s "$src" "$dest"; then
        sshd_effective_ok || fail "$dest is installed but sshd -T does not show keys-only settings (another drop-in wins?); not changed"
        ok "$dest already installed; effective sshd configuration verified (sshd -T)"
        return
    fi
    [[ -e "$dest" && "$INSTALL_KIND" == installed ]] && fail "$dest differs from the release drop-in (drift; not changed)"
    install -d -m 0755 "$SSHD_DROPIN_DIR"
    local backup="" mode="" tmp
    if [[ -e "$dest" ]]; then
        mode="$(stat -c '%a' "$dest")"   # restored exactly; the copy itself is kept 0600
        backup="$STATE_DIR/cloud-install/sshd-$SSH_DROPIN.before-$(date -u +%Y%m%dT%H%M%SZ)"
        cp -p "$dest" "$backup"
        chmod 0600 "$backup"
    fi
    # The temporary name has no .conf suffix, so sshd never includes a half-written file.
    tmp="$(mktemp "$SSHD_DROPIN_DIR/.$SSH_DROPIN.XXXXXX")"
    cp "$src" "$tmp"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$dest"
    sshd -t >/dev/null 2>&1 || ssh_rollback "sshd -t rejected the drop-in" "$dest" "$backup" "$mode"
    systemctl reload sshd >/dev/null 2>&1 || ssh_rollback "systemctl reload sshd failed" "$dest" "$backup" "$mode"
    sshd_effective_ok || ssh_rollback "sshd -T does not show keys-only settings after the reload (another drop-in wins?)" "$dest" "$backup" "$mode"
    ok "sshd: keys only (drop-in $dest${backup:+, previous file kept in $backup}); sessions stay open (reload, not restart)"
}

# ------------------------------------------------------------------------------ add-on: local LLM
# Reads what the running API sees, never what the model answers to users.
ollama_lists_model() {
    api_inside 'import json, sys, urllib.request as u
names = [m["name"] for m in json.load(u.urlopen("http://ollama:11434/api/tags", timeout=10))["models"]]
sys.exit(0 if sys.argv[1] in names else 1)' "$OLLAMA_MODEL" >/dev/null 2>&1
}

# One tiny generation: loads the 7B model into memory, so the first user request is not the slow one.
ollama_warm_up() {
    [[ "$(api_inside 'import json, sys, urllib.request as u
body = json.dumps({"model": sys.argv[1], "prompt": "Reply with OK.", "stream": False, "options": {"num_predict": 4}}).encode()
request = u.Request("http://ollama:11434/api/generate", data=body, headers={"Content-Type": "application/json"})
print(u.urlopen(request, timeout=280).status)' "$OLLAMA_MODEL" 2>/dev/null)" == 200 ]]
}

step_llm() {
    section "LOCAL LLM (explanation of simulation results)"
    valid_ollama_image "$OLLAMA_IMAGE" || fail "AEGIS_OLLAMA_IMAGE must be pinned by digest (repository@sha256:<64 hex>)"
    local recorded; recorded="$(state_value llm_image)"
    if [[ -n "$recorded" && "$recorded" != "$OLLAMA_IMAGE" ]]; then
        # llm_image is written before the container is created: a resumed run that never got a container
        # may name another image; a container (or a finished LLM) of the recorded image may not be swapped.
        if (( LLM_RESUME )) && ! container_exists "$OLLAMA_CONTAINER"; then
            say "  the earlier --enable-llm recorded $recorded but created no $OLLAMA_CONTAINER: continuing with $OLLAMA_IMAGE"
        else
            fail "the LLM was already started with $recorded; this run names $OLLAMA_IMAGE (an image change is not done by this installer)"
        fi
    fi
    ollama_image_present || fail "image $OLLAMA_IMAGE is not loaded on this host (load it offline; this installer never pulls it)"
    ollama_weights_ok || fail "weights missing in $(ollama_dir): load them offline (docs/llm_draft/RUNBOOK_LINUX.md) so that $OLLAMA_MODEL_MANIFEST exists"
    ensure_env_value AEGIS_OLLAMA_IMAGE "$OLLAMA_IMAGE"
    export AEGIS_OLLAMA_IMAGE="$OLLAMA_IMAGE"
    LLM_ON=1
    LLM_RESUME=0
    refresh_containers
    check_compose_config || fail "compose config with compose.cloud-llm.yaml: ollama must sit only on aegis-internal without ports, weights read-only, api cookies Secure"
    record_state llm_image "$OLLAMA_IMAGE"
    up_tracked ollama
    wait_healthy "$OLLAMA_CONTAINER" 300
    ollama_lists_model || fail "$OLLAMA_CONTAINER does not list $OLLAMA_MODEL for the API (weights incomplete or owner is not 10001:10001?)"
    # Only a run that turns the LLM on rolls the API back; on a finished LLM a failure keeps the overlay.
    if [[ "$(state_value llm)" != enabled ]]; then API_LLM_RECREATED=1; fi
    up_tracked --force-recreate --no-deps api
    wait_healthy aegis-api 180
    containers_run_recorded_images || fail "the recreated API container does not use the recorded image"
    say "  warm-up: loading $OLLAMA_MODEL (CPU only; the first load takes about a minute)"
    ollama_warm_up || fail "the model did not answer within 280 s (memory? see: docker logs $OLLAMA_CONTAINER)"
    API_LLM_RECREATED=0
    ok "LLM enabled: $OLLAMA_CONTAINER healthy, $OLLAMA_MODEL answers, AI explanation switched on in the API"
}

# ------------------------------------------------------------------------------ add-on: ML worker
ACTIVATE_OVERRIDE="${AEGIS_TEST_ACTIVATE_SCRIPT:-}"   # a test double of the activation script; honoured in test mode only

# The activation script does the database and secret steps (role LOGIN, split key, flag); it is told to
# use the cloud compose files, so the LAN port binding and the non-Secure cookie can never appear here.
worker_activate() {
    local script="$PROJECT_DIR/scripts/v14_6b_worker_activate.sh"
    if [[ "$TEST_MODE" == 1 && -n "$ACTIVATE_OVERRIDE" ]]; then script="$ACTIVATE_OVERRIDE"; fi
    AEGIS_PROJECT_DIR="$PROJECT_DIR" AEGIS_ACTIVATE_STACK=cloud AEGIS_ACTIVATE_CLOUD_LLM="$LLM_ON" \
        AEGIS_ACTIVATE_ALLOW_TRAINING_RUNS="$TRAINING_ON" bash "$script" "$@"
}

step_worker() {
    section "ML PREPARE WORKER (experimental; dataset preparation)"
    worker_files_present || fail "release files of the worker are missing in $PROJECT_DIR"
    local flag; flag="$(env_value AEGIS_ML_WORKER_ENABLED)"
    case "$flag" in
        false)
            worker_activate --prepare || fail "worker activation (--prepare) failed; nothing is enabled (see the output above)"
            worker_activate --enable || fail "worker activation (--enable) failed; the script restored the disabled state (see the output above)"
            ;;
        true) say "  .env: the API is already enabled for the worker (an earlier run stopped before the worker started)" ;;
        *) fail ".env: AEGIS_ML_WORKER_ENABLED must be true or false (found '$flag')" ;;
    esac
    WORKER_ON=1
    refresh_containers
    containers_run_recorded_images || fail "the recreated API container does not use the recorded image"
    if ! container_running "$WORKER_CONTAINER"; then
        worker_activate --enable --start-worker || fail "starting $WORKER_CONTAINER failed (see the output above); fix it and run --enable-worker again, or run v14_6b_worker_activate.sh --disable"
    fi
    wait_healthy "$WORKER_CONTAINER" 120
    record_state worker enabled worker_split_key_id "$(env_value AEGIS_ML_SPLIT_KEY_ID)"
    ok "worker enabled: $WORKER_CONTAINER healthy, API flag on, split key ID $(env_value AEGIS_ML_SPLIT_KEY_ID)"
}

# The server flag and the database switch of experimental training (issue #93, migration 0017). The
# experimental_ml grant of one account is a separate, deliberate decision and is NOT done here.
step_training() {
    section "EXPERIMENTAL TRAINING SWITCH"
    (( WORKER_ON )) || fail "--enable-training needs the worker (--enable-worker)"
    # Recorded before anything changes: a run that stops halfway (flag in .env, database switch, recreated
    # containers) is then resumed by --enable-training and refused, with a message, by a plain re-run.
    record_state training_started "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ensure_env_value AEGIS_ML_EXTERNAL_TRAINING_ENABLED true
    if [[ "$(sql_scalar "SELECT ml_external_training_enabled()")" == t ]]; then
        say "  the database switch of experimental training is already on (an earlier run); not set again"
    else
        [[ "$(sql_scalar "SELECT aegis_set_external_training(true, 'Enabled by install_cloud_demo.sh --enable-training on $(date -u +%Y-%m-%d); experimental, synthetic data')")" == t ]] \
            || fail "aegis_set_external_training(true, ...) did not enable the database switch"
    fi
    [[ "$(sql_scalar "SELECT ml_external_training_enabled()")" == t ]] || fail "the database switch of experimental training is not on"
    TRAINING_ON=1
    TRAINING_RESUME=0
    check_compose_config || fail "compose config with the training flag: api and ml-worker must carry the same flag, nothing may publish a port"
    up_tracked --force-recreate --no-deps api ml-worker
    wait_healthy aegis-api 180
    wait_healthy "$WORKER_CONTAINER" 120
    containers_run_recorded_images || fail "the recreated API container does not use the recorded image"
    record_state training enabled
    ok "experimental training switched on (flag in .env, database switch); the experimental_ml grant is still to be given by the operator"
}

# ------------------------------------------------------------------------------ upgrade (--upgrade)
# A finished installation moves to a newer commit of the same history. The installer that runs is the one
# of the TARGET commit (compared byte for byte after the fetch): its constants describe the target tree, so
# the stack is verified BEFORE the change with VERIFY_PHASE=previous (the checks that name the new release
# only are relaxed), and after it with the full set. Kept: database, .env, secrets, certificate, firewall,
# timer, the recorded add-ons. Changed: the checkout, the API/frontend images (the worker runs the API image),
# the migrations of the target (forward only), the containers that depend on them.
UPGRADE_BACKUP_SHOWN=""
UPGRADE_BACKUP_PATH=""
BACKUP_OVERRIDE="${AEGIS_TEST_BACKUP_SCRIPT:-}"   # a test double of deploy/cloud/backup.sh; honoured in test mode only

# Where the target is fetched from: AEGIS_REPO_URL as the install does (GIT_ASKPASS or a credential helper of
# this environment supply the credentials; the URL itself never holds any); without it the origin of the checkout.
upgrade_fetch_url() {
    local origin
    if [[ -n "${AEGIS_REPO_URL:-}" ]]; then echo "$REPO_URL"; return 0; fi
    origin="$(git -C "$PROJECT_DIR" config --get remote.origin.url 2>/dev/null || true)"
    if valid_repo_url "$origin"; then echo "$origin"; else echo "$REPO_URL"; fi
}
upgrade_repo_reachable() {
    GIT_TERMINAL_PROMPT=0 git ls-remote --exit-code "$(upgrade_fetch_url)" refs/heads/main >/dev/null 2>&1
}

# Why RELEASE is no target for OLD_RELEASE; empty when it is one. With strict=1 (after the fetch) it must
# also be in origin/main, as the install requires of its commit.
upgrade_target_problem() {
    local strict="${1:-0}"
    if [[ "$RELEASE" == "$OLD_RELEASE" ]]; then
        echo "$RELEASE is the release that is installed already (nothing to upgrade)"; return 0
    fi
    git -C "$PROJECT_DIR" cat-file -e "$RELEASE^{commit}" 2>/dev/null \
        || { echo "commit $RELEASE is not in the checkout (not in main of the repository?)"; return 0; }
    if ! git -C "$PROJECT_DIR" merge-base --is-ancestor "$OLD_RELEASE" "$RELEASE" 2>/dev/null; then
        if git -C "$PROJECT_DIR" merge-base --is-ancestor "$RELEASE" "$OLD_RELEASE" 2>/dev/null; then
            echo "$RELEASE is older than the installed release $OLD_RELEASE (downgrades are refused)"
        else
            echo "$RELEASE is not a descendant of the installed release $OLD_RELEASE (unrelated history; refused)"
        fi
        return 0
    fi
    if (( strict )) && ! git -C "$PROJECT_DIR" merge-base --is-ancestor "$RELEASE" refs/remotes/origin/main 2>/dev/null; then
        echo "commit $RELEASE is not in origin/main"
    fi
    return 0
}

# Sets UPGRADE_KIND (upgrade | upgrade-resume | conflict) and UPGRADE_REASON. Read-only. Unfinished add-ons
# are reported by the preflight (unfinished_addons), not here.
upgrade_check() {
    UPGRADE_KIND=conflict; UPGRADE_REASON=""; UPGRADE_NEEDS_FETCH=0
    local started head unexpected problem
    OLD_RELEASE="$(state_value completed)"
    started="$(state_value upgrade_started)"
    if ! valid_commit "$OLD_RELEASE"; then
        UPGRADE_REASON="no finished installation is recorded in $(INSTALL_STATE) (completed=${OLD_RELEASE:-none}); an upgrade needs one"; return 0
    fi
    if [[ "$(state_value commit)" != "$OLD_RELEASE" ]]; then
        UPGRADE_REASON="the install state records commit $(state_value commit) but completed $OLD_RELEASE"; return 0
    fi
    if [[ ! -d "$PROJECT_DIR/.git" || -L "$PROJECT_DIR" ]]; then
        UPGRADE_REASON="$PROJECT_DIR is not a Git checkout"; return 0
    fi
    if [[ -n "$started" ]]; then
        if [[ "$(state_value upgrade_from)" != "$OLD_RELEASE" ]]; then
            UPGRADE_REASON="the recorded upgrade starts from $(state_value upgrade_from), not from the installed release $OLD_RELEASE"; return 0
        fi
        if [[ "$(state_value upgrade_to)" != "$RELEASE" ]]; then
            UPGRADE_REASON="an upgrade to $(state_value upgrade_to) was started and did not finish: run the installer of that commit with --upgrade (AEGIS_RELEASE_COMMIT=$(state_value upgrade_to)) to continue it, or --upgrade --rollback-upgrade to put $OLD_RELEASE back"; return 0
        fi
    else
        if (( ROLLBACK_UPGRADE )); then UPGRADE_REASON="no unfinished upgrade is recorded: nothing to roll back"; return 0; fi
        if [[ "$RELEASE" == "$OLD_RELEASE" ]]; then
            UPGRADE_REASON="$RELEASE is the release that is installed already (nothing to upgrade)"; return 0
        fi
    fi
    head="$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || true)"
    if [[ "$head" != "$OLD_RELEASE" ]] && ! { [[ -n "$started" && "$head" == "$RELEASE" ]]; }; then
        UPGRADE_REASON="$PROJECT_DIR is at ${head:-?}, not at the installed release $OLD_RELEASE"; return 0
    fi
    if git -C "$PROJECT_DIR" symbolic-ref -q HEAD >/dev/null; then
        UPGRADE_REASON="$PROJECT_DIR is on a branch, expected a detached checkout"; return 0
    fi
    unexpected="$(checkout_unexpected)"
    if [[ -n "$unexpected" ]]; then UPGRADE_REASON="$PROJECT_DIR has local changes: $unexpected"; return 0; fi
    if (( ! ROLLBACK_UPGRADE )); then
        if git -C "$PROJECT_DIR" cat-file -e "$RELEASE^{commit}" 2>/dev/null; then
            problem="$(upgrade_target_problem 0)"
            if [[ -n "$problem" ]]; then UPGRADE_REASON="$problem"; return 0; fi
        else
            UPGRADE_NEEDS_FETCH=1
        fi
    fi
    UPGRADE_REASON=""
    if [[ -n "$started" ]]; then UPGRADE_KIND=upgrade-resume; else UPGRADE_KIND=upgrade; fi
}

preflight_upgrade() {
    say "  info: upgrade $OLD_RELEASE -> $RELEASE ($UPGRADE_KIND); add-ons recorded: worker=$(state_value worker) training=$(state_value training) llm=$(state_value llm)"
    if (( ROLLBACK_UPGRADE )); then return 0; fi
    check "upgrade: deploy/cloud/backup.sh is in the installed checkout (the backup runs first; no backup, no upgrade)" test -f "$PROJECT_DIR/deploy/cloud/backup.sh"
    if (( UPGRADE_NEEDS_FETCH )); then
        check "upgrade: repository: git ls-remote $(upgrade_fetch_url) refs/heads/main (GIT_ASKPASS if set; credentials never printed)" upgrade_repo_reachable
        say "  info: $RELEASE is fetched during the upgrade; being a descendant of the installed release, being in origin/main and the installer comparison are checked right after the fetch, before anything changes"
    else
        check "upgrade: this installer equals install_cloud_demo.sh in $RELEASE" installer_matches_release
        say "  info: $RELEASE is in the checkout already and descends from the installed release (no fetch, no Git credentials needed)"
    fi
}

dry_run_upgrade() {
    section "DRY-RUN PLAN: UPGRADE (nothing is changed)"
    say "  upgrade state: $UPGRADE_KIND${UPGRADE_REASON:+: $UPGRADE_REASON}"
    say "  from ${OLD_RELEASE:-?} to $RELEASE (repository $(upgrade_fetch_url); detached checkout in $PROJECT_DIR; must be in origin/main and a descendant of the installed release)"
    say "  kept: database, secrets, .env, certificate, firewall, timer, the recorded add-ons (worker=$(state_value worker), training=$(state_value training), llm=$(state_value llm))"
    plan "lock $LOCK_FILE; log and evidence in $LOG_ROOT/cloud-install-<utc>/ (0700, files 0600, no secrets)"
    plan "verify the stack as installed BEFORE any change (drift stops the run; checks tied to the new release's version and registry are relaxed)"
    plan "git fetch $(upgrade_fetch_url) main (GIT_ASKPASS / credential helper of this environment; skipped when $RELEASE is in the local origin/main); refuse the same commit, an older one, an unrelated one, one outside origin/main; this installer must equal install_cloud_demo.sh in $RELEASE"
    plan "backup: deploy/cloud/backup.sh of the installed release (the run stops when it fails; the backup path is recorded and printed)"
    plan "record in $(INSTALL_STATE): upgrade_started, upgrade_from, upgrade_to, upgrade_backup, the current image IDs and tags (kept also under aegis-nexus-rollback/*)"
    plan "git checkout --detach $RELEASE under umask 022; normalise permissions of tracked files; release tree and migration checksums; compose config with the recorded overlays (cloud$( (( WORKER_ON )) && echo ', worker')$( (( LLM_ON )) && echo ', llm'))"
    plan "compose build --pull api frontend (the worker runs the API image); the new image IDs are recorded only after the build succeeded"
    plan "migrations of the target release, forward only, registry check against the expected set of the new tree; v14_6b security checks as the install runs them$( (( TRAINING_ON )) && echo ' (skipped: training has run, they assert ml_training_run = 0)')"
    plan "recreate api, frontend$( (( WORKER_ON )) && echo ', ml-worker')$( (( LLM_ON )) && echo ', ollama (only if its config changed)'), edge with the recorded overlays; wait healthy"
    plan "verify (the full --verify set); update $SYSTEMD_DIR units only if the release changed them; then record commit, completed and clear the upgrade keys"
    plan "on a failure after the checkout: previous images retagged, previous checkout restored, containers recreated, verified; DATABASE MIGRATIONS ARE NOT ROLLED BACK (restore from the backup if needed); the state stays resumable"
    say "DRY-RUN: plan complete (nothing was changed)"
}

images_recorded_for_old_release() {
    [[ "$(state_value image_commit)" == "$OLD_RELEASE" && -n "$(state_value image_api)" && -n "$(state_value image_frontend)" ]]
}

# Every version in the database registry is one the target release knows (forward-only: the target adds, never drops).
registry_known_to_target() {
    local registry version
    registry="$(registry_versions 2>/dev/null)" || return 1
    [[ -n "$registry" ]] || return 1
    for version in ${registry//,/ }; do
        [[ ",$EXPECTED_REGISTRY," == *",$version,"* ]] || return 1
    done
}

step_upgrade_fetch() {
    section "FETCH AND CHECK THE TARGET COMMIT"
    local url problem
    url="$(upgrade_fetch_url)"
    if git -C "$PROJECT_DIR" cat-file -e "$RELEASE^{commit}" 2>/dev/null \
       && git -C "$PROJECT_DIR" merge-base --is-ancestor "$RELEASE" refs/remotes/origin/main 2>/dev/null; then
        ok "commit $RELEASE is in the local origin/main already (no fetch, no Git credentials needed)"
    else
        say "  git fetch $url main (credentials from GIT_ASKPASS or the credential helper of this environment; never printed)"
        ( umask 022; GIT_TERMINAL_PROMPT=0 git -C "$PROJECT_DIR" fetch --quiet --no-tags "$url" "+refs/heads/main:refs/remotes/origin/main" ) \
            || fail "git fetch from $url failed (reachable? same GIT_ASKPASS as for the install? or fetch it yourself: git -C $PROJECT_DIR fetch origin main)"
    fi
    problem="$(upgrade_target_problem 1)"
    [[ -z "$problem" ]] || fail "$problem"
    installer_matches_release \
        || fail "this installer ($SELF, sha256 $(sha256sum "$SELF" | cut -d' ' -f1)) differs from install_cloud_demo.sh in $RELEASE: run the installer of the target commit (git -C $PROJECT_DIR show $RELEASE:install_cloud_demo.sh)"
    upgrade_units_plan
    ok "target $RELEASE: descendant of $OLD_RELEASE, in origin/main, installer identical; systemd units to replace: ${UNITS_TODO[*]:-none}"
}

# One backup of the stack as it is, with the script of the installed release; nothing changes before it succeeded.
step_upgrade_backup() {
    section "BACKUP BEFORE THE UPGRADE (deploy/cloud/backup.sh)"
    if [[ -n "$(state_value upgrade_backup)" ]]; then
        UPGRADE_BACKUP_PATH="$(state_value upgrade_backup)"
        ok "the first run of this upgrade took a backup: $UPGRADE_BACKUP_PATH (not repeated)"
        return 0
    fi
    local script="$PROJECT_DIR/deploy/cloud/backup.sh" out path
    if [[ "$TEST_MODE" == 1 && -n "$BACKUP_OVERRIDE" ]]; then script="$BACKUP_OVERRIDE"; fi
    [[ -f "$script" && ! -L "$script" ]] || fail "backup script missing: $script"
    if ! out="$(AEGIS_PROJECT_DIR="$PROJECT_DIR" AEGIS_STATE_DIR="$STATE_DIR" bash "$script" 2>&1)"; then
        printf '%s\n' "$out" >&2
        fail "the backup failed; nothing was changed (no upgrade without a backup)"
    fi
    printf '%s\n' "$out"
    path="$(sed -n 's/^backup: OK //p' <<<"$out" | tail -1)"
    if ! valid_path "$path" || [[ ! -d "$path" ]]; then fail "the backup script did not report an existing backup directory; nothing was changed"; fi
    UPGRADE_BACKUP_PATH="$path"
    ok "backup: $path"
}

# After this record a failure puts the previous release back; before it nothing was changed.
upgrade_begin() {
    section "RECORD THE UPGRADE (before anything changes)"
    if [[ -n "$(state_value upgrade_started)" ]]; then
        UPGRADE_ACTIVE=1
        ok "continuing the upgrade started $(state_value upgrade_started): $(state_value upgrade_from) -> $(state_value upgrade_to); the previous images stay recorded"
        return 0
    fi
    local api_tag frontend_tag
    api_tag="$(docker container inspect -f '{{.Config.Image}}' aegis-api 2>/dev/null || true)"
    frontend_tag="$(docker container inspect -f '{{.Config.Image}}' aegis-frontend 2>/dev/null || true)"
    [[ -n "$api_tag" && -n "$frontend_tag" && -n "$(state_value image_api)" && -n "$(state_value image_frontend)" ]] \
        || fail "cannot read the tags and recorded IDs of the running API and frontend images"
    # Under names of their own, so that nothing prunes them (the build retags the API/frontend tags).
    docker tag "$(state_value image_api)" "aegis-nexus-rollback/api:${OLD_RELEASE:0:12}" || fail "cannot keep the previous API image"
    docker tag "$(state_value image_frontend)" "aegis-nexus-rollback/frontend:${OLD_RELEASE:0:12}" || fail "cannot keep the previous frontend image"
    record_state upgrade_started "$(date -u +%Y-%m-%dT%H:%M:%SZ)" upgrade_from "$OLD_RELEASE" upgrade_to "$RELEASE" \
        upgrade_phase begun upgrade_backup "$UPGRADE_BACKUP_PATH" upgrade_prev_image_commit "$(state_value image_commit)" \
        upgrade_prev_image_api "$(state_value image_api)" upgrade_prev_image_frontend "$(state_value image_frontend)" \
        upgrade_prev_tag_api "$api_tag" upgrade_prev_tag_frontend "$frontend_tag"
    UPGRADE_ACTIVE=1
    ok "recorded: $OLD_RELEASE -> $RELEASE, backup $UPGRADE_BACKUP_PATH, previous images api $(state_value upgrade_prev_image_api) frontend $(state_value upgrade_prev_image_frontend)"
}

step_upgrade_checkout() {
    section "CHECKOUT $RELEASE"
    record_state upgrade_phase checkout
    ( umask 022; git -C "$PROJECT_DIR" -c advice.detachedHead=false checkout --quiet --detach "$RELEASE" ) || fail "git checkout of $RELEASE failed"
    normalize_tree_permissions
    [[ "$(git -C "$PROJECT_DIR" rev-parse HEAD)" == "$RELEASE" ]] || fail "HEAD is not $RELEASE"
    installer_matches_release || fail "this installer ($SELF) differs from install_cloud_demo.sh in $RELEASE"
    local unexpected; unexpected="$(checkout_unexpected)"
    [[ -z "$unexpected" ]] || fail "$PROJECT_DIR has unexpected content: $unexpected"
    verify_release_tree
    check_compose_config || fail "compose config of $RELEASE with the recorded overlays: only edge may publish ports; services, images and flags must match"
    ok "checkout $RELEASE (detached); compose config: only edge publishes ports, ${#ACTIVE_CONTAINERS[@]} services"
}

step_upgrade_build() {
    section "BUILD IMAGES OF $RELEASE"
    if [[ "$(state_value image_commit)" == "$RELEASE" ]] && images_match_record; then
        ok "the images of $RELEASE are built and recorded (not rebuilt)"
        return 0
    fi
    record_state upgrade_phase build
    compose build --pull api frontend || fail "image build failed"
    local api frontend
    api="$(image_id "$API_IMAGE")"; frontend="$(image_id "$FRONTEND_IMAGE")"
    [[ -n "$api" && -n "$frontend" ]] || fail "built images have no ID"
    record_state image_commit "$RELEASE" image_api "$api" image_frontend "$frontend" upgrade_phase built
    ok "built from $RELEASE: api $api, frontend $frontend (recorded; the worker runs the API image)"
}

step_upgrade_migrations() {
    record_state upgrade_phase migrating upgrade_migrating 1
    step_migrations
}

step_upgrade_recreate() {
    section "RECREATE API, FRONTEND, ADD-ON CONTAINERS AND EDGE"
    record_state upgrade_phase recreating upgrade_recreated 1
    compose up -d --no-build --no-deps --force-recreate api frontend || fail "recreating api and frontend failed"
    wait_healthy aegis-api 180
    wait_healthy aegis-frontend 120
    containers_run_recorded_images || fail "the recreated API/frontend containers do not use the images recorded for $RELEASE"
    if (( WORKER_ON )); then
        compose up -d --no-build --no-deps --force-recreate ml-worker || fail "recreating ml-worker failed"
        wait_healthy "$WORKER_CONTAINER" 120
    fi
    if (( LLM_ON )); then
        compose up -d --no-build --no-deps ollama || fail "updating aegis-ollama failed"
        wait_healthy "$OLLAMA_CONTAINER" 300
    fi
    compose up -d --no-build --no-deps --force-recreate edge || fail "recreating the edge failed"
    wait_healthy aegis-edge 60
    ok "recreated with the recorded overlays (cloud$( (( WORKER_ON )) && echo ', worker')$( (( LLM_ON )) && echo ', llm'))"
}

# systemd units of the target release: replaced only when the installed file is exactly the previous release's
# (anything else is drift and stops the run, decided before anything changes: upgrade_units_plan).
# The certbot deploy hook is a tracked file: the checkout updated it.
UNITS_TODO=()
upgrade_units_plan() {
    local unit dest
    UNITS_TODO=()
    for unit in "$SERVICE_UNIT" "$TIMER_UNIT"; do
        dest="$SYSTEMD_DIR/$unit"
        if [[ ! -e "$dest" ]]; then UNITS_TODO+=("$unit"); continue; fi
        if cmp -s <(git -C "$PROJECT_DIR" show "$RELEASE:deploy/cloud/systemd/$unit" 2>/dev/null) "$dest"; then continue; fi
        if cmp -s <(git -C "$PROJECT_DIR" show "$OLD_RELEASE:deploy/cloud/systemd/$unit" 2>/dev/null) "$dest"; then
            UNITS_TODO+=("$unit")
        else
            fail "$dest differs from the release unit of both $OLD_RELEASE and $RELEASE (drift; not overwritten)"
        fi
    done
}

step_upgrade_units() {
    section "SYSTEMD UNITS AND DEPLOY HOOK OF $RELEASE"
    local unit changed=0
    for unit in "${UNITS_TODO[@]}"; do
        install -m 0644 "$PROJECT_DIR/deploy/cloud/systemd/$unit" "$SYSTEMD_DIR/$unit"
        changed=1
    done
    if (( changed )); then
        systemctl daemon-reload || fail "systemctl daemon-reload failed"
        systemctl restart "$TIMER_UNIT" || fail "systemctl restart $TIMER_UNIT failed"
    fi
    step_systemd
    [[ -x "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh" ]] || fail "deploy hook is not executable"
    ok "units: ${UNITS_TODO[*]:-unchanged}; deploy hook = the one of $RELEASE (certbot calls it by its path in the checkout)"
}

upgrade_finish() {
    local backup; backup="$(state_value upgrade_backup)"
    UPGRADE_BACKUP_SHOWN="$backup"
    record_state commit "$RELEASE" completed "$RELEASE" edge_mode "$(env_value AEGIS_EDGE_MODE)" \
        release_previous "$OLD_RELEASE" upgraded "$(date -u +%Y-%m-%dT%H:%M:%SZ)" upgrade_last_backup "$backup" \
        -upgrade_started -upgrade_from -upgrade_to -upgrade_phase -upgrade_backup -upgrade_prev_image_commit \
        -upgrade_prev_image_api -upgrade_prev_image_frontend -upgrade_prev_tag_api -upgrade_prev_tag_frontend \
        -upgrade_migrating -upgrade_recreated
    UPGRADE_ACTIVE=0
}

wait_healthy_soft() {
    local name="$1" timeout="${2:-120}" waited=0 status
    while (( waited < timeout )); do
        status="$(container_health "$name")"
        [[ "$status" == healthy ]] && return 0
        [[ "$status" == unhealthy || "$status" == missing ]] && return 1
        sleep 2; waited=$((waited + 2))
    done
    return 1
}

# Puts the previous release back: checkout, image tags, recorded image IDs, containers; then verifies it.
# Best effort and never exits (it runs from the failure trap); returns 0 only when the previous release
# verifies. Database migrations are NOT undone. The state keeps the upgrade keys when it returns 1.
upgrade_rollback() {
    local reason="$1" rc=0 phase old backup kind id tag head
    old="$(state_value upgrade_from)"
    phase="$(state_value upgrade_phase)"
    backup="$(state_value upgrade_backup)"
    valid_commit "$old" || return 1
    echo "UPGRADE ROLLBACK to $old ($reason; phase: ${phase:-?})" >&2
    UPGRADE_ACTIVE=0
    head="$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || true)"
    if [[ "$phase" == begun && "$head" == "$old" ]]; then
        echo "  nothing had been changed yet" >&2
    else
        if [[ "$head" != "$old" ]]; then
            ( umask 022; git -C "$PROJECT_DIR" -c advice.detachedHead=false checkout --quiet --force --detach "$old" ) || rc=1
            ( normalize_tree_permissions ) || rc=1
        fi
        for kind in api frontend; do
            id="$(state_value "upgrade_prev_image_$kind")"; tag="$(state_value "upgrade_prev_tag_$kind")"
            if [[ -n "$id" && -n "$tag" && "$(image_id "$tag")" != "$id" ]]; then docker tag "$id" "$tag" || rc=1; fi
        done
        if [[ -n "$(state_value upgrade_prev_image_commit)" ]]; then
            record_state image_commit "$(state_value upgrade_prev_image_commit)" image_api "$(state_value upgrade_prev_image_api)" \
                image_frontend "$(state_value upgrade_prev_image_frontend)" || rc=1
        fi
        if [[ "$phase" == recreating || "$phase" == finishing || -n "$(state_value upgrade_recreated)" ]]; then
            compose up -d --no-build --no-deps --force-recreate api frontend >/dev/null || rc=1
            if (( WORKER_ON )); then compose up -d --no-build --no-deps --force-recreate ml-worker >/dev/null || rc=1; fi
            if (( LLM_ON )); then compose up -d --no-build --no-deps ollama >/dev/null || rc=1; fi
            compose up -d --no-build --no-deps --force-recreate edge >/dev/null || rc=1
            for id in aegis-api aegis-frontend aegis-edge; do wait_healthy_soft "$id" 180 || rc=1; done
            if (( WORKER_ON )); then wait_healthy_soft "$WORKER_CONTAINER" 120 || rc=1; fi
            if (( LLM_ON )); then wait_healthy_soft "$OLLAMA_CONTAINER" 300 || rc=1; fi
        fi
    fi
    if (( rc == 0 )); then
        VERIFY_PHASE=previous
        PROBE_IMAGE="$(state_value image_api)"
        verify_all || rc=1
    fi
    if [[ "$phase" == migrating || "$phase" == recreating || "$phase" == finishing || -n "$(state_value upgrade_migrating)" ]]; then
        echo "  NOTE: the migrations of the target release may already be applied; database migrations cannot be rolled back, the previous release now runs on that schema. The backup taken before the upgrade: ${backup:-unknown} (restore: README_DEPLOY_CLOUD_DEMO.md section 10.5)" >&2
    elif [[ -n "$backup" ]]; then
        echo "  the backup taken before the upgrade: $backup" >&2
    fi
    if (( rc == 0 )); then
        record_state upgrade_last_rollback "$(date -u +%Y-%m-%dT%H:%M:%SZ)" upgrade_last_backup "$backup" \
            -upgrade_started -upgrade_from -upgrade_to -upgrade_phase -upgrade_backup -upgrade_prev_image_commit \
            -upgrade_prev_image_api -upgrade_prev_image_frontend -upgrade_prev_tag_api -upgrade_prev_tag_frontend \
        -upgrade_migrating -upgrade_recreated || return 1
        echo "  rolled back: $old is installed again and verifies" >&2
        return 0
    fi
    return 1
}

upgrade_main() {
    take_lock
    start_logging
    trap on_failure EXIT
    preflight || fail "preflight failed; nothing was changed"
    upgrade_check
    [[ "$UPGRADE_KIND" != conflict ]] || fail "$UPGRADE_KIND: $UPGRADE_REASON"
    INSTALL_KIND=upgrade
    say "install kind: $UPGRADE_KIND ($OLD_RELEASE -> $RELEASE)"
    if (( ROLLBACK_UPGRADE )); then
        section "ROLLBACK OF THE UNFINISHED UPGRADE"
        upgrade_rollback "requested with --rollback-upgrade" \
            || fail "the previous release did not verify after the rollback; the upgrade state is kept (see above)"
        write_evidence
        trap - EXIT
        say "UPGRADE ROLLED BACK"
        finish_logging
        return 0
    fi
    if [[ "$UPGRADE_KIND" == upgrade ]]; then
        VERIFY_PHASE=previous
        PROBE_IMAGE="$(state_value image_api)"
        verify_all || fail "the installation does not verify before the change; nothing was changed"
        VERIFY_PHASE=current
        PROBE_IMAGE=""
    else
        warn "continuing an unfinished upgrade: the stack is partly on the new release, so it is verified at the end (the previous images and the backup stay as recorded)"
    fi
    step_upgrade_fetch
    step_upgrade_backup
    upgrade_begin
    step_upgrade_checkout
    step_upgrade_build
    step_upgrade_migrations
    step_upgrade_recreate
    record_state upgrade_phase finishing
    verify_all || fail "post-upgrade verification failed"
    step_upgrade_units
    upgrade_finish
    write_evidence
    trap - EXIT
    say "UPGRADE COMPLETE: $OLD_RELEASE -> $RELEASE (backup taken before it: $UPGRADE_BACKUP_SHOWN)"
    finish_logging
}

# ------------------------------------------------------------------------------ verification (read-only)
container_env_is() { docker container inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$1" 2>/dev/null | grep -qx "$2"; }
worker_role_login() { [[ "$(sql_scalar "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker'")" == t ]]; }
worker_secrets_ok() {
    local name
    for name in worker_db_password ml_split_key; do
        [[ "$(stat -c '%u:%g %a' "$PROJECT_DIR/secrets/$name" 2>/dev/null || true)" == "$OWNER_API 400" ]] || return 1
    done
}
api_has_no_split_key() { ! docker container inspect -f '{{range .Mounts}}{{.Destination}} {{end}}' aegis-api 2>/dev/null | grep -q ml_split_key; }

verify_worker() {
    check "worker: $WORKER_CONTAINER on aegis-internal only" on_internal_network_only "$WORKER_CONTAINER"
    check "worker: no egress from aegis-internal (1.1.1.1:443, 8.8.8.8:53, DNS)" no_egress_from_internal
    if [[ "$VERIFY_PHASE" == previous ]]; then   # the previous release may have used another tag: the worker runs the API's image
        check "worker: $WORKER_CONTAINER runs the API image of the stack" test "$(container_image "$WORKER_CONTAINER")" = "$(container_image aegis-api)"
    else
        check "worker: $WORKER_CONTAINER runs the API image $API_IMAGE" test "$(docker container inspect -f '{{.Config.Image}}' "$WORKER_CONTAINER" 2>/dev/null || true)" = "$API_IMAGE"
    fi
    check "worker: API enabled (AEGIS_ML_WORKER_ENABLED=true)" api_env_is AEGIS_ML_WORKER_ENABLED=true
    check "worker: the worker runs with the same flag" container_env_is "$WORKER_CONTAINER" AEGIS_ML_WORKER_ENABLED=true
    check "worker: aegis_worker may log in (role LOGIN)" worker_role_login
    check "worker: AEGIS_ML_SPLIT_KEY_ID in .env = the recorded split key ID" test "$(env_value AEGIS_ML_SPLIT_KEY_ID)" = "$(state_value worker_split_key_id)"
    check "worker: secrets worker_db_password and ml_split_key are 0400, owner $OWNER_API" worker_secrets_ok
    check "worker: the split key is not mounted into the API" api_has_no_split_key
    if (( TRAINING_ON )); then
        check "training: server flag on for the API and the worker (AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true)" api_env_is AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true
        check "training: the worker carries the same flag" container_env_is "$WORKER_CONTAINER" AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true
        check "training: database switch on (ml_external_training_enabled())" test "$(sql_scalar "SELECT ml_external_training_enabled()" 2>/dev/null || true)" = t
    elif (( TRAINING_RESUME )); then
        say "  info: --enable-training is being resumed: the training flag of the API is not required to be off or on yet"
    else
        check "training off (AEGIS_ML_EXTERNAL_TRAINING_ENABLED=false)" api_env_is AEGIS_ML_EXTERNAL_TRAINING_ENABLED=false
    fi
}

no_egress_from_internal() {
    docker run --rm --network aegis-internal --read-only --cap-drop ALL --security-opt no-new-privileges:true \
        --user 10001:10001 --memory 128m --entrypoint python "${PROBE_IMAGE:-$API_IMAGE}" -c '
import socket
reached = []
for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53)):
    try:
        socket.create_connection((host, port), timeout=3).close()
        reached.append(f"{host}:{port}")
    except OSError:
        pass
try:
    socket.getaddrinfo("example.org", 443)
    reached.append("dns")
except OSError:
    pass
raise SystemExit(1 if reached else 0)' >/dev/null 2>&1
}
internal_network_is_internal() { [[ "$(docker network inspect -f '{{.Internal}}' aegis-internal 2>/dev/null || true)" == true ]]; }
on_internal_network_only() {
    [[ "$(docker container inspect -f '{{range $name, $net := .NetworkSettings.Networks}}{{$name}} {{end}}' "$1" 2>/dev/null | xargs)" == aegis-internal ]]
}
api_explain_configured() {
    [[ "$(api_inside 'from aegis_nexus.llm_explain import local_endpoint
from aegis_nexus.settings import get_settings
s = get_settings()
local_endpoint(s.llm_base_url)
print(s.llm_explain_enabled, s.llm_explain_financial_enabled, s.llm_model, s.llm_timeout_seconds)' 2>/dev/null)" == "True True $OLLAMA_MODEL 300" ]]
}
# Anonymous POST: 401/403 means the route exists and the API is up; the 503 llm_explain.disabled of
# a switched-off deployment is behind authentication, which this read-only check does not have.
explain_route_mounted() {
    local code
    code="$(api_inside 'import urllib.error as e, urllib.request as u
request = u.Request("http://127.0.0.1:8000/api/v1/simulation-runs/00000000-0000-0000-0000-000000000000/explanations",
                    data=b"{}", method="POST", headers={"Content-Type": "application/json"})
try:
    print(u.urlopen(request, timeout=5).status)
except e.HTTPError as error:
    print(error.code)' 2>/dev/null)"
    [[ "$code" == 401 || "$code" == 403 ]]
}

verify_llm() {
    check "LLM: $OLLAMA_CONTAINER on aegis-internal only" on_internal_network_only "$OLLAMA_CONTAINER"
    check "LLM: aegis-internal is an internal network" internal_network_is_internal
    check "LLM: no egress from aegis-internal (1.1.1.1:443, 8.8.8.8:53, DNS)" no_egress_from_internal
    check "LLM: AEGIS_OLLAMA_IMAGE in .env = the recorded digest" test "$(env_value AEGIS_OLLAMA_IMAGE)" = "$(state_value llm_image)"
    check "LLM: $OLLAMA_CONTAINER runs the recorded image" test "$(docker container inspect -f '{{.Config.Image}}' "$OLLAMA_CONTAINER" 2>/dev/null || true)" = "$(state_value llm_image)"
    check "LLM: explanation on (AEGIS_LLM_EXPLAIN_ENABLED=true, financial facts on)" api_env_is AEGIS_LLM_EXPLAIN_ENABLED=true
    check "LLM: API settings: local endpoint accepted, model $OLLAMA_MODEL, timeout 300 s" api_explain_configured
    check "LLM: the API sees $OLLAMA_MODEL at http://ollama:11434" ollama_lists_model
    check "LLM: explanation route mounted (anonymous POST refused with 401/403)" explain_route_mounted
}

container_ok() {
    [[ "$(docker container inspect -f '{{.State.Health.Status}} {{.RestartCount}}' "$1" 2>/dev/null || true)" == "healthy 0" ]]
}
container_absent() { ! container_exists "$1"; }

only_edge_publishes() {
    local name bindings
    for name in "${ACTIVE_CONTAINERS[@]}"; do
        bindings="$(docker container inspect -f '{{range $p, $b := .HostConfig.PortBindings}}{{$p}} {{end}}' "$name" 2>/dev/null | xargs)"
        if [[ "$name" == aegis-edge ]]; then
            [[ "$bindings" == "8080/tcp 8443/tcp" ]] || return 1
        else
            [[ -z "$bindings" ]] || return 1
        fi
    done
}

api_inside() {
    docker exec aegis-api python -c "$@"
}
api_ready() {
    [[ "$(api_inside 'import urllib.request as u; print(u.urlopen("http://127.0.0.1:8000/api/v1/health/ready", timeout=5).status)' 2>/dev/null)" == 200 ]]
}
api_version_is() {
    [[ "$(api_inside 'import json, urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5))["version"])' 2>/dev/null)" == "$API_VERSION" ]]
}
openapi_matches_contract() {
    local runtime expected
    runtime="$(api_inside 'import hashlib, json, urllib.request as u; print(hashlib.sha256(json.dumps(json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json", timeout=5)), sort_keys=True).encode()).hexdigest())' 2>/dev/null)"
    expected="$(python3 -c 'import hashlib, json, sys; print(hashlib.sha256(json.dumps(json.load(open(sys.argv[1])), sort_keys=True).encode()).hexdigest())' "$PROJECT_DIR/$CONTRACT_FILE")"
    [[ -n "$runtime" && "$runtime" == "$expected" ]]
}
api_env_is() { docker container inspect -f '{{range .Config.Env}}{{println .}}{{end}}' aegis-api 2>/dev/null | grep -qx "$1"; }

edge_curl() { curl -sS --noproxy '*' -k --max-time 10 --resolve "$HOST:443:127.0.0.1" --resolve "$HOST:80:127.0.0.1" "$@"; }
http_code() { edge_curl -o /dev/null -w '%{http_code}' "$@" 2>/dev/null || true; }
redirects_to_https() { [[ "$(edge_curl -o /dev/null -w '%{http_code} %{redirect_url}' "http://$HOST/workspace" 2>/dev/null)" == "301 https://$HOST/workspace" ]]; }
hsts_header() { edge_curl -D - -o /dev/null "https://$HOST/" 2>/dev/null | tr -d '\r' | sed -n 's/^[Ss]trict-[Tt]ransport-[Ss]ecurity: //p'; }
hsts_as_configured() {
    local age; age="$(env_value AEGIS_EDGE_HSTS_MAX_AGE)"
    if [[ "$age" == 0 ]]; then [[ -z "$(hsts_header)" ]]; else [[ "$(hsts_header)" == "max-age=$age" ]]; fi
}
tls12_ok() { [[ "$(http_code --tlsv1.2 --tls-max 1.2 "https://$HOST/")" == 200 ]]; }
tls11_refused() { [[ "$(http_code --tlsv1.1 --tls-max 1.1 "https://$HOST/")" == 000 ]]; }
served_fingerprint() {
    openssl s_client -connect 127.0.0.1:443 -servername "$HOST" </dev/null 2>/dev/null \
        | openssl x509 -noout -fingerprint -sha256 2>/dev/null | sed 's/.*=//'
}
served_matches_active() {
    local want got
    want="$(openssl x509 -noout -fingerprint -sha256 -in "$(cert_file)" 2>/dev/null | sed 's/.*=//')"
    got="$(served_fingerprint)"
    [[ -n "$want" && "$got" == "$want" ]]
}
public_tcp_ports_only() {
    local port
    for port in $(ss -Htln 2>/dev/null | awk '{ print $4 }' | grep -vE '^(127\.|\[::1\]|::1)' | sed 's/.*://' | sort -un); do
        [[ "$port" == 22 || "$port" == 80 || "$port" == 443 ]] || return 1
    done
}
timer_active() {
    [[ "$(systemctl is-enabled "$TIMER_UNIT" 2>/dev/null || true)" == enabled && "$(systemctl is-active "$TIMER_UNIT" 2>/dev/null || true)" == active ]]
}
firewall_exact() {
    ZONE="$(external_zone)" || return 1
    [[ "$(zone_services)" == "http https ssh" && -z "$(fw --list-ports | xargs)" && -z "$(zone_problems)" ]] && ipv6_absent
}

verify_all() {
    section "VERIFY (read-only)"
    FAILURES=0
    local name path mode
    for name in "${ACTIVE_CONTAINERS[@]}"; do
        if (( TRAINING_RESUME )) && [[ "$name" == "$WORKER_CONTAINER" ]]; then   # recreated again by the resumed step
            check "$name exists (--enable-training is being resumed: health is checked again after the recreation)" container_exists "$name"
        else
            check "$name healthy, restarts 0" container_ok "$name"
        fi
    done
    for name in "${INACTIVE_CONTAINERS[@]}"; do check "$name absent" container_absent "$name"; done
    check "published ports: only aegis-edge (8080/tcp, 8443/tcp), none on any other container" only_edge_publishes
    if [[ "$VERIFY_PHASE" == previous ]]; then
        # The release that is running was built and checked by ITS installer: here only what does not depend on
        # the constants of the newer one (image IDs as recorded, registry a subset of what the target knows).
        check "API and frontend images were recorded when built from the installed release $OLD_RELEASE" images_recorded_for_old_release
        check "API and frontend containers run the recorded images" containers_run_recorded_images
        check "migrations recorded in the database are all known to the target release" registry_known_to_target
        check "API /api/v1/health/ready = 200 (inside the container)" api_ready
    else
        check "API and frontend images = the IDs recorded when built from the release" images_match_record
        check "API and frontend containers run the recorded images" containers_run_recorded_images
        check "migrations exactly $EXPECTED_REGISTRY" test "$(registry_versions 2>/dev/null)" = "$EXPECTED_REGISTRY"
        check "API /api/v1/health/ready = 200 (inside the container)" api_ready
        check "API version $API_VERSION" api_version_is
        check "OpenAPI digest = ${CONTRACT_FILE##*/} (inside the container)" openapi_matches_contract
    fi
    check "API cookies Secure (AEGIS_COOKIE_SECURE=true; HttpOnly and SameSite=Strict are fixed in code)" api_env_is AEGIS_COOKIE_SECURE=true
    if (( WORKER_ON )); then
        verify_worker
    else
        check "worker off (AEGIS_ML_WORKER_ENABLED=false)" api_env_is AEGIS_ML_WORKER_ENABLED=false
        if [[ "$MODE" == verify ]] && (( ENABLE_WORKER || ENABLE_TRAINING )); then
            check "worker mode is enabled (recorded by install_cloud_demo.sh --enable-worker)" false
        fi
    fi
    if [[ "$MODE" == verify ]] && (( ENABLE_TRAINING && WORKER_ON && ! TRAINING_ON )); then
        check "training mode is enabled (recorded by install_cloud_demo.sh --enable-training)" false
    fi
    check "LLM draft off (AEGIS_LLM_DRAFT_ENABLED=false)" api_env_is AEGIS_LLM_DRAFT_ENABLED=false
    if (( LLM_ON )); then
        verify_llm
    elif [[ "$MODE" == verify ]] && (( ENABLE_LLM )); then
        check "LLM mode is enabled (recorded by install_cloud_demo.sh --enable-llm)" false
    fi
    mode="$(env_value AEGIS_EDGE_MODE)"
    if [[ "$mode" == https ]]; then
        for path in / /workspace /workspace/infrastructure /console; do
            check "edge https $path = 200" test "$(http_code "https://$HOST$path")" = 200
        done
        check "edge https /api/v1/health/ready = 200" test "$(http_code "https://$HOST/api/v1/health/ready")" = 200
        check "edge /api/docs = 404" test "$(http_code "https://$HOST/api/docs")" = 404
        check "edge /api/openapi.json = 404" test "$(http_code "https://$HOST/api/openapi.json")" = 404
        check "http -> https redirect" redirects_to_https
        check "HSTS as configured (max-age $(env_value AEGIS_EDGE_HSTS_MAX_AGE); 0 = no header)" hsts_as_configured
        check "TLS 1.2 accepted" tls12_ok
        check "TLS 1.1 refused" tls11_refused
        check "served certificate = edge-tls/current/fullchain.pem" served_matches_active
    else
        check "edge bootstrap: application not served over HTTP (503)" test "$(http_code "http://$HOST/")" = 503
        check "edge bootstrap: nothing on 443" test "$(http_code "https://$HOST/")" = 000
    fi
    check "public TCP listeners only on 22, 80, 443" public_tcp_ports_only
    check "$TIMER_UNIT enabled and active" timer_active
    check "firewall: zone of the public interface has exactly ssh http https, no ports, nothing else open; no IPv6" firewall_exact
    if (( FAILURES )); then
        unfinished_addons | sed 's/^/  hint: /' >&2
        echo "VERIFY: $FAILURES check(s) failed" >&2
        return 1
    fi
    say "VERIFY: all checks passed"
}

# ------------------------------------------------------------------------------ evidence
write_evidence() {
    section "EVIDENCE"
    local summary="$LOG_DIR/summary.txt" name value leaked=0 secret_names=("${SECRETS[@]}")
    if (( WORKER_ON )); then secret_names+=(worker_db_password ml_split_key); fi
    {
        echo "installer: $SCRIPT_VERSION"
        echo "release: $RELEASE"
        echo "install kind: $INSTALL_KIND"
        if [[ "$INSTALL_KIND" == upgrade ]]; then
            echo "upgrade: $OLD_RELEASE -> $RELEASE; backup ${UPGRADE_BACKUP_SHOWN:-none}; images api $(state_value image_api) frontend $(state_value image_frontend)"
        fi
        echo "host: $HOST ($EXPECTED_IP)"
        for name in "$POSTGRES_IMAGE" "$API_IMAGE" "$FRONTEND_IMAGE" "$EDGE_IMAGE"; do
            echo "image: $name $(docker image inspect -f '{{.Id}}' "$name" 2>/dev/null || echo '?')"
        done
        echo "migrations: $(registry_versions 2>/dev/null)"
        if (( LLM_ON )); then echo "llm: enabled, $OLLAMA_MODEL, image $OLLAMA_IMAGE"; else echo "llm: off"; fi
        if (( WORKER_ON )); then
            echo "worker: enabled, split key id $(env_value AEGIS_ML_SPLIT_KEY_ID), training $( (( TRAINING_ON )) && echo on || echo off)"
        else
            echo "worker: off"
        fi
        echo "edge mode: $(env_value AEGIS_EDGE_MODE), HSTS max-age $(env_value AEGIS_EDGE_HSTS_MAX_AGE)"
        if [[ -f "$(cert_file)" ]]; then
            echo "certificate: $(openssl x509 -noout -subject -enddate -fingerprint -sha256 -in "$(cert_file)" | tr '\n' ' ')"
        else
            echo "certificate: none (bootstrap)"
        fi
        echo "firewall: $(ZONE="$(external_zone 2>/dev/null)" firewall_plan 2>/dev/null || echo unknown)"
        echo "timer: $(systemctl is-enabled "$TIMER_UNIT" 2>/dev/null || true)/$(systemctl is-active "$TIMER_UNIT" 2>/dev/null || true)"
    } > "$summary"
    chmod 0600 "$summary"
    # No secret value and no private key may appear in the log or the evidence.
    for name in "${secret_names[@]}"; do
        value="$(cat "$PROJECT_DIR/secrets/$name")"
        if grep -rqF -- "$value" "$LOG_DIR"; then leaked=1; echo "  LEAK: the value of secrets/$name appears in $LOG_DIR" >&2; fi
    done
    unset value
    if grep -rqE -- '-----BEGIN [A-Z ]*PRIVATE KEY-----' "$LOG_DIR"; then leaked=1; echo "  LEAK: a private key appears in $LOG_DIR" >&2; fi
    (( leaked == 0 )) || fail "secret material found in the log directory"
    ok "summary $summary; no secret values or private keys in $LOG_DIR"
}

admin_instructions() {
    say
    say "Administrators are created interactively (passwords are typed, never logged):"
    say "  docker exec -it aegis-api python -m aegis_nexus.cli.bootstrap_admin"
    say "  docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <first-admin> --username <second-admin>"
    say "  docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <first-admin> --username <third-admin>"
}

# ------------------------------------------------------------------------------ main
# An add-on changes a finished installation of this release; nothing else is touched.
addon_main() {
    take_lock
    start_logging
    trap on_failure EXIT
    preflight || fail "preflight failed; nothing was changed"
    INSTALL_KIND="$(installation_state)"
    [[ "$INSTALL_KIND" == installed ]] || fail "add-ons need a finished installation of $RELEASE (state: $INSTALL_KIND)"
    say "install kind: $INSTALL_KIND"
    if (( ENABLE_WORKER && ! WORKER_ON )) && [[ "$(env_value AEGIS_ML_WORKER_ENABLED)" == true ]]; then
        # An earlier --enable-worker enabled the API and stopped before the worker started: the API flag is
        # on although nothing is recorded, so the stack cannot verify as "worker off". Continue from there.
        warn "AEGIS_ML_WORKER_ENABLED=true in .env without a recorded worker: resuming --enable-worker (the stack is verified at the end)"
    else
        if (( LLM_RESUME )); then
            warn "an earlier --enable-llm recorded $(state_value llm_image) without llm=enabled: resuming --enable-llm (a stopped $OLLAMA_CONTAINER of that image is expected; the rest of the stack must verify)"
            if container_exists "$OLLAMA_CONTAINER"; then
                [[ "$(docker container inspect -f '{{.Config.Image}}' "$OLLAMA_CONTAINER" 2>/dev/null || true)" == "$(state_value llm_image)" ]] \
                    || fail "$OLLAMA_CONTAINER does not run the image recorded for the LLM ($(state_value llm_image)); not changed (README_DEPLOY_CLOUD_DEMO.md section 11)"
            fi
        fi
        if (( TRAINING_RESUME )); then
            warn "an earlier --enable-training did not finish: resuming --enable-training (the training flag and the health of $WORKER_CONTAINER are not required before the resume; the rest of the stack must verify)"
        fi
        verify_all || fail "the installation does not verify before the change; nothing was changed"
    fi
    if (( ENABLE_LLM )); then step_llm; record_state llm enabled; fi
    if (( ENABLE_WORKER )); then step_worker; fi
    if (( ENABLE_TRAINING )); then step_training; fi
    verify_all || fail "post-change verification failed"
    write_evidence
    trap - EXIT
    say "ADD-ON COMPLETE"
    finish_logging
}

main() {
    validate_parameters
    load_overlay_state
    case "$MODE" in
        addon) addon_main; return ;;
        upgrade) upgrade_main; return ;;
        preflight) preflight; return ;;
        dry-run)
            local rc=0
            preflight || rc=1
            if (( UPGRADE )); then dry_run_upgrade; else dry_run_plan; fi
            return "$rc" ;;
        verify) verify_all; return ;;
    esac

    take_lock
    start_logging
    trap on_failure EXIT
    preflight || fail "preflight failed; nothing was changed"
    INSTALL_KIND="$(installation_state)"
    [[ "$INSTALL_KIND" != conflict* ]] || fail "$INSTALL_KIND"
    say "install kind: $INSTALL_KIND"
    AWAITING_CERTIFICATE=0
    step_checkout
    step_files
    step_compose_config
    step_postgres
    step_role
    step_migrations
    step_application
    step_edge
    step_certificate
    step_systemd
    step_firewall
    if (( HARDEN_SSH )); then step_ssh; fi
    verify_all || fail "post-install verification failed"
    record_state edge_mode "$(env_value AEGIS_EDGE_MODE)"
    record_state completed "$RELEASE"
    write_evidence
    admin_instructions
    trap - EXIT
    if (( AWAITING_CERTIFICATE )); then
        say "INSTALL COMPLETE (edge in bootstrap mode; certificate pending: re-run with --issue-certificate)"
    else
        say "INSTALL COMPLETE"
    fi
    finish_logging
}

main
