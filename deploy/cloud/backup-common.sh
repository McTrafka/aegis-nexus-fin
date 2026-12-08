# shellcheck shell=bash
# shellcheck disable=SC2034  # the variables are read by the scripts that source this file
# AEGIS NEXUS cloud demo — checks shared by restore-verify.sh and restore-stand.sh (sourced, not run).
# The caller defines fail() and pass(). Nothing here changes any state.

readonly EXPECTED_REGISTRY="0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014,0015,0016,0017,0018"

BACKUP_FILES_PY="$(dirname "${BASH_SOURCE[0]}")/backup_files.py"
# Files referenced by rows: quarantined datasets and import packages (deploy/cloud/backup_files.py).
readonly STORAGE_REFS_SQL="SELECT kind || E'\t' || key || E'\t' || digest || E'\t' || size FROM (SELECT 'asset' AS kind, storage_key AS key, sha256::text AS digest, byte_size AS size FROM ml_dataset_asset UNION ALL SELECT 'import', stored_object_ref, content_sha256, size_bytes FROM import_job) r ORDER BY kind, key"

# backup_integrity <dir>: exactly five files, SHA256SUMS, manifest format, the file checksums
# recorded in it and files.tar against the storage inventory. Sets DB_NAME DB_OWNER DB_ACL
# FINGERPRINT REGISTRY TABLES PREP_JOBS ROLES MEMBERSHIPS IMAGE_ID IMAGE_REF RELEASE_COMMIT KEY_CHECK
# STORED_OBJECTS.
backup_integrity() {
    local dir="$1" values
    [[ -d "$dir" && ! -L "$dir" ]] || fail "$dir is not a directory"
    [[ "$(cd "$dir" && find . -mindepth 1 -printf '%P\n' | LC_ALL=C sort | xargs)" == "SHA256SUMS aegis_nexus.dump files.tar manifest.json roles.sql" ]] \
        || fail "$dir must contain exactly aegis_nexus.dump, roles.sql, files.tar, manifest.json and SHA256SUMS"
    [[ "$(awk '{ print $2 }' "$dir/SHA256SUMS" | LC_ALL=C sort | xargs)" == "aegis_nexus.dump files.tar manifest.json roles.sql" ]] \
        || fail "SHA256SUMS must list exactly aegis_nexus.dump, roles.sql, files.tar and manifest.json"
    ( cd "$dir" && sha256sum --check --strict --quiet SHA256SUMS ) || fail "sha256 mismatch: the backup is damaged or was changed"
    pass "SHA256SUMS: aegis_nexus.dump, roles.sql, files.tar, manifest.json"
    values="$(python3 -I - "$dir" <<'PY'
import hashlib, json, os, re, sys
backup = sys.argv[1]
m = json.load(open(os.path.join(backup, "manifest.json"), encoding="utf-8"))
assert m["format"] == "aegis-cloud-backup/1", "format"
assert m["name"] == os.path.basename(backup), "name"
for name in ("aegis_nexus.dump", "roles.sql", "files.tar"):
    data = open(os.path.join(backup, name), "rb").read()
    assert hashlib.sha256(data).hexdigest() == m["files"][name]["sha256"], name
db = m["database"]
for key, pattern in (("name", r"[a-z_][a-z0-9_]{0,62}"), ("owner", r"[a-z_][a-z0-9_]{0,62}"),
                     ("owner_acl_fingerprint", r"[0-9a-f]{32}\|[0-9]+"), ("acl", r"[A-Za-z0-9_=/,\"*]*")):
    assert re.fullmatch(pattern, db[key]), key
assert re.fullmatch(r"[0-9a-f]{40}", m["release_commit"]), "commit"
assert re.fullmatch(r"[0-9a-f]{64}", m["ml_fingerprint_key_check"]), "key check"
storage = m["storage"]
objects = len(storage["ml_quarantine"]) + len(storage["import"])
pg = m["containers"]["aegis-postgres"]
assert re.fullmatch(r"sha256:[0-9a-f]{64}", pg["image_id"]), "image"
refs = [r for r in pg.get("repo_digests", []) if re.fullmatch(r"[a-z0-9./_-]+@sha256:[0-9a-f]{64}", r)]
print("\x1f".join([db["name"], db["owner"], db["acl"] or "-", db["owner_acl_fingerprint"], db["migrations"],
                   str(int(db["public_tables"])), str(int(db["prep_jobs"])), ";".join(m["roles"]),
                   ";".join(m["memberships"]) or "-", pg["image_id"], refs[0] if refs else "-", m["release_commit"],
                   m["ml_fingerprint_key_check"], str(objects)]))
PY
)" || fail "manifest.json does not match the backup files or the format"
    IFS=$'\x1f' read -r DB_NAME DB_OWNER DB_ACL FINGERPRINT REGISTRY TABLES PREP_JOBS ROLES MEMBERSHIPS IMAGE_ID IMAGE_REF RELEASE_COMMIT KEY_CHECK STORED_OBJECTS <<<"$values"
    [[ "$DB_ACL" == - ]] && DB_ACL=""
    [[ "$MEMBERSHIPS" == - ]] && MEMBERSHIPS=""
    [[ "$IMAGE_REF" == - ]] && IMAGE_REF=""
    [[ "$REGISTRY" == "$EXPECTED_REGISTRY" ]] || fail "the manifest records migrations '$REGISTRY', expected 0001-0018"
    pass "manifest.json: format, file checksums, migrations 0001-0018"
    python3 -I "$BACKUP_FILES_PY" verify "$dir/files.tar" "$dir/manifest.json" \
        || fail "files.tar does not match the storage inventory of the manifest"
    pass "files.tar = storage inventory ($STORED_OBJECTS stored object(s), sha256 recomputed)"
}

