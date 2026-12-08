#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — end-to-end backup -> restore verification on an EPHEMERAL CI runner.
#
#   sudo env AEGIS_CI_KEEP_STACK=1 deploy/cloud/ci/install-check.sh     (leaves the stack running)
#   sudo deploy/cloud/ci/backup-check.sh                                  (GitHub Actions only)
#
# Real: the stack installed by install_cloud_demo.sh (PostgreSQL 17 with 0001-0018, API, frontend,
# edge), deploy/cloud/backup.sh, deploy/cloud/restore-verify.sh with a temporary PostgreSQL 17 and
# the unchanged scripts/v14_6b2_restore_verify.sh. Failures are real too: a docker wrapper that
# makes pg_dump / pg_dumpall exit non-zero, a 64 KiB tmpfs (no space, real ENOSPC), a damaged dump,
# a wrong sha256, a restore that fails inside the temporary server. After every failure the
# production containers (IDs, start times, restarts), databases, roles, owners/ACLs, migrations
# and per-table row counts must be exactly as before, and no secret may reach argv, logs, the
# backup metadata or the evidence.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BACKUP_SH="$ROOT/deploy/cloud/backup.sh"
VERIFY_SH="$ROOT/deploy/cloud/restore-verify.sh"
BACKUP_ROOT=/var/backups/aegis-nexus/cloud
FAILED=0

