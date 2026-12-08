#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — backup of the PostgreSQL 17 database WITH owners and privileges.
#
#   sudo bash /opt/aegis-nexus/deploy/cloud/backup.sh
#
# Format (README_DEPLOY_CLOUD_DEMO.md §10): one directory per backup,
#   $AEGIS_BACKUP_ROOT/aegis_cloud_<utc>_<commit12>/            0700
#     aegis_nexus.dump   pg_dump --format=custom, owners and ACLs kept (no --no-owner/--no-acl)  0600
#     roles.sql          pg_dumpall --roles-only --no-role-passwords (cluster roles, NO password hashes)  0600
#     files.tar          the files rows refer to: <state>/ml-quarantine/<storage_key> of every
#                        ml_dataset_asset and <project>/import/<stored_object_ref>/ of every
#                        import_job, each checked against the sha256 in its row (deploy/cloud/backup_files.py)  0600
#     manifest.json      release metadata and the storage inventory, no secrets, no table data  0600
#     SHA256SUMS         sha256 of the four files above  0600
#
# Atomic: everything is written into $AEGIS_BACKUP_ROOT/.incomplete-XXXXXXXX, checked (pg_restore
# --list, owners/ACL markers, roles without passwords, sha256sum -c) and only then renamed to its
# final name with one rename(2). A failed run removes its .incomplete directory; nothing that looks
# like a finished backup is ever left behind. The live database is only read: pg_dump, pg_dumpall
# and SELECT/SHOW statements. One secret is read, by python and never on a command line:
# secrets/ml_fingerprint_key, to record HMAC-SHA256(key, fixed label) as ml_fingerprint_key_check,
# which lets restore-stand.sh prove that the key given for a recovery is the one of this stand.
# A row that refers to a missing or changed file stops the backup: no copy is made.
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
STATE_DIR="${AEGIS_STATE_DIR:-/var/lib/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus/cloud}"
MARGIN_MIB="${AEGIS_BACKUP_MARGIN_MIB:-512}"
readonly FORMAT="aegis-cloud-backup/1"
# shellcheck source=deploy/cloud/backup-common.sh
source "$SCRIPT_DIR/backup-common.sh"
readonly CONTAINERS=(aegis-postgres aegis-api aegis-frontend aegis-edge)
WORK=""
WORK_ID=""

log() { echo "backup: $*"; }
fail() { echo "backup: ERROR: $*" >&2; exit 1; }

cleanup() {
    local code=$?
    trap - EXIT
    # Remove only the .incomplete directory this run created (pattern, type and inode checked).
    if [[ -n "$WORK" && "$WORK" == "$BACKUP_ROOT"/.incomplete-* && -d "$WORK" && ! -L "$WORK" \
          && "$(stat -c '%d:%i' "$WORK")" == "$WORK_ID" ]]; then
        rm -rf -- "$WORK"
        echo "backup: removed the incomplete directory (no backup was produced)" >&2
    fi
    exit "$code"
}
trap cleanup EXIT

valid_path() { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* && "$1" != */ ]]; }
for name in PROJECT_DIR STATE_DIR BACKUP_ROOT; do valid_path "${!name}" || fail "$name is not a plain absolute path"; done
[[ "$MARGIN_MIB" =~ ^[0-9]{1,7}$ ]] || fail "AEGIS_BACKUP_MARGIN_MIB must be a number"

# ------------------------------------------------------------------ preconditions (read-only)
[[ "$(id -u)" == 0 ]] || fail "run as root"
[[ -d "$PROJECT_DIR/.git" ]] || fail "$PROJECT_DIR is not the cloud installation"
COMMIT="$(git -C "$PROJECT_DIR" rev-parse HEAD)"
[[ "$COMMIT" =~ ^[0-9a-f]{40}$ ]] || fail "cannot read the installed commit"
[[ "$(sed -n 's/^completed=//p' "$STATE_DIR/cloud-install/state" 2>/dev/null | tail -1)" == "$COMMIT" ]] \
    || fail "the cloud installation of $COMMIT is not complete (run install_cloud_demo.sh first)"