# postgres_image_present: the PostgreSQL image recorded at backup time must be on this host,
# by image ID. Never pulls anything; the refusal says how to get exactly that image.
postgres_image_present() {
    if docker image inspect "$IMAGE_ID" >/dev/null 2>&1; then
        pass "PostgreSQL image $IMAGE_ID of the backup is on this host"
        return 0
    fi
    if [[ -n "$IMAGE_REF" ]]; then
        fail "the PostgreSQL image $IMAGE_ID of the backup is not on this host; get exactly this image with: docker pull $IMAGE_REF (then docker image inspect -f '{{.Id}}' $IMAGE_REF must print $IMAGE_ID)"
    fi
    fail "the PostgreSQL image $IMAGE_ID of the backup is not on this host and the backup records no registry digest; copy it from the source host (docker save $IMAGE_ID | docker load) or restore on a host that has it"
}

# database_acl_sql <db>: owner and database-level privileges, the ACL items sorted (the order of
# datacl after pg_restore --create is not the order of the source).
database_acl_sql() {
    echo "SELECT pg_get_userbyid(d.datdba) || '|' || coalesce((SELECT string_agg(a::text, ',' ORDER BY a::text) FROM unnest(d.datacl) a), '') FROM pg_database d WHERE d.datname = '$1'"
}

# role_summary_sql / membership_sql: the same summaries backup.sh records in the manifest.
readonly ROLE_SUMMARY_SQL="SELECT string_agg(rolname || ':' || concat_ws(',', 'login=' || rolcanlogin, 'super=' || rolsuper, 'createdb=' || rolcreatedb, 'createrole=' || rolcreaterole, 'replication=' || rolreplication, 'bypassrls=' || rolbypassrls, 'inherit=' || rolinherit), ';' ORDER BY rolname) FROM pg_roles WHERE rolname !~ '^pg_'"
readonly MEMBERSHIP_SQL="SELECT coalesce(string_agg(m.rolname || '>' || g.rolname, ';' ORDER BY m.rolname, g.rolname), '') FROM pg_auth_members a JOIN pg_roles m ON m.oid = a.member JOIN pg_roles g ON g.oid = a.roleid WHERE m.rolname !~ '^pg_' AND g.rolname !~ '^pg_'"

# fingerprint_sql <repo dir>: FINGERPRINT_SQL taken verbatim from scripts/v14_6b2_restore_verify.sh.
fingerprint_sql() {
    python3 -I -c '
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r"^FINGERPRINT_SQL=\"(.*?)\"\n", text, re.S | re.M)
if not m:
    sys.exit("FINGERPRINT_SQL not found")
print(m.group(1).replace("\\\"", "\""))' "$1/scripts/v14_6b2_restore_verify.sh"
}
