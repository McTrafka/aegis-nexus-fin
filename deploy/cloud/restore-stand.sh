#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — restore a backup onto a NEW, EMPTY cloud stand (README §10.5).
#
#   sudo bash /opt/aegis-nexus/deploy/cloud/restore-stand.sh <backup dir> --new-stand --ml-fingerprint-key FILE
#
# Precondition: install_cloud_demo.sh of exactly the backup's release commit has completed on this
# host, with the PostgreSQL image of the backup (same image ID), and nothing has been used yet.
# A fresh install already has the cluster roles (aegis_db_owner from the image, aegis_app LOGIN with
# the password of secrets/app_db_password, aegis_worker from 0012, aegis_function_owner from 0014)
# and an empty schema 0001-0018. Therefore roles.sql is NOT applied: the existing roles must equal
# the roles recorded in the backup, otherwise nothing is changed. Order:
#   1. backup integrity (files.tar against its inventory included), release commit, database
#      name/owner and PostgreSQL image ID = manifest; the ML fingerprint key of the SOURCE stand is
#      required and must match ml_fingerprint_key_check of the manifest (HMAC of a fixed label);
#   2. trial restore of the same backup in a temporary PostgreSQL 17 (restore-verify.sh) = PASS;
#   3. the stand is new and empty: only "postgres" and the stand database, migrations 0001-0018,
#      no row in any table but schema_migrations (and the one disabled switch row of migration 0017); roles and memberships = manifest; the quarantine
#      (<state>/ml-quarantine) and import (<project>/import) directories have no entries;
#   4. aegis-edge, aegis-frontend, aegis-api stopped (PostgreSQL keeps running); no other session;
#   5. the empty database is RENAMED to <db>_preinstall_<utc> (kept; never dropped by this script);
#   6. pg_restore --create --exit-on-error: the database is created as in the dump, with its owner,
#      database-level privileges (REVOKE TEMPORARY of 0013), object owners and ACLs;
#   7. database owner/ACL, owner/ACL fingerprint, migrations, tables and roles = manifest;
#   8. the stored files: files.tar staged inside each directory, checked, renamed into place; then
#      EVERY ml_dataset_asset / import_job row of the restored database must resolve to its file(s)
#      with the sha256 of the row, otherwise the restore fails (and rolls back);
#   9. aegis_app password set from secrets/app_db_password (stdin only) and checked by a TCP login;
#  10. secrets/ml_fingerprint_key replaced by the key of the source stand (same owner and mode);
#  11. aegis-api, aegis-frontend, aegis-edge started in this order and healthy; API ready.
# Any failure in steps 4-11 rolls back: the restored files are removed, the restored database is
# dropped, the empty one renamed back, the previous key put back and the stopped containers started. Evidence (no secrets, no data):
# $AEGIS_BACKUP_ROOT/evidence/<backup>.restore-stand-<utc>.json. Next: install_cloud_demo.sh --verify.
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
# shellcheck source=deploy/cloud/backup-common.sh
source "$SCRIPT_DIR/backup-common.sh"
PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
STATE_DIR="${AEGIS_STATE_DIR:-/var/lib/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus/cloud}"
readonly APP_CONTAINERS=(aegis-api aegis-frontend aegis-edge)

BACKUP=""
CONFIRMED=0
KEY_FILE=""
while (( $# )); do
    case "$1" in
        --new-stand) CONFIRMED=1 ;;
        --ml-fingerprint-key) KEY_FILE="${2:-}"; shift ;;
        -*) echo "restore-stand: unknown option $1" >&2; exit 2 ;;
        *) [[ -z "$BACKUP" ]] || { echo "restore-stand: one backup directory only" >&2; exit 2; }; BACKUP="$1" ;;
    esac
    shift
done

STEP="start"
RESULT=FAIL
EVIDENCE=""
CHECKS=()
STOPPED=()
RENAMED=""
KEY_OLD=""
KEY_REPLACED=0
MOVED=""
QUARANTINE_ROOT="$STATE_DIR/ml-quarantine"
IMPORT_ROOT="$PROJECT_DIR/import"
ROLLED_BACK="no"
KEPT_DB=""
STAND_IMAGE=""

