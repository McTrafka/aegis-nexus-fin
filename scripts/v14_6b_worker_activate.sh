#!/usr/bin/env bash
set -Eeuo pipefail

# AEGIS NEXUS V14.6b prepare worker: preparation, activation and deactivation
# (Stage 2C, C0.4; docs/v14_6b/STAGE2C_DEPLOYMENT_PLAN.md sections 5 and 6).
# Data preparation only: nothing here trains a model or touches ml_training_run.
#
#   v14_6b_worker_activate.sh --check [--job <job-id>]       read-only state report
#   v14_6b_worker_activate.sh --prepare [--rotate-split-key]  C3: secrets, split key ID, isolation, trial run
#   v14_6b_worker_activate.sh --enable                        C4 6.1: role LOGIN, flag true, API only
#   v14_6b_worker_activate.sh --enable --start-worker         C4 6.2 step 5: start aegis-ml-worker
#   v14_6b_worker_activate.sh --disable --actor <admin>       6.4: cancel queued jobs, drain, reap, NOLOGIN
#   v14_6b_worker_activate.sh --disable --keep-queued         6.4: keep queued jobs, drain, reap, NOLOGIN
#
# Every mode except --check changes runtime and needs its own Project Lead decision
# (C3, C4, deactivation). --enable refuses without Docker SELinux support (C2, D2).
# All C4 user actions go through the frontend :8080 from the trusted LAN (D3).
#
# Stack. By default the LAN deployment (compose.yaml + compose.backend.yaml [+ compose.worker.yaml]).
# AEGIS_ACTIVATE_STACK=cloud is for the public cloud demo and is set by install_cloud_demo.sh
# --enable-worker: every compose call then also loads compose.cloud.yaml (published ports of api and
# frontend removed, Secure cookies) and compose.cloud-worker.yaml, plus compose.cloud-llm.yaml with
# AEGIS_ACTIVATE_CLOUD_LLM=1, and the backup is deploy/cloud/backup.sh. Without the cloud files this
# script would publish the API on the LAN address and turn the Secure cookie off on a public server.
#
# Secrets (secrets/worker_db_password, secrets/ml_split_key) are generated here,
# owned by uid 10001, mode 0400, and never printed, logged or passed on a command
# line. The role password reaches PostgreSQL only as a SCRAM-SHA-256 verifier,
# through a pipe. The split key ID (C0.7) is not secret and is printed for comparison.
# Dataset values, group values and job results are never printed: only counts,
# statuses, identifiers and checksums.

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$PROJECT_DIR/.env"
SECRETS_DIR="$PROJECT_DIR/secrets"
PASSWORD_FILE="$SECRETS_DIR/worker_db_password"
SPLIT_KEY_FILE="$SECRETS_DIR/ml_split_key"
WORKER_CONTAINER="aegis-ml-worker"
WORKER_IMAGE="aegis-nexus-api:0.16.2-working"
WORKER_UID=10001
WORKER_GID=10001
QUARANTINE_DIR="/var/lib/aegis-nexus/ml-quarantine"
JOB_TIMEOUT_SECONDS=600
LEASE_SECONDS=120
POLL_SECONDS="${AEGIS_ACTIVATE_POLL_SECONDS:-10}"
# Graceful drain budget: the job time limit plus a margin (plan 6.4 step 3).
DRAIN_SECONDS="${AEGIS_ACTIVATE_DRAIN_SECONDS:-$((JOB_TIMEOUT_SECONDS + 30))}"
STAMP="$(date +%Y%m%d_%H%M%S)"
STACK="${AEGIS_ACTIVATE_STACK:-lan}"
case "$STACK" in
    lan)
        BASE_FILES=(-f compose.yaml -f compose.backend.yaml)
        WORKER_FILES=(-f compose.yaml -f compose.backend.yaml -f compose.worker.yaml --profile worker)
        BACKUP_SCRIPT="$SCRIPT_DIR/aegis_backup.sh"
        BACKUP_DIR="$BACKUP_ROOT"
        ;;
    cloud)
        # compose.worker.yaml sits in both lists: its ml-worker is in the "worker" profile, so
        # compose_base (api only) never starts it, and compose.cloud-worker.yaml needs its service.
        CLOUD_FILES=(-f compose.yaml -f compose.backend.yaml -f compose.worker.yaml -f compose.cloud.yaml -f compose.cloud-worker.yaml)
        if [[ "${AEGIS_ACTIVATE_CLOUD_LLM:-0}" == "1" ]]; then CLOUD_FILES+=(-f compose.cloud-llm.yaml); fi
        BASE_FILES=("${CLOUD_FILES[@]}")
        WORKER_FILES=("${CLOUD_FILES[@]}" --profile worker)
        BACKUP_SCRIPT="$SCRIPT_DIR/../deploy/cloud/backup.sh"
        BACKUP_DIR="$BACKUP_ROOT/cloud"
        ;;
    *) echo "ERROR: AEGIS_ACTIVATE_STACK must be lan or cloud" >&2; exit 2 ;;
esac

ARGUMENTS="$*"
MODE=""
KEEP_QUEUED=0
ROTATE=0
START_WORKER=0
ACTOR=""
JOB_ID=""

