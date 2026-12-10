#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — upgrade of a finished installation on an EPHEMERAL CI runner.
#
#   sudo env AEGIS_CI_UPGRADE_BASE=<sha> deploy/cloud/ci/upgrade-check.sh        (GitHub Actions only)
#
# Installs the cloud demo at AEGIS_CI_UPGRADE_BASE (the base commit of the pull request) with the
# installer OF THAT COMMIT, puts a marker into the database, then runs the installer of this checkout
# with --upgrade (--preflight, --dry-run, the upgrade, then --verify) to the checked-out commit.
# Real: both installers, git, Docker and Compose, image builds, PostgreSQL 17, the migrations of both
# trees, the real deploy/cloud/backup.sh, the API, the frontend, the edge proxy, nginx. Doubles
# (backend/tests/fixtures/cloud_install/bin) stand in for what an Ubuntu runner cannot be or must not
# change, exactly as in install-check.sh (SELinux, NTP, DNS, free space, sockets, firewalld, systemd,
# sshd, certbot). Without a base commit, or when the base is this commit or not its ancestor, there is
# nothing to upgrade: the script says so and exits 0. Production paths again: fresh runner only.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
FIXTURES="$ROOT/backend/tests/fixtures/cloud_install/bin"
HOST=demo.aegis.test
IP=203.0.113.10
FAILED=0