env_value() { sed -n "s/^$1=//p" "$PROJECT_DIR/.env" | tail -1; }
DB_NAME="$(env_value POSTGRES_DB)"
DB_OWNER="$(env_value POSTGRES_USER)"
[[ "$DB_NAME" =~ ^[a-z_][a-z0-9_]{0,62}$ && "$DB_OWNER" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] \
    || fail ".env must name POSTGRES_DB and POSTGRES_USER as plain identifiers"
for name in aegis-postgres aegis-api; do
    [[ "$(docker container inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$name" 2>/dev/null || true)" == healthy ]] \
        || fail "$name is not healthy"
done

# SQL on stdin, as the database owner inside the running container: read-only statements only.
live_sql() {
    docker exec -i aegis-postgres sh -c 'exec psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
}
REGISTRY="$(live_sql <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
[[ "$REGISTRY" == "$EXPECTED_REGISTRY" ]] || fail "schema_migrations is '$REGISTRY', expected 0001-0018"
FINGERPRINT="$(fingerprint_sql "$REPO_DIR" | live_sql)"
[[ "$FINGERPRINT" =~ ^[0-9a-f]{32}\|[0-9]+$ ]] || fail "cannot compute the owner/ACL fingerprint"
SERVER_VERSION="$(live_sql <<<"SHOW server_version")"
[[ "$SERVER_VERSION" == 17.* ]] || fail "PostgreSQL $SERVER_VERSION is not 17"
TABLES="$(live_sql <<<"SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
PREP_JOBS="$(live_sql <<<"SELECT count(*) FROM ml_training_prep_job")"
DB_BYTES="$(live_sql <<<"SELECT pg_database_size(current_database())")"
ROLES="$(live_sql <<<"$ROLE_SUMMARY_SQL")"
MEMBERSHIPS="$(live_sql <<<"$MEMBERSHIP_SQL")"
# Database-level privileges (e.g. the REVOKE TEMPORARY of 0013): restored by pg_restore --create.
DB_ACL="$(live_sql <<<"$(database_acl_sql "$DB_NAME")")"
[[ "$DB_ACL" == "$DB_OWNER|"* ]] || fail "cannot read the database owner and privileges"
DB_ACL="${DB_ACL#*|}"
[[ "$DB_ACL" =~ ^[A-Za-z0-9_=/,\"*]*$ ]] || fail "unexpected database ACL"
FILES_BYTES="$(live_sql <<<"SELECT (SELECT coalesce(sum(byte_size), 0) FROM ml_dataset_asset) + (SELECT coalesce(sum(size_bytes), 0) FROM import_job)")"
for value in "$TABLES" "$PREP_JOBS" "$DB_BYTES" "$FILES_BYTES"; do [[ "$value" =~ ^[0-9]+$ ]] || fail "unexpected database metadata"; done
QUARANTINE_ROOT="$STATE_DIR/ml-quarantine"
IMPORT_ROOT="$PROJECT_DIR/import"
for dir in "$QUARANTINE_ROOT" "$IMPORT_ROOT"; do [[ -d "$dir" && ! -L "$dir" ]] || fail "$dir is missing or a symbolic link"; done
KEY_CHECK="$(python3 -I "$BACKUP_FILES_PY" key-check "$PROJECT_DIR/secrets/ml_fingerprint_key")" \
    || fail "cannot read secrets/ml_fingerprint_key"

# Free space: two copies of the database, the stored files and a margin must fit.
existing() { local p="$1"; while [[ ! -e "$p" ]]; do p="$(dirname "$p")"; done; echo "$p"; }
FREE_KIB="$(df -Pk "$(existing "$BACKUP_ROOT")" | awk 'NR == 2 { print $4 }')"
NEED_KIB=$(( DB_BYTES * 2 / 1024 + FILES_BYTES / 1024 + MARGIN_MIB * 1024 ))
(( FREE_KIB >= NEED_KIB )) || fail "not enough space under $BACKUP_ROOT: $(( FREE_KIB / 1024 )) MiB free, $(( NEED_KIB / 1024 )) MiB needed"

# ------------------------------------------------------------------ dump into .incomplete
install -d -m 0700 "$BACKUP_ROOT"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
NAME="aegis_cloud_${STAMP}_${COMMIT:0:12}"
[[ ! -e "$BACKUP_ROOT/$NAME" ]] || fail "$BACKUP_ROOT/$NAME already exists"
WORK="$(mktemp -d "$BACKUP_ROOT/.incomplete-XXXXXXXX")"
WORK_ID="$(stat -c '%d:%i' "$WORK")"

docker exec aegis-postgres sh -c 'exec pg_dump --format=custom --no-password -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    > "$WORK/aegis_nexus.dump" || fail "pg_dump failed"
docker exec aegis-postgres sh -c 'exec pg_dumpall --roles-only --no-role-passwords --no-password -U "$POSTGRES_USER"' \
    > "$WORK/roles.sql" || fail "pg_dumpall --roles-only failed"

# The dump must be readable and carry owners and privileges (pg_restore --list reads stdin only).
LISTING="$(docker exec -i aegis-postgres pg_restore --list < "$WORK/aegis_nexus.dump")" || fail "pg_restore cannot read the dump (damaged)"
ACL_ENTRIES="$(grep -cE '^[0-9]+; [0-9]+ [0-9]+ ACL ' <<<"$LISTING" || true)"
OWNED="$(grep -cE '^[0-9]+; [0-9]+ [0-9]+ FUNCTION public ml_(prep_job|train_job|feature_mapping_revoke)[a-z_]*\(.*\) aegis_function_owner$' <<<"$LISTING" || true)"
(( ACL_ENTRIES > 0 )) || fail "the dump has no ACL entries"
[[ "$OWNED" == 17 ]] || fail "the dump lists $OWNED of 17 functions owned by aegis_function_owner (0014: 10, 0017: +7; the two functions of 0018 are not SECURITY DEFINER and are not counted)"
for role in aegis_app aegis_worker aegis_function_owner "$DB_OWNER"; do
    grep -qx "CREATE ROLE $role;" "$WORK/roles.sql" || fail "roles.sql does not create $role"
done
if grep -qiE "PASSWORD '|SCRAM-SHA-256\\$|md5[0-9a-f]{32}" "$WORK/roles.sql"; then
    fail "roles.sql contains password material (expected --no-role-passwords)"
fi

# ------------------------------------------------------------------ the files the rows refer to
# Read after pg_dump: the application writes a file before inserting its row and never deletes it,
# so every row of the dump is covered (later rows only add files to the archive).
live_sql <<<"$STORAGE_REFS_SQL" > "$WORK/.refs" || fail "cannot list the stored files"
python3 -I "$BACKUP_FILES_PY" collect "$WORK/.refs" "$QUARANTINE_ROOT" "$IMPORT_ROOT" "$WORK/files.tar" "$WORK/.inventory" \
    > "$WORK/.collect" || fail "stored files: see above"
STORED="$(cat "$WORK/.collect")"

# ------------------------------------------------------------------ manifest (no secrets, no data)
inspect() {
    local out
    if out="$(docker container inspect -f "$2" "$1" 2>/dev/null)" && [[ "$out" != *$'\n'* ]]; then echo "$out"; else echo "-|-|missing||-"; fi
}
CONTAINER_LINES=""
for name in "${CONTAINERS[@]}"; do
    CONTAINER_LINES+="$name|$(inspect "$name" '{{.Config.Image}}|{{.Image}}|{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|{{.RestartCount}}')"$'\n'
done
# Registry digest(s) of the PostgreSQL image: another host can pull exactly this image by digest.
PG_DIGESTS="$(docker image inspect -f '{{join .RepoDigests ","}}' "$(docker container inspect -f '{{.Image}}' aegis-postgres)")"
API_VERSION="$(docker exec aegis-api python -c 'import json, urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5))["version"])')"
OPENAPI="$(docker exec aegis-api python -c 'import hashlib, json, urllib.request as u; print(hashlib.sha256(json.dumps(json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json", timeout=5)), sort_keys=True).encode()).hexdigest())')"
[[ "$OPENAPI" =~ ^[0-9a-f]{64}$ ]] || fail "cannot read the OpenAPI digest"