log() { printf '%s\n' "$*"; }
section() { printf '\n=== %s ===\n' "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

usage() {
    echo "usage:" >&2
    sed -n '7,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit 2
}

set_mode() { [[ -z "$MODE" ]] || die "choose one of --check, --prepare, --enable, --disable"; MODE="$1"; }
while (( $# )); do
    case "$1" in
        --check) set_mode check ;;
        --prepare) set_mode prepare ;;
        --enable) set_mode enable ;;
        --disable) set_mode disable ;;
        --keep-queued) KEEP_QUEUED=1 ;;
        --rotate-split-key) ROTATE=1 ;;
        --start-worker) START_WORKER=1 ;;
        --actor) shift; ACTOR="${1:-}" ;;
        --job) shift; JOB_ID="${1:-}" ;;
        -h|--help) usage ;;
        *) die "unknown argument: $1" ;;
    esac
    shift
done
[[ -n "$MODE" ]] || usage
[[ "$ROTATE" == "0" || "$MODE" == "prepare" ]] || die "--rotate-split-key belongs to --prepare"
[[ "$START_WORKER" == "0" || "$MODE" == "enable" ]] || die "--start-worker belongs to --enable"
[[ "$KEEP_QUEUED" == "0" || "$MODE" == "disable" ]] || die "--keep-queued belongs to --disable"
[[ -z "$ACTOR" || "$MODE" == "disable" ]] || die "--actor belongs to --disable"
[[ -z "$JOB_ID" || "$MODE" == "check" ]] || die "--job belongs to --check"
[[ -z "$ACTOR" || "$ACTOR" =~ ^[A-Za-z0-9._@-]{1,64}$ ]] || die "--actor must be a plain username"
[[ -z "$JOB_ID" || "$JOB_ID" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] \
    || die "--job must be a job UUID"
if [[ "$MODE" == "disable" && "$KEEP_QUEUED" == "1" && -n "$ACTOR" ]]; then
    die "--keep-queued keeps queued jobs; --actor is only needed to cancel them"
fi

# ------------------------------------------------------------------ helpers

# The flag and the split key ID come from .env only (an exported shell value would
# override .env in compose interpolation and split API and worker apart, C0.8).
compose_base() {
    (cd "$PROJECT_DIR" && env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID \
        docker compose "${BASE_FILES[@]}" "$@")
}
compose_worker() {
    (cd "$PROJECT_DIR" && env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID \
        docker compose "${WORKER_FILES[@]}" "$@")
}

# One SQL statement, tagged /* q:<name> */, as the database owner; result unaligned.
db() {
    docker exec aegis-postgres sh -c \
        'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' sh "$1"
}
# Statements from stdin (keeps the role verifier off every command line).
db_stdin() {
    docker exec -i aegis-postgres sh -c \
        'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null
}

count_status() { db "/* q:count_status */ SELECT count(*) FROM ml_training_prep_job WHERE status = '$1'"; }
count_active() { db "/* q:count_active */ SELECT count(*) FROM ml_training_prep_job WHERE status IN ('queued', 'running')"; }
worker_login() { db "/* q:worker_login */ SELECT rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker'"; }
worker_sessions() { db "/* q:worker_sessions */ SELECT count(*) FROM pg_stat_activity WHERE usename = 'aegis_worker'"; }
training_runs() { db "/* q:count_training_runs */ SELECT count(*) FROM ml_training_run"; }
status_summary() {
    db "/* q:status_summary */ SELECT status::text || '|' || count(*) FROM ml_training_prep_job GROUP BY status ORDER BY status"
}
# Active (queued or running) jobs pinned with a split key ID other than $1.
active_key_mismatch() {
    db "/* q:active_key_mismatch */ SELECT count(*) FROM ml_training_prep_job WHERE status IN ('queued', 'running')
        AND config->>'split_key_id' IS DISTINCT FROM '$1'"
}

# .env: read one value without sourcing the file; write atomically, keeping mode.
env_get() {
    [[ -f "$ENV_FILE" ]] || { echo ""; return 0; }
    awk -F= -v key="$1" '$0 ~ "^[[:space:]]*" key "[[:space:]]*=" {sub(/^[^=]*=/, ""); v=$0}
        END {gsub(/^[[:space:]"'\'']+|[[:space:]"'\'']+$/, "", v); print v}' "$ENV_FILE"
}
env_set() {
    local key="$1" value="$2" tmp
    [[ -f "$ENV_FILE" ]] || die ".env not found at $ENV_FILE"
    tmp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
    awk -v key="$key" -v value="$value" '
        $0 ~ "^[[:space:]]*" key "[[:space:]]*=" { if (!done) print key "=" value; done = 1; next }
        { print }
        END { if (!done) print key "=" value }' "$ENV_FILE" > "$tmp"
    chmod --reference="$ENV_FILE" "$tmp"
    chown --reference="$ENV_FILE" "$tmp" 2>/dev/null || true
    mv -f "$tmp" "$ENV_FILE"
}
flag_value() { local v; v="$(env_get AEGIS_ML_WORKER_ENABLED)"; v="${v,,}"; echo "${v:-false}"; }

key_id_of_file() { python3 -I "$SCRIPT_DIR/v14_6b_split_key_id.py" "$SPLIT_KEY_FILE"; }

docker_selinux() { [[ "$(docker info --format '{{json .SecurityOptions}}')" == *name=selinux* ]]; }
host_selinux() { command -v selinuxenabled >/dev/null && selinuxenabled; }

# One line: the container status, or "absent". docker inspect prints an empty line
# for a missing container before failing, which must not leak into the value.
container_state() {
    local state
    state="$(docker inspect "$WORKER_CONTAINER" \
        --format '{{.State.Status}}' 2>/dev/null || true)"
    printf '%s\n' "${state:-absent}"
}
health_of() { docker inspect "$1" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || echo missing; }
wait_healthy() {
    local container="$1" attempts="$2"
    for ((i = 1; i <= attempts; i++)); do
        case "$(health_of "$container")" in
            healthy) return 0 ;;
            unhealthy|missing) return 1 ;;
        esac
        sleep 3
    done
    return 1
}