log() { echo "restore-stand: $*"; }
pass() { CHECKS+=("$1"); echo "PASS: $1"; }
fail() { echo "restore-stand: ERROR [$STEP]: $*" >&2; exit 1; }
valid_path() { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* && "$1" != */ ]]; }

stand_sql() {  # stand_sql <database>: SQL on stdin, as the database owner inside aegis-postgres
    docker exec -i aegis-postgres psql -X -q -At -v ON_ERROR_STOP=1 -U "$DB_OWNER" -d "$1"
}
container_health() { docker container inspect -f '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$1" 2>/dev/null || echo missing; }
wait_healthy() {
    local name="$1"
    for _ in $(seq 1 120); do
        [[ "$(container_health "$name")" == running/healthy ]] && return 0
        sleep 1
    done
    return 1
}
# A login as aegis_app with secrets/app_db_password over TCP (scram), the password on stdin only,
# into a mktemp pgpass file inside the container (as install_cloud_demo.sh does).
app_login_works() {
    local password
    password="$(cat "$PROJECT_DIR/secrets/app_db_password")"
    printf '127.0.0.1:5432:*:aegis_app:%s\n' "$password" | docker exec -i -e AEGIS_DB="$DB_NAME" aegis-postgres sh -c '
        umask 077; f="$(mktemp)"; cat > "$f"
        PGPASSFILE="$f" psql -X -q -At -w -h 127.0.0.1 -U aegis_app -d "$AEGIS_DB" -c "SELECT 1" >/dev/null 2>&1
        rc=$?; rm -f "$f"; exit "$rc"' >/dev/null 2>&1
}
api_ready() {
    docker exec aegis-api python -c 'import urllib.request as u; raise SystemExit(0 if u.urlopen("http://127.0.0.1:8000/api/v1/health/ready", timeout=5).status == 200 else 1)' >/dev/null 2>&1
}

write_evidence() {
    install -d -m 0700 "$BACKUP_ROOT/evidence" || return 1
    local tmp
    tmp="$(mktemp "$BACKUP_ROOT/evidence/.evidence.XXXXXX")" || return 1
    E_RESULT="$RESULT" E_STEP="$STEP" E_CHECKS="$(printf '%s\n' "${CHECKS[@]}")" E_NAME="$NAME" \
    E_ROLLED="$ROLLED_BACK" E_KEPT="$KEPT_DB" E_IMAGE="$STAND_IMAGE" E_KEY="$KEY_REPLACED" E_OBJECTS="${STORED_OBJECTS:-}" \
    python3 -I - "$BACKUP/manifest.json" "$tmp" <<'PY' || return 1
import json, os, sys
env = os.environ
try:
    m = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    m = {}
evidence = {
    "format": "aegis-cloud-restore-stand/1",
    "backup": env["E_NAME"],
    "result": env["E_RESULT"],
    "failed_step": None if env["E_RESULT"] == "PASS" else env["E_STEP"],
    "rolled_back": env["E_ROLLED"],
    "release_commit": m.get("release_commit"),
    "versions_at_backup": m.get("versions"),
    "migrations": (m.get("database") or {}).get("migrations"),
    "owner_acl_fingerprint": (m.get("database") or {}).get("owner_acl_fingerprint"),
    "backup_files_sha256": {k: v.get("sha256") for k, v in (m.get("files") or {}).items()},
    "stand_postgres_image_id": env["E_IMAGE"] or None,
    "empty_database_kept_as": env["E_KEPT"] or None,
    "ml_fingerprint_key_replaced": env["E_KEY"] == "1",
    "stored_objects_in_backup": int(env["E_OBJECTS"]) if env["E_OBJECTS"].isdigit() else None,
    "checks_passed": [c for c in env["E_CHECKS"].splitlines() if c],
}
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    json.dump(evidence, handle, indent=1, sort_keys=True)
    handle.write("\n")
PY
    chmod 0600 "$tmp" && mv -f "$tmp" "$EVIDENCE"
}

# remove_moved: the stored objects this run renamed into place (and only those: from its own list).
remove_moved() {
    local area key root
    [[ -n "$MOVED" && -f "$MOVED" ]] || return 0
    while IFS=$'\t' read -r area key; do
        [[ "$key" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$ ]] || return 1
        case "$area" in ml-quarantine) root="$QUARANTINE_ROOT" ;; import) root="$IMPORT_ROOT" ;; *) return 1 ;; esac
        rm -rf -- "${root:?}/$key" || return 1
    done < "$MOVED"
    rm -f -- "$MOVED"
    MOVED=""
}