[[ "$(id -u)" == 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "refusing: GitHub Actions runners only" >&2; exit 1; }
[[ ! -e "$BACKUP_ROOT" ]] || { echo "refusing: $BACKUP_ROOT already exists" >&2; exit 1; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aegis-backup-ci.XXXXXXXX")"
WORK_ID="$(stat -c '%d:%i' "$WORK")"
SMALL="$WORK/small"
SAMPLER=""
cleanup() {
    [[ -z "$SAMPLER" ]] || kill "$SAMPLER" 2>/dev/null || true
    mountpoint -q "$SMALL" && umount "$SMALL"
    if [[ "$WORK" == "${TMPDIR:-/tmp}"/aegis-backup-ci.* && -d "$WORK" && ! -L "$WORK" \
          && "$(stat -c '%d:%i' "$WORK")" == "$WORK_ID" ]]; then
        rm -rf -- "$WORK"
    fi
}
trap cleanup EXIT

ok() { echo "PASS: $*"; }
bad() { echo "FAIL: $*"; FAILED=1; }
expect() {
    local name="$1" want="$2" got="$3"
    if [[ "$got" == "$want" ]]; then ok "$name"; else bad "$name: expected '$want', got '$got'"; fi
}
contains() {
    local name="$1" needle="$2" file="$3"
    if grep -qF -- "$needle" "$file"; then ok "$name"; else bad "$name: '$needle' not found"; tail -20 "$file"; fi
}
# run <log name> <expected exit: 0|fail> <command...>
run() {
    local name="$1" want="$2" code=0
    shift 2
    "$@" > "$WORK/$name.out" 2>&1 || code=$?
    if [[ "$want" == 0 && "$code" == 0 ]] || [[ "$want" == fail && "$code" != 0 ]]; then
        ok "$name: exit $code"
    else
        bad "$name: exit $code (expected $want)"; tail -30 "$WORK/$name.out"
    fi
}

live_sql() {
    docker exec -i aegis-postgres sh -c 'exec psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
}
FINGERPRINT_SQL="$(python3 -I -c '
import re, sys
m = re.search(r"^FINGERPRINT_SQL=\"(.*?)\"\n", open(sys.argv[1], encoding="utf-8").read(), re.S | re.M)
print(m.group(1).replace("\\\"", "\""))' "$ROOT/scripts/v14_6b2_restore_verify.sh")"
# Everything that must not change: containers, databases, roles, owners/ACLs, migrations, row counts.
production() {
    docker container inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} {{.RestartCount}} {{.State.Status}}' \
        aegis-postgres aegis-api aegis-frontend aegis-edge
    live_sql <<<"SELECT string_agg(datname, ',' ORDER BY datname) FROM pg_database"
    live_sql <<<"SELECT string_agg(rolname || ':' || rolcanlogin || rolsuper || coalesce(rolpassword, '-'), ',' ORDER BY rolname) FROM pg_authid" | sha256sum
    live_sql <<<"$FINGERPRINT_SQL"
    live_sql <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations"
    live_sql <<<"SELECT string_agg(table_name || '=' || (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM public.%I', table_name), false, true, '')))[1]::text, ',' ORDER BY table_name) FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE'" | sha256sum
}
# names <dir> [find args]: file names, sorted, on one line
names() { local dir="$1"; shift; find "$dir" -mindepth 1 -maxdepth 1 "$@" -printf '%f\n' 2>/dev/null | sort | paste -sd" "; }
backups() { names "$BACKUP_ROOT" -name 'aegis_cloud_*'; }
leftovers() { find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -name '.incomplete-*' 2>/dev/null | wc -l; }
scratch_containers() { docker ps -aq --filter label=aegis.restore-verify | wc -l; }
unchanged() { expect "$1: production unchanged" "$PRODUCTION" "$(production)"; }
latest_evidence() { find "$BACKUP_ROOT/evidence" -maxdepth 1 -name "$1.restore-verify-*.json" -printf '%T@ %p\n' | sort -n | tail -1 | cut -d" " -f2-; }
evidence_field() { python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }

PRODUCTION="$(production)"
echo "production snapshot taken: $(wc -l <<<"$PRODUCTION") lines"
expect "migrations of the installed stack" \
    "0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014,0015,0016,0017,0018" \
    "$(live_sql <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"

# ------------------------------------------------------------------ docker wrapper (argv log, failure injection)
mkdir -p "$WORK/bin"
REAL_DOCKER="$(command -v docker)"
# Every docker call of every scenario goes through this wrapper: its argv is logged (checked for
# secrets below), and with FAIL_TOOL=pg_dump|pg_dumpall the real tool runs with an invalid option.
cat > "$WORK/bin/docker" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$WORK/docker-argv.log"
args=()
for a in "\$@"; do
    if [[ -n "\${FAIL_TOOL:-}" && "\$a" == *"exec \$FAIL_TOOL "* ]]; then a="\${a/exec \$FAIL_TOOL /exec \$FAIL_TOOL --aegis-injected-failure }"; fi
    args+=("\$a")
done
exec "$REAL_DOCKER" "\${args[@]}"
SH
chmod 0755 "$WORK/bin/docker"
export PATH="$WORK/bin:$PATH"

# ------------------------------------------------------------------ best-effort /proc argv sampler (all processes)
( while :; do
      for f in /proc/[0-9]*/cmdline; do { tr '\0' ' ' < "$f"; echo; } 2>/dev/null; done >> "$WORK/argv.log"
      sleep 0.05
  done ) &
SAMPLER=$!

# ------------------------------------------------------------------ 1. success: backup -> restore verification
run backup 0 bash "$BACKUP_SH"
BACKUP_NAME="$(backups)"
if [[ "$BACKUP_NAME" =~ ^aegis_cloud_[0-9]{8}T[0-9]{6}Z_[0-9a-f]{12}$ ]]; then ok "one backup: $BACKUP_NAME"; else bad "expected one backup, got '$BACKUP_NAME'"; fi
B="$BACKUP_ROOT/$BACKUP_NAME"
expect "backup files" "SHA256SUMS aegis_nexus.dump files.tar manifest.json roles.sql" "$(names "$B")"
expect "modes: root 0700, backup 0700, files 0600" "700 700 600 600 600 600 600" \
    "$(stat -c '%a' "$BACKUP_ROOT" "$B" "$B"/SHA256SUMS "$B"/aegis_nexus.dump "$B"/files.tar "$B"/manifest.json "$B"/roles.sql | xargs)"
expect "no .incomplete directory left" 0 "$(leftovers)"
if ( cd "$B" && sha256sum --check --strict SHA256SUMS ) > "$WORK/sha.out" 2>&1; then ok "sha256sum --check --strict"; else bad "sha256sum --check"; fi
expect "release commit in the manifest" "$(git -C /opt/aegis-nexus rev-parse HEAD)" "$(evidence_field "$B/manifest.json" release_commit)"
expect "dump made with owners and ACLs (no --no-owner/--no-acl)" "" "$(grep -E -- '--no-owner|--no-acl' "$BACKUP_SH" | grep -v '^#' || true)"
if grep -qiE "PASSWORD|SCRAM-SHA-256|md5[0-9a-f]{32}" "$B/roles.sql"; then bad "roles.sql carries password material"; else ok "roles.sql has no password material"; fi
unchanged "after backup"

run restore-verify 0 bash "$VERIFY_SH" "$B"
contains "restore-verify PASS" "RESTORE VERIFY: PASS" "$WORK/restore-verify.out"
contains "v14_6b2_restore_verify.sh PASS" "PASS: scripts/v14_6b2_restore_verify.sh: RESTORE VERIFY (owners and privileges): PASS" "$WORK/restore-verify.out"
contains "roles restored" "PASS: roles and memberships restored as recorded" "$WORK/restore-verify.out"
contains "owners/ACLs = live database" "owner/ACL fingerprint = live database at backup time" "$WORK/restore-verify.out"
EVIDENCE="$(latest_evidence "$BACKUP_NAME")"
expect "evidence result" PASS "$(evidence_field "$EVIDENCE" result)"
expect "evidence mode" 600 "$(stat -c '%a' "$EVIDENCE")"
expect "temporary server removed" 0 "$(scratch_containers)"
expect "temporary data directory removed" "" "$(names /var/tmp -name 'aegis-restore-verify.*')"
unchanged "after restore verification"
cp "$B/manifest.json" "$WORK/example-manifest.json"
cp "$EVIDENCE" "$WORK/example-evidence.json"

# ------------------------------------------------------------------ 2. pg_dump / pg_dumpall fail
for tool in pg_dump pg_dumpall; do
    run "fail-$tool" fail env FAIL_TOOL="$tool" bash "$BACKUP_SH"
    contains "fail-$tool: the real $tool failed" "$tool: unrecognized option" "$WORK/fail-$tool.out"
    contains "fail-$tool: backup refused" "backup: ERROR: $tool" "$WORK/fail-$tool.out"
    expect "fail-$tool: no new backup" "$BACKUP_NAME" "$(backups)"
    expect "fail-$tool: no .incomplete directory left" 0 "$(leftovers)"
    unchanged "fail-$tool"
done

# ------------------------------------------------------------------ 3. no space: refused up front, and a real ENOSPC
mkdir -p "$SMALL"
mount -t tmpfs -o size=64k,mode=0700 tmpfs "$SMALL"
run nospace-precheck fail env AEGIS_BACKUP_ROOT="$SMALL/cloud" bash "$BACKUP_SH"
contains "nospace-precheck: refused before writing" "not enough space" "$WORK/nospace-precheck.out"
expect "nospace-precheck: nothing written" "" "$(names "$SMALL/cloud")"
# a df that lies about free space, so the dump really hits ENOSPC on the 64 KiB tmpfs
mkdir -p "$WORK/dfbin"
cat > "$WORK/dfbin/df" <<'SH'
#!/bin/sh
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\nfake 99999999 0 99999999 0%% /\n'
SH
chmod 0755 "$WORK/dfbin/df"
run nospace-enospc fail env PATH="$WORK/dfbin:$PATH" AEGIS_BACKUP_ROOT="$SMALL/cloud" bash "$BACKUP_SH"
contains "nospace-enospc: write error reported" "no space left on device" "$WORK/nospace-enospc.out"
expect "nospace-enospc: no backup, no .incomplete left" "" "$(names "$SMALL/cloud")"
unchanged "nospace"
umount "$SMALL"

# ------------------------------------------------------------------ 4. damaged copies are refused
# copy <suffix>: a second backup directory with a different (valid) name
copy() {
    local name="aegis_cloud_${1}_${BACKUP_NAME##*_}"
    cp -a "$B" "$BACKUP_ROOT/$name"
    python3 -I - "$BACKUP_ROOT/$name" <<'PY'
import json, os, sys
path = os.path.join(sys.argv[1], "manifest.json")
m = json.load(open(path)); m["name"] = os.path.basename(sys.argv[1])
open(path, "w").write(json.dumps(m, indent=1, sort_keys=True) + "\n")
PY
    reseal "$BACKUP_ROOT/$name"
    echo "$BACKUP_ROOT/$name"
}
# reseal <dir>: recompute manifest file digests and SHA256SUMS (a damaged but self-consistent copy)
reseal() {
    python3 -I - "$1" <<'PY'
import hashlib, json, os, sys
d = sys.argv[1]; path = os.path.join(d, "manifest.json"); m = json.load(open(path))
for name in ("aegis_nexus.dump", "roles.sql", "files.tar"):
    data = open(os.path.join(d, name), "rb").read()
    m["files"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
open(path, "w").write(json.dumps(m, indent=1, sort_keys=True) + "\n")
PY
    ( cd "$1" && sha256sum aegis_nexus.dump roles.sql files.tar manifest.json > SHA256SUMS )
}
verify_fails() { # verify_fails <name> <dir> <expected step> <message>
    run "$1" fail bash "$VERIFY_SH" "$2"
    contains "$1: refused" "$4" "$WORK/$1.out"
    expect "$1: evidence FAIL at '$3'" "FAIL $3" \
        "$(e="$(latest_evidence "$(basename "$2")")"; echo "$(evidence_field "$e" result) $(evidence_field "$e" failed_step)")"
    expect "$1: no temporary server left" 0 "$(scratch_containers)"
    expect "$1: no temporary data directory left" "" "$(names /var/tmp -name 'aegis-restore-verify.*')"
    unchanged "$1"
}

D="$(copy 20000101T000001Z)"
printf 'X' | dd of="$D/aegis_nexus.dump" bs=1 seek=4096 conv=notrunc status=none
verify_fails wrong-sha256 "$D" integrity "sha256 mismatch"
expect "wrong-sha256: never reached the temporary server" "" "$(grep -F 'temporary PostgreSQL' "$WORK/wrong-sha256.out" || true)"

D="$(copy 20000101T000002Z)"
python3 -I -c 'import json, sys; p = sys.argv[1]; m = json.load(open(p)); m["database"]["migrations"] = "0001"; open(p, "w").write(json.dumps(m))' "$D/manifest.json"
verify_fails tampered-manifest "$D" integrity "sha256 mismatch"

D="$(copy 20000101T000003Z)"
printf 'XXXXX' | dd of="$D/aegis_nexus.dump" bs=1 seek=0 conv=notrunc status=none   # not a PGDMP archive
reseal "$D"
verify_fails corrupted-dump "$D" "dump listing" "pg_restore cannot read the dump"

# A self-consistent backup whose restore fails: the role aegis_worker is missing from roles.sql
# (and from the manifest), so pg_restore --exit-on-error stops at the first GRANT to it.
D="$(copy 20000101T000004Z)"
sed -i -e '/^CREATE ROLE aegis_worker;$/d' -e '/^ALTER ROLE aegis_worker /d' -e '/aegis_worker/d' "$D/roles.sql"
python3 -I -c 'import json, sys; p = sys.argv[1]; m = json.load(open(p)); m["roles"] = [r for r in m["roles"] if not r.startswith("aegis_worker:")]; m["memberships"] = [x for x in m["memberships"] if "aegis_worker" not in x]; open(p, "w").write(json.dumps(m, indent=1, sort_keys=True) + "\n")' "$D/manifest.json"
reseal "$D"
verify_fails restore-error "$D" restore "pg_restore failed"

expect "production still the only aegis-postgres" 1 "$(docker ps -aq --filter name='^/aegis-postgres$' | wc -l)"

# ------------------------------------------------------------------ 5. no secret in argv, logs, metadata or evidence
kill "$SAMPLER" 2>/dev/null || true; SAMPLER=""
contains "docker argv log covers the dump" "pg_dump --format=custom" "$WORK/docker-argv.log"
contains "docker argv log covers the temporary server" "run -d --name aegis-restore-verify-" "$WORK/docker-argv.log"
for secret in /opt/aegis-nexus/secrets/*; do
    value="$(cat "$secret")"
    for target in "$WORK"/*.out "$WORK/docker-argv.log" "$WORK/argv.log" "$BACKUP_ROOT"/evidence "$B/manifest.json" "$B/roles.sql" "$B/SHA256SUMS"; do
        if grep -rqF -- "$value" "$target"; then bad "secret ${secret##*/} found in ${target#"$WORK"/}"; fi
    done
done
ok "argv ($(wc -l < "$WORK/docker-argv.log") docker calls, $(sort -u "$WORK/argv.log" | wc -l) sampled command lines), logs, manifest, roles.sql and evidence checked for secret values"
if grep -rqE -- 'PGPASSWORD=|POSTGRES_PASSWORD=' "$WORK"/*.out "$BACKUP_ROOT"/evidence "$B/manifest.json"; then bad "a password variable appears"; else ok "no password variable in logs, manifest or evidence"; fi
expect "evidence carries no table data or dump" "" \
    "$(grep -lE 'INSERT INTO|COPY public\.|PGDMP' "$BACKUP_ROOT"/evidence/*.json "$B/manifest.json" || true)"
unchanged "final"

echo "---- example manifest.json (no secrets, no data)"
cat "$WORK/example-manifest.json"
echo "---- example restore evidence"
cat "$WORK/example-evidence.json"

if [[ "$FAILED" == 0 ]]; then echo "BACKUP CHECK: ALL PASSED"; else echo "BACKUP CHECK: FAILED"; exit 1; fi