# Values travel as environment variables of this one process (never inlined into code).
M_FORMAT="$FORMAT" M_NAME="$NAME" M_STAMP="$STAMP" M_COMMIT="$COMMIT" M_API="$API_VERSION" \
M_SERVER="$SERVER_VERSION" M_CONTAINERS="$CONTAINER_LINES" M_OPENAPI="$OPENAPI" M_DB="$DB_NAME" \
M_OWNER="$DB_OWNER" M_BYTES="$DB_BYTES" M_TABLES="$TABLES" M_PREP="$PREP_JOBS" M_REGISTRY="$REGISTRY" \
M_FINGERPRINT="$FINGERPRINT" M_ROLES="$ROLES" M_MEMBERSHIPS="$MEMBERSHIPS" M_ACL="$ACL_ENTRIES" M_DB_ACL="$DB_ACL" M_PG_DIGESTS="$PG_DIGESTS" M_KEY_CHECK="$KEY_CHECK" \
python3 -I - "$WORK" <<'PY'
import hashlib, json, os, sys
work, env = sys.argv[1], os.environ
def digest(name):
    value = hashlib.sha256()
    with open(os.path.join(work, name), "rb") as handle:
        while chunk := handle.read(1 << 20):
            value.update(chunk)
    return value.hexdigest()