rollback() {
    local ok=1 name
    remove_moved || ok=0
    if [[ -n "$RENAMED" ]]; then
        # Only when the empty database is still there under its kept name: the database now carrying
        # the stand name is the one this run created.
        if [[ "$(stand_sql postgres <<<"SELECT count(*) FROM pg_database WHERE datname = '$RENAMED'" 2>/dev/null)" == 1 ]]; then
            stand_sql postgres <<<"DROP DATABASE IF EXISTS \"$DB_NAME\" WITH (FORCE)" >/dev/null 2>&1 || ok=0
            stand_sql postgres <<<"ALTER DATABASE \"$RENAMED\" RENAME TO \"$DB_NAME\"" >/dev/null 2>&1 || ok=0
        else
            ok=0
        fi
        if (( ok )); then RENAMED=""; KEPT_DB=""; fi
    fi
    if (( KEY_REPLACED )); then
        local target="$PROJECT_DIR/secrets/ml_fingerprint_key" tmp
        if tmp="$(mktemp "$PROJECT_DIR/secrets/.restore.XXXXXX")" && printf '%s\n' "$KEY_OLD" > "$tmp" \
           && chown --reference="$target" "$tmp" && chmod --reference="$target" "$tmp" && mv -f "$tmp" "$target"; then
            KEY_REPLACED=0
MOVED=""
QUARANTINE_ROOT="$STATE_DIR/ml-quarantine"
IMPORT_ROOT="$PROJECT_DIR/import"
        else
            ok=0
        fi
    fi
    for name in "${STOPPED[@]}"; do
        docker start "$name" >/dev/null 2>&1 && wait_healthy "$name" || ok=0
    done
    if (( ok )); then
        ROLLED_BACK="yes"
        echo "restore-stand: rolled back: the stored files, the empty stand database, its key and its containers are as before" >&2
    else
        ROLLED_BACK="incomplete"
        echo "restore-stand: CRITICAL: the rollback did not complete. Check by hand:" >&2
        echo "  docker exec -i aegis-postgres psql -U $DB_OWNER -d postgres -c 'SELECT datname FROM pg_database'" >&2
        [[ -z "$RENAMED" ]] || echo "  the empty database is kept as $RENAMED (ALTER DATABASE \"$RENAMED\" RENAME TO \"$DB_NAME\" after dropping a partial $DB_NAME)" >&2
        echo "  docker start ${STOPPED[*]:-aegis-api aegis-frontend aegis-edge}" >&2
    fi
}