BASE="${AEGIS_CI_UPGRADE_BASE:-}"
[[ "$(id -u)" == 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "refusing: this check writes /opt/aegis-nexus and /var/lib/aegis-nexus; GitHub Actions runners only" >&2; exit 1; }
for path in /opt/aegis-nexus /var/lib/aegis-nexus; do
    [[ ! -e "$path" ]] || { echo "refusing: $path already exists" >&2; exit 1; }
done
SHA="$(git -C "$ROOT" rev-parse HEAD)"
if [[ ! "$BASE" =~ ^[0-9a-f]{40}$ ]]; then echo "UPGRADE CHECK: skipped (AEGIS_CI_UPGRADE_BASE is not a commit; nothing to upgrade from)"; exit 0; fi
if [[ "$BASE" == "$SHA" ]] || ! git -C "$ROOT" merge-base --is-ancestor "$BASE" "$SHA" 2>/dev/null; then
    echo "UPGRADE CHECK: skipped (base $BASE is this commit or not its ancestor; nothing to upgrade)"; exit 0
fi

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aegis-upgrade-ci.XXXXXXXX")"
WORK_ID="$(stat -c '%d:%i' "$WORK")"
COMPOSE=(docker compose --project-directory /opt/aegis-nexus --env-file /opt/aegis-nexus/.env
         -f /opt/aegis-nexus/compose.yaml -f /opt/aegis-nexus/compose.backend.yaml -f /opt/aegis-nexus/compose.cloud.yaml)
cleanup() {
    if [[ -f /opt/aegis-nexus/.env ]]; then
        "${COMPOSE[@]}" down --timeout 10 >/dev/null 2>&1 || true
    fi
    if [[ "$WORK" == "${TMPDIR:-/tmp}"/aegis-upgrade-ci.* && -d "$WORK" && ! -L "$WORK" \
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
    if grep -qF -- "$needle" "$file"; then ok "$name"; else bad "$name: '$needle' not found"; fi
}

# ------------------------------------------------------------------ doubles for the OS level (as install-check.sh)
BIN="$WORK/bin"
mkdir -p "$BIN" "$WORK/fake" "$WORK/home" "$WORK/systemd" "$WORK/sshd" "$WORK/letsencrypt" "$WORK/backups"
for name in _fake.py getenforce timedatectl getent ss df ip firewall-cmd systemctl sshd certbot; do
    ln -s "$FIXTURES/$name" "$BIN/$name"
done
REAL_DOCKER="$(command -v docker)"
cat > "$BIN/docker" <<SH
#!/usr/bin/env bash
# The runner's Docker has no SELinux: report the option, delegate everything else.
if [[ "\$1" == info && "\$*" == *SecurityOptions* ]]; then echo '["name=seccomp,profile=default","name=selinux"]'; exit 0; fi
exec "$REAL_DOCKER" "\$@"
SH
chmod 0755 "$BIN/docker"
printf 'NAME="Rocky Linux"\nID="rocky"\nVERSION_ID="9.5"\n' > "$WORK/os-release"
mkdir -p "$WORK/firewalld/zones"
printf 'DefaultZone=public\n' > "$WORK/firewalld/firewalld.conf"
printf '{"services": ["cockpit", "dhcpv6-client", "ssh"], "ports": ["9090/tcp"]}\n' > "$WORK/firewalld/zones/public.xml"

# ------------------------------------------------------------------ the repository: base and this commit on main
git clone -q --bare "$ROOT" "$WORK/origin.git"
git -C "$WORK/origin.git" update-ref refs/heads/main "$SHA"
git -C "$ROOT" show "$BASE:install_cloud_demo.sh" > "$WORK/install_cloud_demo.base.sh"
git -C "$ROOT" show "$SHA:install_cloud_demo.sh" > "$WORK/install_cloud_demo.head.sh"
cmp -s "$WORK/install_cloud_demo.head.sh" "$ROOT/install_cloud_demo.sh" || { echo "the working tree differs from HEAD: run on a clean checkout" >&2; exit 1; }

export PATH="$BIN:$PATH"
export AEGIS_PUBLIC_HOSTNAME="$HOST" AEGIS_EXPECTED_PUBLIC_IP="$IP"
export AEGIS_REPO_URL="file://$WORK/origin.git"
export AEGIS_LOG_DIR="$WORK/log" AEGIS_LOCK_FILE="$WORK/install.lock" AEGIS_SYSTEMD_DIR="$WORK/systemd"
export AEGIS_SSHD_DROPIN_DIR="$WORK/sshd" AEGIS_OS_RELEASE="$WORK/os-release" AEGIS_LETSENCRYPT_DIR="$WORK/letsencrypt"
export AEGIS_FIREWALLD_DIR="$WORK/firewalld" AEGIS_BACKUP_ROOT="$WORK/backups"
export FAKE_STATE="$WORK/fake" FAKE_PROJECT_DIR=/opt/aegis-nexus FAKE_HOME="$WORK/home" FAKE_DNS="$IP"

run() {  # run NAME SCRIPT KEY=VALUE... --flag...: the output goes to $WORK/NAME.out
    local name="$1" script="$2" vars=() flags=() arg; shift 2
    for arg in "$@"; do
        if [[ "$arg" =~ ^[A-Z_]+= ]]; then vars+=("$arg"); else flags+=("$arg"); fi
    done
    if env "${vars[@]}" bash "$script" "${flags[@]}" > "$WORK/$name.out" 2>&1; then
        ok "$name: exit 0"
    else
        bad "$name: exit $?"; tail -80 "$WORK/$name.out"
    fi
}
psql_db() { docker exec aegis-postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' psql "$1"; }
state_value() { sed -n "s/^$1=//p" /var/lib/aegis-nexus/cloud-install/state | tail -1; }
pair() { sha256sum /opt/aegis-nexus/secrets/* /opt/aegis-nexus/.env | awk '{ print $1 }' | xargs; }

# ------------------------------------------------------------------ the stand at the BASE commit (installer of that commit)
run install-base "$WORK/install_cloud_demo.base.sh" AEGIS_RELEASE_COMMIT="$BASE"
run https-base "$WORK/install_cloud_demo.base.sh" AEGIS_RELEASE_COMMIT="$BASE" --issue-certificate --acme-staging AEGIS_ACME_EMAIL=ops@example.org
run verify-base "$WORK/install_cloud_demo.base.sh" AEGIS_RELEASE_COMMIT="$BASE" --verify
expect "the stand is installed at the base commit" "$BASE" "$(git -C /opt/aegis-nexus rev-parse HEAD)"
psql_db "COMMENT ON DATABASE aegis_nexus IS 'upgrade-check marker'" >/dev/null
postmaster_before="$(psql_db 'SELECT pg_postmaster_start_time()')"
registry_before="$(psql_db "SELECT count(*) FROM schema_migrations")"
files_before="$(pair)"
image_api_before="$(state_value image_api)"

# ------------------------------------------------------------------ read-only modes change nothing
run upgrade-preflight "$WORK/install_cloud_demo.head.sh" AEGIS_RELEASE_COMMIT="$SHA" --upgrade --preflight
run upgrade-dry-run "$WORK/install_cloud_demo.head.sh" AEGIS_RELEASE_COMMIT="$SHA" --upgrade --dry-run
contains "preflight: state is upgrade" "installation state: upgrade" "$WORK/upgrade-preflight.out"
contains "dry-run: plan printed" "DRY-RUN PLAN: UPGRADE" "$WORK/upgrade-dry-run.out"
expect "preflight and dry-run changed nothing" "$BASE" "$(git -C /opt/aegis-nexus rev-parse HEAD)"
expect "preflight and dry-run recorded nothing" "" "$(state_value upgrade_started)"

# ------------------------------------------------------------------ the upgrade itself (real backup.sh)
run upgrade "$WORK/install_cloud_demo.head.sh" AEGIS_RELEASE_COMMIT="$SHA" --upgrade
contains "upgrade: complete" "UPGRADE COMPLETE" "$WORK/upgrade.out"
contains "upgrade: backup taken first" "backup: OK $WORK/backups/aegis_cloud_" "$WORK/upgrade.out"
contains "upgrade: post-upgrade verification passed" "VERIFY: all checks passed" "$WORK/upgrade.out"
run verify-after "$WORK/install_cloud_demo.head.sh" AEGIS_RELEASE_COMMIT="$SHA" --verify
expect "checkout is the target commit" "$SHA" "$(git -C /opt/aegis-nexus rev-parse HEAD)"
expect "state: completed = target" "$SHA" "$(state_value completed)"
expect "state: previous release recorded" "$BASE" "$(state_value release_previous)"
expect "state: no unfinished upgrade" "" "$(state_value upgrade_started)"
expect "the backup of the base stand exists" "yes" "$([[ -f "$(state_value upgrade_last_backup)/aegis_nexus.dump" ]] && echo yes || echo no)"
expect "recorded image IDs = tags = running containers" "ok" \
    "$( [[ "$(state_value image_api)" == "$(docker image inspect -f '{{.Id}}' aegis-nexus-api:0.16.2-working)" \
          && "$(docker container inspect -f '{{.Image}}' aegis-api)" == "$(state_value image_api)" \
          && "$(state_value image_frontend)" == "$(docker container inspect -f '{{.Image}}' aegis-frontend)" ]] && echo ok || echo mismatch)"
expect "the previous API image is kept under its own tag" "$image_api_before" \
    "$(docker image inspect -f '{{.Id}}' "aegis-nexus-rollback/api:${BASE:0:12}")"
expect "database untouched: process not restarted" "$postmaster_before" "$(psql_db 'SELECT pg_postmaster_start_time()')"
expect "database untouched: marker kept" "upgrade-check marker" "$(psql_db "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = 'aegis_nexus'")"
expect "migrations: registry did not shrink" "ok" "$( [[ "$(psql_db 'SELECT count(*) FROM schema_migrations')" -ge "$registry_before" ]] && echo ok || echo no)"
expect "secrets and .env unchanged" "$files_before" "$(pair)"
expect "release tree: every tracked file is world-readable (non-root container users read COPY sources)" "" \
    "$(cd /opt/aegis-nexus && git ls-files -z | xargs -0 stat -c '%a %n' | awk '$1 !~ /[4567]$/' | head -5 | xargs)"
expect "only the edge publishes host ports" "aegis-edge" \
    "$(docker ps --filter name=aegis- --format '{{.Names}} {{.Ports}}' | awk '$2 ~ /->/ { print $1 }' | xargs)"
expect "https still served by the edge" "200" "$(curl -sk --noproxy '*' --resolve "$HOST:443:127.0.0.1" -o /dev/null -w '%{http_code}' "https://$HOST/")"

# ------------------------------------------------------------------ a re-run of the target installer on the upgraded stand is a no-op
started="$(docker inspect -f '{{.Name}} {{.State.StartedAt}}' aegis-postgres aegis-api aegis-frontend aegis-edge | xargs)"
run rerun "$WORK/install_cloud_demo.head.sh" AEGIS_RELEASE_COMMIT="$SHA" --issue-certificate --acme-staging AEGIS_ACME_EMAIL=ops@example.org
contains "re-run: installed" "install kind: installed" "$WORK/rerun.out"
expect "re-run: no container recreated" "$started" "$(docker inspect -f '{{.Name}} {{.State.StartedAt}}' aegis-postgres aegis-api aegis-frontend aegis-edge | xargs)"

# ------------------------------------------------------------------ logs carry no secret material
for secret in /opt/aegis-nexus/secrets/*; do
    if grep -rqF -- "$(cat "$secret")" "$WORK/log" "$WORK"/*.out; then bad "secret ${secret##*/} found in the logs"; fi
done
if grep -rqE -- '-----BEGIN [A-Z ]*PRIVATE KEY-----' "$WORK/log" "$WORK"/*.out; then bad "a private key appears in the logs"; fi
ok "logs checked for secret values and private keys"

if [[ "$FAILED" == 0 ]]; then echo "UPGRADE CHECK: ALL PASSED"; else echo "UPGRADE CHECK: FAILED"; exit 1; fi