containers = {}
for line in env["M_CONTAINERS"].splitlines():
    name, image, image_id, status, health, restarts = line.split("|")
    containers[name] = {"image": image, "image_id": image_id, "status": status, "health": health or None,
                        "restarts": int(restarts) if restarts.isdigit() else None}
containers["aegis-postgres"]["repo_digests"] = [d for d in env["M_PG_DIGESTS"].split(",") if d]
manifest = {
    "format": env["M_FORMAT"],
    "name": env["M_NAME"],
    "created_utc": env["M_STAMP"],
    "release_commit": env["M_COMMIT"],
    "versions": {"api": env["M_API"], "postgres_server": env["M_SERVER"]},
    "containers": containers,
    "openapi_sha256": env["M_OPENAPI"],
    "database": {"name": env["M_DB"], "owner": env["M_OWNER"], "size_bytes": int(env["M_BYTES"]),
                 "public_tables": int(env["M_TABLES"]), "prep_jobs": int(env["M_PREP"]),
                 "migrations": env["M_REGISTRY"], "owner_acl_fingerprint": env["M_FINGERPRINT"],
                 "acl": env["M_DB_ACL"]},
    "roles": env["M_ROLES"].split(";"),
    "memberships": [m for m in env["M_MEMBERSHIPS"].split(";") if m],
    "files": {name: {"sha256": digest(name), "bytes": os.path.getsize(os.path.join(work, name))}
              for name in ("aegis_nexus.dump", "roles.sql", "files.tar")},
    "storage": json.load(open(os.path.join(work, ".inventory"), encoding="utf-8")),
    "ml_fingerprint_key_check": env["M_KEY_CHECK"],
    "dump": {"format": "pg_dump custom", "owners": True, "acl": True, "acl_entries": int(env["M_ACL"]),
             "role_passwords": False},
}
with open(os.path.join(work, "manifest.json"), "w", encoding="utf-8") as handle:
    json.dump(manifest, handle, indent=1, sort_keys=True)
    handle.write("\n")
PY

rm -f -- "$WORK/.refs" "$WORK/.inventory" "$WORK/.collect"
( cd "$WORK" && sha256sum aegis_nexus.dump roles.sql files.tar manifest.json > SHA256SUMS && sha256sum --check --strict --quiet SHA256SUMS ) \
    || fail "sha256 verification of the new backup failed"
python3 -I "$BACKUP_FILES_PY" verify "$WORK/files.tar" "$WORK/manifest.json" || fail "files.tar does not match its inventory"
chmod 0600 "$WORK"/*
chmod 0700 "$WORK"

# ------------------------------------------------------------------ publish with one rename
mv -T "$WORK" "$BACKUP_ROOT/$NAME" || fail "could not rename the backup into place"
WORK=""
log "OK $BACKUP_ROOT/$NAME"
log "dump sha256 $(sed -n 's/  aegis_nexus.dump$//p' "$BACKUP_ROOT/$NAME/SHA256SUMS"), $(stat -c %s "$BACKUP_ROOT/$NAME/aegis_nexus.dump") bytes; $ACL_ENTRIES ACL entries; migrations 0001-0018"
log "stored files: $STORED"
log "next: bash $SCRIPT_DIR/restore-verify.sh $BACKUP_ROOT/$NAME"