cleanup() {
    local code=$?
    trap - EXIT
    if (( code != 0 )); then
        RESULT=FAIL
        if [[ -n "$RENAMED" || -n "$MOVED" || "$KEY_REPLACED" == 1 || ${#STOPPED[@]} -gt 0 ]]; then rollback; fi
    fi
    KEY_OLD=""
    if [[ -n "$EVIDENCE" ]]; then
        if write_evidence; then log "evidence $EVIDENCE ($RESULT)"; else echo "restore-stand: WARNING: evidence not written" >&2; fi
    fi
    exit "$code"
}
trap cleanup EXIT

# ------------------------------------------------------------------ 1. backup and stand identity (read-only)
STEP="arguments"
for name in PROJECT_DIR STATE_DIR BACKUP_ROOT; do valid_path "${!name}" || fail "$name is not a plain absolute path"; done
[[ -n "$BACKUP" ]] || fail "usage: $0 /path/to/aegis_cloud_<utc>_<commit12> --new-stand --ml-fingerprint-key FILE"
(( CONFIRMED )) || fail "--new-stand is required: this replaces the (empty) database of a newly installed stand"
BACKUP="$(readlink -f "$BACKUP")"
valid_path "$BACKUP" || fail "the backup path is not a plain absolute path"
NAME="$(basename "$BACKUP")"
[[ "$NAME" =~ ^aegis_cloud_[0-9]{8}T[0-9]{6}Z_[0-9a-f]{12}$ ]] || fail "not a backup directory name: $NAME"
EVIDENCE="$BACKUP_ROOT/evidence/$NAME.restore-stand-$(date -u +%Y%m%dT%H%M%SZ).json"
[[ "$(id -u)" == 0 ]] || fail "run as root"
# The ML fingerprint key of the source stand is not in the backup and is always required: the
# restored rows hold HMAC fingerprints made with it, and the stand's own new key would not match.
[[ -n "$KEY_FILE" ]] || fail "--ml-fingerprint-key FILE is required: the ml_fingerprint_key of the source stand (kept apart from the backup)"
[[ -f "$KEY_FILE" && ! -L "$KEY_FILE" ]] || fail "--ml-fingerprint-key must name a regular file"
grep -qxE '[0-9a-f]{64}' "$KEY_FILE" && [[ "$(wc -l < "$KEY_FILE")" -le 1 ]] || fail "--ml-fingerprint-key: unexpected format (64 hex characters expected)"

STEP="integrity"
backup_integrity "$BACKUP"
[[ "$(python3 -I "$BACKUP_FILES_PY" key-check "$KEY_FILE")" == "$KEY_CHECK" ]] \
    || fail "--ml-fingerprint-key is not the ml_fingerprint_key of the source stand (its check value differs from the manifest)"
pass "--ml-fingerprint-key is the key of the source stand (check value = manifest)"
STEP="stand"
[[ -d "$PROJECT_DIR/.git" ]] || fail "$PROJECT_DIR is not a cloud installation"
COMMIT="$(git -C "$PROJECT_DIR" rev-parse HEAD)"
[[ "$COMMIT" == "$RELEASE_COMMIT" ]] || fail "the stand runs $COMMIT, the backup was made on $RELEASE_COMMIT: install exactly that commit first"
[[ "$(sed -n 's/^completed=//p' "$STATE_DIR/cloud-install/state" 2>/dev/null | tail -1)" == "$COMMIT" ]] \
    || fail "the installation of $COMMIT is not complete (run install_cloud_demo.sh first)"
env_value() { sed -n "s/^$1=//p" "$PROJECT_DIR/.env" | tail -1; }
[[ "$(env_value POSTGRES_DB)" == "$DB_NAME" && "$(env_value POSTGRES_USER)" == "$DB_OWNER" ]] \
    || fail ".env must name POSTGRES_DB=$DB_NAME and POSTGRES_USER=$DB_OWNER as in the backup"
[[ "$(container_health aegis-postgres)" == running/healthy ]] || fail "aegis-postgres is not healthy"
STAND_IMAGE="$(docker container inspect -f '{{.Image}}' aegis-postgres)"
[[ "$STAND_IMAGE" == "$IMAGE_ID" ]] \
    || fail "the stand runs PostgreSQL image $STAND_IMAGE, the backup was made with $IMAGE_ID; install with that image (README §10.5: docker pull ${IMAGE_REF:-<digest>} and tag it postgres:17-alpine before install_cloud_demo.sh)"
pass "release $COMMIT, database $DB_NAME owned by $DB_OWNER and PostgreSQL image $IMAGE_ID = backup"
for dir in "$QUARANTINE_ROOT" "$IMPORT_ROOT"; do
    [[ -d "$dir" && ! -L "$dir" ]] || fail "$dir is missing or a symbolic link"
    [[ -z "$(find "$dir" -mindepth 1 -maxdepth 1 -print -quit)" ]] || fail "$dir is not empty: not a new stand, nothing was changed"
done
pass "quarantine and import directories of the stand are empty"

# ------------------------------------------------------------------ 2. trial restore first (temporary server)
STEP="trial restore"
AEGIS_BACKUP_ROOT="$BACKUP_ROOT" bash "$SCRIPT_DIR/restore-verify.sh" "$BACKUP" | sed 's/^/  /' \
    || fail "restore-verify.sh did not pass: the backup is not restored onto the stand"
pass "restore-verify.sh: RESTORE VERIFY: PASS in a temporary PostgreSQL 17"

# ------------------------------------------------------------------ 3. the stand is new and empty (read-only)
STEP="empty stand"
[[ "$(stand_sql postgres <<<"SELECT string_agg(datname, ',' ORDER BY datname COLLATE \"C\") FROM pg_database WHERE NOT datistemplate")" \
   == "$(printf '%s\n' "$DB_NAME" postgres | LC_ALL=C sort | paste -sd,)" ]] \
    || fail "the cluster has databases other than postgres and $DB_NAME: not a new stand"
[[ "$(stand_sql "$DB_NAME" <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")" == "$EXPECTED_REGISTRY" ]] \
    || fail "the stand database is not at migrations 0001-0018"
ROWS="$(stand_sql "$DB_NAME" <<<"SELECT coalesce(sum((xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM public.%I', table_name), false, true, '')))[1]::text::bigint), 0) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND table_name NOT IN ('schema_migrations', 'ml_external_training_switch')")"
[[ "$ROWS" == 0 ]] || fail "the stand database holds $ROWS rows: it is not empty, nothing was changed"
[[ "$(stand_sql postgres <<<"$ROLE_SUMMARY_SQL")" == "$ROLES" ]] \
    || fail "the roles of the stand differ from the roles in the backup; roles.sql is never applied over existing roles: nothing was changed"
[[ "$(stand_sql postgres <<<"$MEMBERSHIP_SQL")" == "$MEMBERSHIPS" ]] \
    || fail "the role memberships of the stand differ from the backup: nothing was changed"
pass "new stand: databases postgres and $DB_NAME only, migrations 0001-0018, no data rows; roles and memberships = backup"

# ------------------------------------------------------------------ 4. stop the application (PostgreSQL keeps running)
STEP="stop application"
for name in aegis-edge aegis-frontend aegis-api; do
    if [[ "$(container_health "$name")" == running/* ]]; then
        STOPPED=("$name" "${STOPPED[@]}")
        docker stop -t 30 "$name" >/dev/null || fail "could not stop $name"
    fi
done
[[ "$(stand_sql postgres <<<"SELECT count(*) FROM pg_stat_activity WHERE datname = '$DB_NAME' AND pid <> pg_backend_pid()")" == 0 ]] \
    || fail "other sessions are connected to $DB_NAME"
pass "stopped: ${STOPPED[*]:-none was running}; no session on $DB_NAME"

# ------------------------------------------------------------------ 5. keep the empty database under another name
STEP="rename empty database"
KEPT="${DB_NAME}_preinstall_$(date -u +%Y%m%dt%H%M%Sz)"
stand_sql postgres <<<"ALTER DATABASE \"$DB_NAME\" RENAME TO \"$KEPT\"" >/dev/null || fail "could not rename $DB_NAME"
RENAMED="$KEPT"
KEPT_DB="$KEPT"
pass "empty database kept as $KEPT (not dropped)"

# ------------------------------------------------------------------ 6. restore with owners and ACLs
STEP="restore"
docker exec -i aegis-postgres pg_restore --create --exit-on-error --no-tablespaces -U "$DB_OWNER" -d postgres \
    < "$BACKUP/aegis_nexus.dump" >/dev/null || fail "pg_restore --create failed"
pass "pg_restore --create --exit-on-error: $DB_NAME with owners and ACLs"

# ------------------------------------------------------------------ 7. compare with the backup
STEP="compare"
[[ "$(stand_sql postgres <<<"$(database_acl_sql "$DB_NAME")")" == "$DB_OWNER|$DB_ACL" ]] \
    || fail "database owner or database-level privileges differ from the backup"
[[ "$(fingerprint_sql "$REPO_DIR" | stand_sql "$DB_NAME")" == "$FINGERPRINT" ]] || fail "owners/ACLs differ from the backup"
[[ "$(stand_sql "$DB_NAME" <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")" == "$EXPECTED_REGISTRY" ]] \
    || fail "schema_migrations is not 0001-0018"
[[ "$(stand_sql "$DB_NAME" <<<"SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")" == "$TABLES" ]] \
    || fail "public table count differs from the backup"
[[ "$(stand_sql postgres <<<"$ROLE_SUMMARY_SQL")" == "$ROLES" ]] || fail "roles changed during the restore"
pass "database owner and privileges, owner/ACL fingerprint (${FINGERPRINT#*|} entries), migrations 0001-0018, $TABLES tables, roles = backup"

# ------------------------------------------------------------------ 8. the stored files the rows refer to
STEP="stored files"
MOVED="$(mktemp /var/tmp/aegis-restore-stand-moved.XXXXXX)"
python3 -I "$BACKUP_FILES_PY" unpack "$BACKUP/files.tar" "$BACKUP/manifest.json" "$QUARANTINE_ROOT" "$IMPORT_ROOT" "$MOVED" >/dev/null \
    || fail "the stored files could not be restored"
stand_sql "$DB_NAME" <<<"$STORAGE_REFS_SQL" > "$MOVED.refs" || fail "cannot list the stored-file references"
CHECKED="$(python3 -I "$BACKUP_FILES_PY" check "$MOVED.refs" "$QUARANTINE_ROOT" "$IMPORT_ROOT")" \
    || { rm -f -- "$MOVED.refs"; fail "the restored database refers to files that are missing or differ"; }
rm -f -- "$MOVED.refs"
pass "stored files: $CHECKED"

# ------------------------------------------------------------------ 9. aegis_app password from its own secret
STEP="aegis_app password"
password="$(cat "$PROJECT_DIR/secrets/app_db_password")"
[[ "$password" =~ ^[0-9a-f]{64}$ ]] || fail "secrets/app_db_password has an unexpected format"
# On stdin only; psql runs quietly and does not echo the statement.
printf "ALTER ROLE aegis_app PASSWORD '%s';\n" "$password" | stand_sql postgres >/dev/null || fail "could not set the aegis_app password"
unset password
app_login_works || fail "aegis_app cannot log in to $DB_NAME with secrets/app_db_password"
pass "aegis_app password set from secrets/app_db_password (stdin) and verified by a TCP login to $DB_NAME"

# ------------------------------------------------------------------ 10. the ML fingerprint key of the source stand
STEP="ml_fingerprint_key"
target="$PROJECT_DIR/secrets/ml_fingerprint_key"
[[ -f "$target" && ! -L "$target" ]] || fail "secrets/ml_fingerprint_key is missing on the stand"
KEY_OLD="$(cat "$target")"
tmp="$(mktemp "$PROJECT_DIR/secrets/.restore.XXXXXX")"
if ! { cat "$KEY_FILE" > "$tmp" && chown --reference="$target" "$tmp" && chmod --reference="$target" "$tmp"; }; then
    rm -f -- "$tmp"; fail "could not prepare the new secrets/ml_fingerprint_key"
fi
KEY_REPLACED=1
mv -f "$tmp" "$target" || fail "could not replace secrets/ml_fingerprint_key"
pass "secrets/ml_fingerprint_key replaced by the key of the source stand (owner and mode kept)"

# ------------------------------------------------------------------ 11. start the application
STEP="start application"
for name in "${APP_CONTAINERS[@]}"; do
    [[ " ${STOPPED[*]} " == *" $name "* ]] || continue
    docker start "$name" >/dev/null || fail "could not start $name"
    wait_healthy "$name" || fail "$name did not become healthy"
    if [[ "$name" == aegis-api ]]; then api_ready || fail "API /api/v1/health/ready is not 200"; fi
done
STOPPED=()
pass "started and healthy: aegis-api (ready), aegis-frontend, aegis-edge"

STEP="done"
RESULT=PASS
KEY_OLD=""
rm -f -- "$MOVED"
MOVED=""
log "RESTORE STAND: PASS ($NAME into $DB_NAME; the empty database is kept as $RENAMED)"
log "next: bash $PROJECT_DIR/install_cloud_demo.sh --verify; drop $RENAMED by hand once satisfied"
RENAMED=""