# Secret file checks: present, long enough, owner uid 10001, not group/world accessible.
secret_ok() {
    local file="$1" min="$2" mode owner
    [[ -f "$file" && ! -L "$file" ]] || return 1
    (( $(stat -c '%s' "$file") >= min )) || return 1
    mode="$(stat -c '%a' "$file")"; owner="$(stat -c '%u' "$file")"
    (( (8#$mode & 8#077) == 0 )) && [[ "$owner" == "$WORKER_UID" ]]
}
secret_report() {
    if [[ -e "$1" ]]; then
        log "  $(basename "$1"): present, $(stat -c '%s bytes, mode %a, owner %u:%g' "$1")"
    else
        log "  $(basename "$1"): absent"
    fi
}

recreate_api() {
    compose_base up -d --no-build --force-recreate --no-deps api
    wait_healthy aegis-api 40 || die "aegis-api did not become healthy"
}

# What the running API actually uses (C0.7/C0.8): flag, readiness, key ID, no key.
api_worker_state() {
    docker exec -i aegis-api python - <<'PY'
from pathlib import Path
from aegis_nexus.settings import get_settings
s = get_settings()
assert s.ml_split_key_file is None and not Path("/run/secrets/ml_split_key").exists(), "split key reached the API"
print(f"{str(s.ml_worker_enabled).lower()}|{str(s.ml_worker_ready).lower()}|{s.ml_split_key_id_value() or '-'}")
PY
}

# Isolation of the rendered worker service (plan 5.2 step 1); also: no split key in the API.
check_worker_config() {
    compose_worker config --format json | python3 -I -c '
import json, os, sys
doc = json.load(sys.stdin)
w = doc["services"]["ml-worker"]
api = doc["services"]["api"]
problems = []
def need(ok, what):
    if not ok:
        problems.append(what)
need(not w.get("ports") and not w.get("expose"), "no published or exposed ports")
need(list(w.get("networks") or {}) == ["aegis-internal"], "network aegis-internal only")
need(doc["networks"]["aegis-internal"].get("internal") is True, "aegis-internal is internal")
need(w.get("read_only") is True, "read-only root filesystem")
need(w.get("tmpfs") == ["/tmp:size=64m,mode=1777"], "tmpfs /tmp 64m")
need(w.get("cap_drop") == ["ALL"], "cap_drop ALL")
need("no-new-privileges:true" in (w.get("security_opt") or []), "no-new-privileges")
need(w.get("user") == "10001:10001", "user 10001:10001")
need(float(w.get("cpus", 0)) == 1.0, "1 CPU")
need(str(w.get("mem_limit")) in ("536870912", "512m") and str(w.get("memswap_limit")) in ("536870912", "512m"), "512 MiB, no swap")
need(int(w.get("pids_limit", 0)) == 64, "pids 64")
vols = [v for v in w.get("volumes") or [] if v.get("target") == "/var/lib/aegis-nexus/ml-quarantine"]
need(len(vols) == 1 and vols[0].get("read_only") is True, "quarantine mounted read-only")
need(len(w.get("volumes") or []) == 1, "no other volume")
need({s.get("source") for s in w.get("secrets") or []} == {"worker_db_password", "ml_split_key"}, "worker secrets")
need(not any(s.get("source") == "ml_split_key" for s in api.get("secrets") or []), "split key not mounted into the api")
need("AEGIS_ML_SPLIT_KEY_FILE" not in (api.get("environment") or {}), "api has no split key file")
need(w["environment"].get("AEGIS_ML_WORKER_ENABLED") == api["environment"].get("AEGIS_ML_WORKER_ENABLED"), "one flag for api and worker")
if os.environ.get("AEGIS_ACTIVATE_STACK") == "cloud":
    need(not api.get("ports") and not doc["services"]["frontend"].get("ports"), "api and frontend publish no port")
    need(api["environment"].get("AEGIS_COOKIE_SECURE") == "true", "api cookies Secure")
    need(api["environment"].get("AEGIS_LLM_DRAFT_ENABLED") == "false", "LLM draft off")
    need(all(not svc.get("ports") for name, svc in doc["services"].items() if name != "edge"), "only the edge publishes ports")
if problems:
    print("FAIL: worker isolation: " + "; ".join(problems))
    sys.exit(1)
print("PASS: rendered worker isolation (no ports, internal network, ro quarantine, read-only, cap_drop ALL, "
      "no-new-privileges, 10001:10001, 1 CPU, 512 MiB without swap, pids 64; split key only in the worker)")
'
}

# ------------------------------------------------------------- preconditions
section "V14.6b PREPARE WORKER: $ARGUMENTS"
[[ "$(id -u)" == "0" ]] || die "run as root"
for tool in docker python3 awk stat sha256sum; do
    command -v "$tool" >/dev/null || die "required tool is missing: $tool"
done
[[ -d "$PROJECT_DIR" && -f "$PROJECT_DIR/compose.worker.yaml" ]] || die "release tree with compose.worker.yaml not found at $PROJECT_DIR"
if [[ "$STACK" == "cloud" ]]; then
    [[ -f "$PROJECT_DIR/compose.cloud.yaml" && -f "$PROJECT_DIR/compose.cloud-worker.yaml" ]] \
        || die "AEGIS_ACTIVATE_STACK=cloud needs compose.cloud.yaml and compose.cloud-worker.yaml in $PROJECT_DIR"
    [[ "${AEGIS_ACTIVATE_CLOUD_LLM:-0}" != "1" || -f "$PROJECT_DIR/compose.cloud-llm.yaml" ]] \
        || die "AEGIS_ACTIVATE_CLOUD_LLM=1 needs compose.cloud-llm.yaml in $PROJECT_DIR"
fi
[[ "$(health_of aegis-postgres)" == "healthy" ]] || die "aegis-postgres is not healthy"
if [[ "${AEGIS_ACTIVATE_ALLOW_TRAINING_RUNS:-0}" != "1" ]]; then
    [[ "$(db "/* q:count_training_runs */ SELECT count(*) FROM ml_training_run")" == "0" ]] \
        || die "ml_training_run is not empty; external training must not exist (stop and report; with experimental training, AEGIS_ACTIVATE_ALLOW_TRAINING_RUNS=1)"
fi

FLAG="$(flag_value)"
ENV_KEY_ID="$(env_get AEGIS_ML_SPLIT_KEY_ID)"
[[ "$FLAG" == "true" || "$FLAG" == "false" ]] || die "AEGIS_ML_WORKER_ENABLED in .env must be true or false (found '$FLAG')"

# ---------------------------------------------------------------- --check
if [[ "$MODE" == "check" ]]; then
    section "CONFIGURATION (.env and secrets; secret content is never shown)"
    log "AEGIS_ML_WORKER_ENABLED (api and worker): $FLAG"
    log "AEGIS_ML_SPLIT_KEY_ID: ${ENV_KEY_ID:-<unset>}"
    secret_report "$PASSWORD_FILE"
    secret_report "$SPLIT_KEY_FILE"
    FILE_KEY_ID="-"
    if [[ -e "$SPLIT_KEY_FILE" ]]; then
        FILE_KEY_ID="$(key_id_of_file)" || FILE_KEY_ID="unreadable"
        log "split key ID from secrets/ml_split_key: $FILE_KEY_ID"
    fi
    KEY_IDS_MATCH=0
    [[ -n "$ENV_KEY_ID" && "$FILE_KEY_ID" == "$ENV_KEY_ID" ]] && KEY_IDS_MATCH=1
    log "split key ID .env vs key file: $([[ "$KEY_IDS_MATCH" == 1 ]] && echo match || echo 'NO MATCH or unset')"
    if [[ "$FLAG" == "true" && -e "$SPLIT_KEY_FILE" ]] && cmp -s "$SPLIT_KEY_FILE" "$SECRETS_DIR/ml_fingerprint_key"; then
        log "WARNING: ml_split_key equals ml_fingerprint_key (must differ)"
    fi

    section "DATABASE (counts and attributes only)"
    LOGIN="$(worker_login)"
    SESSIONS="$(worker_sessions)"
    log "aegis_worker LOGIN: $LOGIN; open sessions: $SESSIONS"
    log "prepare jobs by status: $(status_summary | paste -sd' ' - | sed 's/^$/none/')"
    log "ml_training_run: 0"
    if [[ -n "$ENV_KEY_ID" ]]; then
        log "active jobs pinned with another split key ID: $(active_key_mismatch "$ENV_KEY_ID")"
    fi

    section "RUNTIME"
    API_STATE="$(api_worker_state 2>/dev/null || echo 'unknown|unknown|-')"
    log "API: enabled|ready|key_id = $API_STATE"
    WSTATE="$(container_state)"
    log "worker container $WORKER_CONTAINER: $WSTATE"
    if [[ "$WSTATE" != "absent" ]]; then
        log "worker process label: $(docker inspect "$WORKER_CONTAINER" --format '{{.ProcessLabel}}' 2>/dev/null || echo '-')"
    fi
    if docker_selinux; then log "Docker SELinux support: enabled (C2 done)"; else log "Docker SELinux support: DISABLED (C2 pending; activation not allowed, D2)"; fi
    if [[ -e "$PASSWORD_FILE" && -e "$SPLIT_KEY_FILE" ]]; then
        check_worker_config || true
    else
        log "worker isolation: not checked (worker secrets not prepared yet)"
    fi

    if [[ -n "$JOB_ID" ]]; then
        section "JOB $JOB_ID (identifiers, statuses and checksums only)"
        log "status: $(db "/* q:job_status */ SELECT status::text || ' attempt=' || attempt || ' failure=' || coalesce(failure_code, '-')
            FROM ml_training_prep_job WHERE id = '$JOB_ID'")"
        log "audit actions: $(db "/* q:job_audit */ SELECT string_agg(action, ',' ORDER BY occurred_at) FROM audit_event
            WHERE object_type = 'ml_training_prep_job' AND object_id = '$JOB_ID'")"
        JOB_KEY_ID="$(db "/* q:job_key_id */ SELECT config->>'split_key_id' FROM ml_training_prep_job WHERE id = '$JOB_ID'")"
        log "pinned split key ID: ${JOB_KEY_ID:-<none>} ($([[ -n "$ENV_KEY_ID" && "$JOB_KEY_ID" == "$ENV_KEY_ID" ]] && echo 'matches .env' || echo 'DIFFERS from .env'))"
        ASSET="$(db "/* q:job_asset */ SELECT a.storage_key || '|' || btrim(j.asset_sha256) FROM ml_training_prep_job j
            JOIN ml_external_dataset_version v ON v.id = j.dataset_version_id JOIN ml_dataset_asset a ON a.id = v.asset_id
            WHERE j.id = '$JOB_ID'")"
        if [[ "$ASSET" == *"|"* && -f "$QUARANTINE_DIR/${ASSET%%|*}" ]]; then
            [[ "$(sha256sum "$QUARANTINE_DIR/${ASSET%%|*}" | awk '{print $1}')" == "${ASSET##*|}" ]] \
                && log "quarantine file: sha256 unchanged" || log "quarantine file: sha256 CHANGED"
        else
            log "quarantine file: not checked"
        fi
    fi

    section "STATE"
    if [[ "$FLAG" == "false" && "$LOGIN" == "f" && "$WSTATE" != "running" && "$SESSIONS" == "0" ]]; then
        log "STATE: disabled (flag false, aegis_worker NOLOGIN, worker not running)"
        exit 0
    fi
    if [[ "$FLAG" == "true" && "$LOGIN" == "t" && "$KEY_IDS_MATCH" == "1" && "${API_STATE%%|*}" == "true" ]] && docker_selinux; then
        log "STATE: enabled (flag true, aegis_worker LOGIN, split key IDs match, Docker SELinux on; worker $WSTATE)"
        exit 0
    fi
    log "STATE: INCONSISTENT — see above; run --disable to return to a safe state"
    exit 1
fi

# --------------------------------------------------------------- --prepare
if [[ "$MODE" == "prepare" ]]; then
    [[ "$FLAG" == "false" ]] || die "--prepare runs with the worker off; AEGIS_ML_WORKER_ENABLED is true (use --disable first)"
    [[ "$(worker_login)" == "f" ]] || die "aegis_worker must be NOLOGIN for --prepare"
    [[ "$(container_state)" != "running" ]] || die "$WORKER_CONTAINER is running"
    [[ -s "$SECRETS_DIR/app_db_password" && -s "$SECRETS_DIR/ml_fingerprint_key" ]] || die "C1 secrets are missing"

    section "SECRETS (generated once, never printed)"
    install -d -m 0700 "$SECRETS_DIR"
    if [[ "$ROTATE" == "1" ]]; then
        ACTIVE="$(count_active)"
        [[ "$ACTIVE" == "0" ]] || die "split key rotation refused: $ACTIVE queued/running prepare jobs (finish or cancel them first)"
        if [[ -e "$SPLIT_KEY_FILE" ]]; then
            install -d -m 0700 "$BACKUP_ROOT/secrets"
            OLD="$BACKUP_ROOT/secrets/ml_split_key.${STAMP}"
            cp -p "$SPLIT_KEY_FILE" "$OLD"
            chown root:root "$OLD"; chmod 0400 "$OLD"
            log "previous split key kept for investigation: $OLD (0400, root)"
            rm -f "$SPLIT_KEY_FILE"
        fi
    fi
    umask 077
    if [[ ! -e "$PASSWORD_FILE" ]]; then
        head -c 32 /dev/urandom | base64 | tr -d '\n' > "$PASSWORD_FILE"
        log "created secrets/worker_db_password"
    fi
    if [[ ! -e "$SPLIT_KEY_FILE" ]]; then
        head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$SPLIT_KEY_FILE"
        log "created secrets/ml_split_key"
    fi
    for file in "$PASSWORD_FILE" "$SPLIT_KEY_FILE"; do
        chown "$WORKER_UID:$WORKER_GID" "$file"
        chmod 0400 "$file"
        if host_selinux; then chcon --reference="$SECRETS_DIR/app_db_password" "$file"; fi
    done
    secret_ok "$PASSWORD_FILE" 32 || die "secrets/worker_db_password must be >= 32 bytes, owner $WORKER_UID, not group/world accessible"
    secret_ok "$SPLIT_KEY_FILE" 32 || die "secrets/ml_split_key must be >= 32 bytes, owner $WORKER_UID, not group/world accessible"
    ! cmp -s "$SPLIT_KEY_FILE" "$SECRETS_DIR/ml_fingerprint_key" || die "ml_split_key must differ from ml_fingerprint_key"
    secret_report "$PASSWORD_FILE"
    secret_report "$SPLIT_KEY_FILE"

    section "SPLIT KEY ID (C0.7, not secret)"
    KEY_ID="$(key_id_of_file)"
    if [[ -n "$ENV_KEY_ID" && "$ENV_KEY_ID" != "$KEY_ID" ]]; then
        MISMATCH="$(active_key_mismatch "$KEY_ID")"
        [[ "$MISMATCH" == "0" ]] || die "$MISMATCH queued/running jobs are pinned with the previous key ID; refusing to change it"
        log "AEGIS_ML_SPLIT_KEY_ID changes: $ENV_KEY_ID -> $KEY_ID"
    fi
    env_set AEGIS_ML_SPLIT_KEY_ID "$KEY_ID"
    env_set AEGIS_ML_WORKER_ENABLED false
    log "AEGIS_ML_SPLIT_KEY_ID=$KEY_ID (written to .env; the API reads it when it is next recreated)"

    section "ISOLATION CHECKS (plan 5.2)"
    check_worker_config
    log "--- trial run with the flag false (expects exit 0 and no database login)"
    TRIAL="$(compose_worker run --rm --no-deps ml-worker 2>&1)" || die "trial run of the worker failed"
    grep -q "prepare worker is disabled" <<<"$TRIAL" || die "trial run did not report a disabled worker"
    [[ "$(worker_sessions)" == "0" ]] || die "aegis_worker opened a database session during the trial run"
    log "PASS: trial run exited 0 (disabled), no aegis_worker session"
    log "--- egress from the aegis-internal network (expects no connection, no DNS)"
    docker run --rm --network aegis-internal --read-only --cap-drop ALL --security-opt no-new-privileges:true \
        --user "$WORKER_UID:$WORKER_GID" --entrypoint python "$WORKER_IMAGE" -c '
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
assert not reached, "egress possible: " + ",".join(reached)
print("PASS: no egress (1.1.1.1:443, 8.8.8.8:53, DNS)")
' || die "the worker network can reach the outside"
    log "--- quarantine is read-only for the worker (expects Read-only file system)"
    docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true \
        --user "$WORKER_UID:$WORKER_GID" -v "$QUARANTINE_DIR:$QUARANTINE_DIR:ro,z" --entrypoint python "$WORKER_IMAGE" -c '
import errno, os, sys
try:
    open(os.path.join(sys.argv[1], ".ro-probe"), "w")
except OSError as error:
    assert error.errno == errno.EROFS, error.errno
    print("PASS: write refused (Read-only file system)")
else:
    raise SystemExit("quarantine is writable for the worker")
' "$QUARANTINE_DIR" || die "the quarantine is writable for the worker"
    section "C3 PREPARED"
    log "worker secrets ready, split key ID $KEY_ID, flag false, aegis_worker NOLOGIN, no worker container."
    log "Docker SELinux support: $(docker_selinux && echo enabled || echo 'DISABLED — C2 is required before --enable')"
    exit 0
fi

# ---------------------------------------------------------------- --enable
if [[ "$MODE" == "enable" ]]; then
    host_selinux || die "host SELinux is not enabled; activation requires C2 (decision D2)"
    docker_selinux || die "Docker runs without SELinux support; activation requires C2 (decision D2)"
    secret_ok "$PASSWORD_FILE" 32 || die "secrets/worker_db_password is missing or unsafe; run --prepare"
    secret_ok "$SPLIT_KEY_FILE" 32 || die "secrets/ml_split_key is missing or unsafe; run --prepare"
    KEY_ID="$(key_id_of_file)"
    [[ "$ENV_KEY_ID" == "$KEY_ID" ]] || die "AEGIS_ML_SPLIT_KEY_ID in .env does not match secrets/ml_split_key; run --prepare"
    [[ "$(active_key_mismatch "$KEY_ID")" == "0" ]] || die "queued/running jobs are pinned with another split key ID"
    [[ "$(health_of aegis-api)" == "healthy" ]] || die "aegis-api is not healthy"
    check_worker_config

    if [[ "$START_WORKER" == "1" ]]; then
        section "START WORKER (plan 6.2 step 5)"
        [[ "$FLAG" == "true" ]] || die "run --enable first (flag is false)"
        [[ "$(worker_login)" == "t" ]] || die "aegis_worker is NOLOGIN; run --enable first"
        API_STATE="$(api_worker_state)"
        [[ "$API_STATE" == "true|true|$KEY_ID" ]] || die "the API is not enabled with this split key ID ($API_STATE)"
        [[ "$(container_state)" != "running" ]] || die "$WORKER_CONTAINER is already running"
        compose_worker up -d --no-build --no-deps ml-worker
        sleep "$POLL_SECONDS"
        WSTATE="$(container_state)"
        if [[ "$WSTATE" != "running" ]]; then
            compose_worker stop -t 30 ml-worker || true
            die "$WORKER_CONTAINER is $WSTATE after start (exit 3 = network egress, 4 = split key/ID); see docker logs"
        fi
        LABEL="$(docker inspect "$WORKER_CONTAINER" --format '{{.ProcessLabel}}')"
        if [[ "$LABEL" != *:container_t:* ]]; then
            compose_worker stop -t 30 ml-worker || true
            die "$WORKER_CONTAINER does not run confined (process label '$LABEL'); stopped"
        fi
        LIMITS="$(docker inspect "$WORKER_CONTAINER" --format \
            '{{.HostConfig.Memory}}|{{.HostConfig.MemorySwap}}|{{.HostConfig.NanoCpus}}|{{.HostConfig.PidsLimit}}|{{.HostConfig.ReadonlyRootfs}}|{{json .HostConfig.CapDrop}}|{{json .HostConfig.PortBindings}}')"
        if [[ "$LIMITS" != '536870912|536870912|1000000000|64|true|["ALL"]|{}' \
              && "$LIMITS" != '536870912|536870912|1000000000|64|true|["ALL"]|null' ]]; then
            compose_worker stop -t 30 ml-worker || true
            die "$WORKER_CONTAINER limits differ from the plan ($LIMITS); stopped"
        fi
        WORKER_LOG="$(docker logs "$WORKER_CONTAINER" 2>&1 || true)"
        grep -q "split key id $KEY_ID" <<<"$WORKER_LOG" \
            || { compose_worker stop -t 30 ml-worker || true; die "the worker did not report split key id $KEY_ID; stopped"; }
        log "PASS: $WORKER_CONTAINER running, $LABEL, limits 512 MiB/no swap/1 CPU/pids 64, read-only, no ports"
        log "PASS: worker split key id $KEY_ID (matches the API)"
        log "Next: v14_6b_prepare_smoke.py --phase verify --job <id> through :8080, then --check --job <id>."
        exit 0
    fi

    section "ENABLE API (plan 6.1)"
    [[ "$FLAG" == "false" ]] || die "the flag is already true; use --check (or --disable to start over)"
    [[ "$(container_state)" != "running" ]] || die "$WORKER_CONTAINER is running; the worker starts only after the control job is queued"
    ENABLED=0
    ENABLE_DONE=0
    # Any failure from here on (die, a failing command, a signal) restores the disabled
    # state: flag false, API recreated if it was, role NOLOGIN. EXIT also covers die().
    restore_disabled() {
        local code=$?
        [[ "$ENABLE_DONE" == "1" ]] && return 0
        trap - EXIT INT TERM
        set +e
        (( code != 0 )) || code=1
        echo "ERROR: --enable failed (exit $code); restoring the disabled state" >&2
        env_set AEGIS_ML_WORKER_ENABLED false
        if [[ "$ENABLED" == "1" ]]; then
            compose_base up -d --no-build --force-recreate --no-deps api
            wait_healthy aegis-api 40 || echo "WARNING: aegis-api is not healthy after the restore" >&2
        fi
        db "/* q:set_nologin */ ALTER ROLE aegis_worker NOLOGIN" >/dev/null
        echo "restored: flag false, aegis_worker NOLOGIN" >&2
        exit "$code"
    }
    trap restore_disabled EXIT
    trap 'exit 130' INT TERM

    BACKUP_OUTPUT="$(AEGIS_PROJECT_DIR="$PROJECT_DIR" AEGIS_BACKUP_ROOT="$BACKUP_DIR" bash "$BACKUP_SCRIPT")"
    if [[ "$STACK" == "cloud" ]]; then
        log "$(tail -n 3 <<<"$BACKUP_OUTPUT")"
    else
        log "$(grep -E '^(DB_BACKUP|MANIFEST)=' <<<"$BACKUP_OUTPUT")"
    fi
    install -d -m 0700 "$BACKUP_ROOT/releases"
    (umask 077 && { echo "prepare_jobs:"; status_summary; echo "ml_training_run=0"; } \
        > "$BACKUP_ROOT/releases/pre_worker_enable_${STAMP}_aggregates.txt")
    log "aggregate snapshot: $BACKUP_ROOT/releases/pre_worker_enable_${STAMP}_aggregates.txt"

    python3 -I "$SCRIPT_DIR/v14_6b_role_password.py" "$PASSWORD_FILE" | db_stdin
    [[ "$(worker_login)" == "t" ]] || die "aegis_worker did not become LOGIN"
    log "aegis_worker: LOGIN, CONNECTION LIMIT 3 (SCRAM verifier; no clear-text password was sent)"

    env_set AEGIS_ML_WORKER_ENABLED true
    ENABLED=1
    recreate_api
    API_STATE="$(api_worker_state)"
    [[ "$API_STATE" == "true|true|$KEY_ID" ]] || die "the API did not pick up the flag and split key ID ($API_STATE)"
    ENABLE_DONE=1
    trap - EXIT INT TERM
    log "PASS: API enabled|ready|key_id = $API_STATE; worker NOT started"
    section "API ENABLED — the worker is still stopped"
    if [[ "$STACK" == "cloud" ]]; then
        log "Next: --enable --start-worker (install_cloud_demo.sh --enable-worker does it); the API is reached only through the edge over HTTPS."
    else
        log "Next (plan 6.2, through http://192.168.1.192:8080 from the trusted LAN only):"
        log "  python3 -I scripts/v14_6b_prepare_smoke.py --phase enqueue    (201 queued, stays queued, duplicate -> 409)"
        log "  bash scripts/v14_6b_worker_activate.sh --enable --start-worker"
    fi
    exit 0
fi

# --------------------------------------------------------------- --disable
if [[ "$MODE" == "disable" ]]; then
    QUEUED="$(count_status queued)"
    RUNNING="$(count_status running)"
    log "before: flag $FLAG, aegis_worker LOGIN $(worker_login), worker $(container_state), queued $QUEUED, running $RUNNING"
    ACTOR_ID=""
    if [[ "$KEEP_QUEUED" == "0" ]] && (( QUEUED + RUNNING > 0 )); then
        # Queued jobs are cancelled by default, so that the draining worker cannot keep
        # taking them; ml_prep_job_cancel records the Admin who cancelled them (audit).
        [[ -n "$ACTOR" ]] || die "$QUEUED queued and $RUNNING running jobs: pass --actor <admin username> to cancel queued jobs, or --keep-queued to keep them queued"
        ACTOR_ID="$(db "/* q:actor_admin */ SELECT u.id FROM app_user u JOIN user_role r ON r.user_id = u.id
            WHERE u.username = '$ACTOR' AND u.status = 'active' AND r.role = 'Admin' LIMIT 1")"
        [[ -n "$ACTOR_ID" ]] || die "--actor $ACTOR is not an active Admin"
    fi
    cancel_queued() {
        [[ "$KEEP_QUEUED" == "0" && -n "$ACTOR_ID" ]] || return 0
        local cancelled
        cancelled="$(db "/* q:cancel_queued */ SELECT count(*) FILTER (WHERE ml_prep_job_cancel(j.id, j.organization_id, '$ACTOR_ID', 'worker-disable-$STAMP'))
            FROM ml_training_prep_job j WHERE j.status = 'queued'")"
        log "cancelled queued jobs (as $ACTOR): $cancelled"
        [[ "$(count_status queued)" == "0" ]] || die "queued jobs remain after cancelling (another organization?); worker left draining"
    }

    section "1. FLAG FALSE (API only): no new prepare jobs"
    if [[ "$FLAG" == "true" ]]; then
        env_set AEGIS_ML_WORKER_ENABLED false
        recreate_api
    fi
    API_STATE="$(api_worker_state)"
    [[ "${API_STATE%%|*}" == "false" ]] || die "the API still reports the flag on ($API_STATE)"
    log "PASS: API enabled|ready|key_id = $API_STATE; enqueue -> 403 ml.worker.disabled"

    section "2. QUEUED JOBS"
    if [[ "$KEEP_QUEUED" == "1" ]]; then
        log "--keep-queued: $(count_status queued) queued jobs stay queued; the draining worker claims none of them"
    else
        cancel_queued
    fi

    section "3. GRACEFUL DRAIN (finish the running job, claim nothing more)"
    if [[ "$(container_state)" == "running" ]]; then
        docker update --restart=no "$WORKER_CONTAINER" >/dev/null
        docker kill --signal TERM "$WORKER_CONTAINER" >/dev/null
        log "SIGTERM sent; waiting up to ${DRAIN_SECONDS} s (job limit ${JOB_TIMEOUT_SECONDS} s)"
        WAITED=0
        while [[ "$(container_state)" == "running" ]] && (( WAITED < DRAIN_SECONDS )); do
            sleep "$POLL_SECONDS"
            WAITED=$((WAITED + POLL_SECONDS))
            log "  ${WAITED}s: running jobs $(count_status running), worker $(container_state)"
        done
        if [[ "$(container_state)" == "running" ]]; then
            log "WARNING: drain timed out; emergency stop (plan 6.4 step 4)"
            compose_worker stop -t 30 ml-worker || docker kill "$WORKER_CONTAINER" >/dev/null
        fi
    fi
    log "worker container: $(container_state)"

    section "4. EXPLICIT REAPER AFTER THE LEASE (the stopped worker cannot reap)"
    for attempt in 1 2; do
        RUNNING="$(count_status running)"
        (( RUNNING > 0 )) || break
        WAIT="$(db "/* q:lease_wait */ SELECT greatest(coalesce(ceil(extract(epoch FROM max(lease_expires_at) - clock_timestamp())), 0), 0)::int
            FROM ml_training_prep_job WHERE status = 'running'")"
        (( WAIT <= LEASE_SECONDS + 30 )) || WAIT=$((LEASE_SECONDS + 30))
        log "attempt $attempt: $RUNNING running jobs; waiting ${WAIT}s for the lease to expire"
        sleep "$WAIT"
        log "reaped (as aegis_app): $(db "/* q:reap */ SET ROLE aegis_app; SELECT ml_prep_job_reap()")"
    done
    cancel_queued  # jobs returned to the queue by the reaper (default mode)
    RUNNING="$(count_status running)"
    [[ "$RUNNING" == "0" ]] || die "$RUNNING jobs are still running; aegis_worker stays LOGIN — repeat --disable after the lease"

    section "5. ROLE NOLOGIN"
    db "/* q:set_nologin */ ALTER ROLE aegis_worker NOLOGIN" >/dev/null
    db "/* q:terminate_sessions */ SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE usename = 'aegis_worker'" >/dev/null
    [[ "$(worker_login)" == "f" && "$(worker_sessions)" == "0" ]] || die "aegis_worker is not NOLOGIN without sessions"

    section "DISABLED"
    log "flag false, worker $(container_state), aegis_worker NOLOGIN, running 0, queued $(count_status queued), ml_training_run 0"
    log "prepare jobs by status: $(status_summary | paste -sd' ' - | sed 's/^$/none/')"
    log "Jobs and audit stay in the database for investigation (deletion is refused by a trigger)."
    exit 0
fi
