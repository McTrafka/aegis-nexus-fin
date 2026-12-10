#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — end-to-end run of install_cloud_demo.sh on an EPHEMERAL CI runner.
#
#   sudo deploy/cloud/ci/install-check.sh        (GitHub Actions only)
#
# Real: the installer, git, Docker and Compose, image builds, PostgreSQL 17 with migrations
# 0001-0018 and the security checks, the API, the frontend, the edge proxy, the certbot deploy
# hook, nginx, curl and openssl against the running edge. Doubles (backend/tests/fixtures/
# cloud_install/bin) stand in only for what an Ubuntu runner cannot be or must not change:
# SELinux (getenforce, `docker info` security options), NTP, DNS, free space, the listening
# sockets, firewalld, systemd, sshd and certbot (a self-signed lineage, no ACME request).
# The run uses the production paths /opt/aegis-nexus and /var/lib/aegis-nexus because the base
# compose files mount them; it therefore refuses to run anywhere but a fresh CI runner.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
FIXTURES="$ROOT/backend/tests/fixtures/cloud_install/bin"
HOST=demo.aegis.test
IP=203.0.113.10
FAILED=0

[[ "$(id -u)" == 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
[[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "refusing: this check writes /opt/aegis-nexus and /var/lib/aegis-nexus; GitHub Actions runners only" >&2; exit 1; }
for path in /opt/aegis-nexus /var/lib/aegis-nexus; do
    [[ ! -e "$path" ]] || { echo "refusing: $path already exists" >&2; exit 1; }
done

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aegis-install-ci.XXXXXXXX")"
WORK_ID="$(stat -c '%d:%i' "$WORK")"
COMPOSE=(docker compose --project-directory /opt/aegis-nexus --env-file /opt/aegis-nexus/.env
         -f /opt/aegis-nexus/compose.yaml -f /opt/aegis-nexus/compose.backend.yaml -f /opt/aegis-nexus/compose.cloud.yaml)
cleanup() {
    # AEGIS_CI_KEEP_STACK=1: leave the installed stack running for deploy/cloud/ci/backup-check.sh.
    if [[ -f /opt/aegis-nexus/.env && "${AEGIS_CI_KEEP_STACK:-0}" != 1 ]]; then
        "${COMPOSE[@]}" down --timeout 10 >/dev/null 2>&1 || true
    fi
    if [[ "$WORK" == "${TMPDIR:-/tmp}"/aegis-install-ci.* && -d "$WORK" && ! -L "$WORK" \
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

# ------------------------------------------------------------------ doubles for the OS level
BIN="$WORK/bin"
mkdir -p "$BIN" "$WORK/fake" "$WORK/home" "$WORK/systemd" "$WORK/sshd" "$WORK/letsencrypt"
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
# firewalld permanent configuration as files (the double reads and writes them like /etc/firewalld)
mkdir -p "$WORK/firewalld/zones"
printf 'DefaultZone=public\n' > "$WORK/firewalld/firewalld.conf"
printf '{"services": ["cockpit", "dhcpv6-client", "ssh"], "ports": ["9090/tcp"]}\n' > "$WORK/firewalld/zones/public.xml"

# ------------------------------------------------------------------ the release: this checkout
git clone -q --bare "$ROOT" "$WORK/origin.git"
SHA="$(git -C "$ROOT" rev-parse HEAD)"
git -C "$WORK/origin.git" update-ref refs/heads/main "$SHA"

export PATH="$BIN:$PATH"
export AEGIS_RELEASE_COMMIT="$SHA" AEGIS_PUBLIC_HOSTNAME="$HOST" AEGIS_EXPECTED_PUBLIC_IP="$IP"
export AEGIS_REPO_URL="file://$WORK/origin.git"
export AEGIS_LOG_DIR="$WORK/log" AEGIS_LOCK_FILE="$WORK/install.lock" AEGIS_SYSTEMD_DIR="$WORK/systemd"
export AEGIS_SSHD_DROPIN_DIR="$WORK/sshd" AEGIS_OS_RELEASE="$WORK/os-release" AEGIS_LETSENCRYPT_DIR="$WORK/letsencrypt"
export AEGIS_FIREWALLD_DIR="$WORK/firewalld"
export FAKE_STATE="$WORK/fake" FAKE_PROJECT_DIR=/opt/aegis-nexus FAKE_HOME="$WORK/home" FAKE_DNS="$IP"
INSTALL=(bash "$ROOT/install_cloud_demo.sh")

run() {  # run NAME [KEY=VALUE...] [--flag...]: the installer's output goes to $WORK/NAME.out
    local name="$1" vars=() flags=() arg; shift
    for arg in "$@"; do
        if [[ "$arg" =~ ^[A-Z_]+= ]]; then vars+=("$arg"); else flags+=("$arg"); fi
    done
    if env "${vars[@]}" "${INSTALL[@]}" "${flags[@]}" > "$WORK/$name.out" 2>&1; then
        ok "$name: exit 0"
    else
        bad "$name: exit $?"; tail -60 "$WORK/$name.out"
    fi
}
pair() { sha256sum /opt/aegis-nexus/secrets/* | awk '{ print $1 }' | xargs; }
started() { docker inspect -f '{{.Name}} {{.State.StartedAt}}' aegis-postgres aegis-api aegis-frontend aegis-edge | xargs; }

# ------------------------------------------------------------------ read-only modes on a fresh host
run preflight --preflight
run dry-run --dry-run
expect "preflight and dry-run created nothing" "absent absent" \
    "$([[ -e /opt/aegis-nexus ]] && echo present || echo absent) $([[ -e /var/lib/aegis-nexus ]] && echo present || echo absent)"
expect "preflight and dry-run started no container" "" "$(docker ps -aq --filter name=aegis- | xargs)"

# ------------------------------------------------------------------ install (bootstrap)
run install-bootstrap
contains "bootstrap: certificate pending" "certificate pending" "$WORK/install-bootstrap.out"
contains "bootstrap: all 19 migrations applied" "applied now: 19, already applied: 0" "$WORK/install-bootstrap.out"
contains "bootstrap: verify passed" "VERIFY: all checks passed" "$WORK/install-bootstrap.out"
expect "registry on PostgreSQL 17" "0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014,0015,0016,0017,0018" \
    "$(docker exec aegis-postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT string_agg(version, '"','"' ORDER BY version) FROM schema_migrations"')"
expect "aegis_app can log in" "t" \
    "$(docker exec aegis-postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT rolcanlogin FROM pg_roles WHERE rolname = '"'aegis_app'"'"')"
contains "bootstrap: aegis_app attributes, memberships and password login verified on PostgreSQL 17" \
    "aegis_app: LOGIN, no SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS, no memberships, password verified by a login" "$WORK/install-bootstrap.out"
contains "bootstrap: images built from the release and recorded" "(recorded)" "$WORK/install-bootstrap.out"
expect "recorded image IDs = tags = running containers" "ok" \
    "$( [[ "$(sed -n 's/^image_api=//p' /var/lib/aegis-nexus/cloud-install/state)" == "$(docker image inspect -f '{{.Id}}' aegis-nexus-api:0.16.2-working)" \
          && "$(docker container inspect -f '{{.Image}}' aegis-api)" == "$(docker image inspect -f '{{.Id}}' aegis-nexus-api:0.16.2-working)" \
          && "$(sed -n 's/^image_frontend=//p' /var/lib/aegis-nexus/cloud-install/state)" == "$(docker container inspect -f '{{.Image}}' aegis-frontend)" ]] && echo ok || echo mismatch)"
expect "secrets: owners and modes" "0:0 600 10001:10001 400 10001:10001 400" \
    "$(stat -c '%u:%g %a' /opt/aegis-nexus/secrets/postgres_admin_password /opt/aegis-nexus/secrets/app_db_password /opt/aegis-nexus/secrets/ml_fingerprint_key | xargs)"

expect "release tree: every tracked file is world-readable and every directory world-searchable (non-root users read COPY sources)" "" \
    "$(cd /opt/aegis-nexus && git ls-files -z | xargs -0 stat -c '%a %n' | awk '$1 !~ /[4567]$/' | head -5 | xargs)$(find /opt/aegis-nexus -path /opt/aegis-nexus/.git -prune -o -path /opt/aegis-nexus/secrets -prune -o -path /opt/aegis-nexus/import -prune -o -type d ! -perm -o=rx -exec printf '%s ' {} +)"
expect ".env 0600, secrets/ 0700 (not widened by the release tree umask)" "600 700" \
    "$(stat -c '%a' /opt/aegis-nexus/.env /opt/aegis-nexus/secrets | xargs)"
expect "frontend image: the nginx template is readable by the non-root nginx user (uid 101)" "readable" \
    "$(docker run --rm --user 101 --entrypoint sh aegis-nexus-frontend:0.12.1-working -c 'test -r /etc/nginx/templates/default.conf.template && echo readable' 2>&1)"

# ------------------------------------------------------------------ certificate (double) and https
run install-https --issue-certificate --acme-staging AEGIS_ACME_EMAIL=ops@example.org
contains "https: certificate installed" "ok: certificate installed" "$WORK/install-https.out"
contains "https: edge switched" "edge switched to https" "$WORK/install-https.out"
for line in "edge https / = 200" "edge https /workspace = 200" "edge /api/docs = 404" "edge /api/openapi.json = 404" \
            "http -> https redirect" "HSTS as configured (max-age 0; 0 = no header)" "TLS 1.2 accepted" "TLS 1.1 refused" \
            "served certificate = edge-tls/current/fullchain.pem" "OpenAPI digest = openapi-0.23.0-working.json (inside the container)" \
            "API version 0.16.2-working" "published ports: only aegis-edge (8080/tcp, 8443/tcp)"; do
    contains "https verify: $line" "ok: $line" "$WORK/install-https.out"
done
expect "only the edge publishes host ports" "aegis-edge" \
    "$(docker ps --filter name=aegis- --format '{{.Names}} {{.Ports}}' | awk '$2 ~ /->/ { print $1 }' | xargs)"
expect "no worker, no ollama" "" "$(docker ps -aq --filter name=aegis-ml-worker --filter name=aegis-ollama | xargs)"

# ------------------------------------------------------------------ re-run: nothing changes
secrets_before="$(pair)"; started_before="$(started)"; env_before="$(sha256sum /opt/aegis-nexus/.env)"
run install-rerun --issue-certificate --acme-staging AEGIS_ACME_EMAIL=ops@example.org
contains "re-run: installed" "install kind: installed" "$WORK/install-rerun.out"
contains "re-run: no migration applied" "applied now: 0, already applied: 19" "$WORK/install-rerun.out"
contains "re-run: certificate not requested again" "not requested again" "$WORK/install-rerun.out"
contains "re-run: images verified, not rebuilt" "images verified against the install state" "$WORK/install-rerun.out"
expect "re-run: secrets unchanged" "$secrets_before" "$(pair)"
expect "re-run: .env unchanged" "$env_before" "$(sha256sum /opt/aegis-nexus/.env)"
expect "re-run: no container recreated" "$started_before" "$(started)"
run verify --verify

# ------------------------------------------------------------------ optional: a CI scenario on the installed stand
# AEGIS_CI_AFTER_INSTALL="deploy/cloud/ci/<script> [args]": runs with the same OS doubles, then the
# installer's own --verify must pass again (deploy/cloud/ci/restore-stand-check.sh restore).
if [[ -n "${AEGIS_CI_AFTER_INSTALL:-}" ]]; then
    read -r -a hook <<<"$AEGIS_CI_AFTER_INSTALL"
    [[ "${hook[0]}" =~ ^deploy/cloud/ci/[a-z-]+\.sh$ && -f "$ROOT/${hook[0]}" ]] || { bad "AEGIS_CI_AFTER_INSTALL must name a script in deploy/cloud/ci"; exit 1; }
    if bash "$ROOT/${hook[0]}" "${hook[@]:1}" > "$WORK/after-install.out" 2>&1; then ok "after-install: ${hook[*]}"; else bad "after-install: ${hook[*]} failed"; fi
    sed 's/^/  | /' "$WORK/after-install.out"
    run verify-after-hook --verify
    contains "after-install: install_cloud_demo.sh --verify passed" "VERIFY: all checks passed" "$WORK/verify-after-hook.out"
fi

# ------------------------------------------------------------------ logs carry no secret material
for secret in /opt/aegis-nexus/secrets/*; do
    if grep -rqF -- "$(cat "$secret")" "$WORK/log" "$WORK"/*.out; then bad "secret ${secret##*/} found in the logs"; fi
done
if grep -rqE -- '-----BEGIN [A-Z ]*PRIVATE KEY-----' "$WORK/log" "$WORK"/*.out; then bad "a private key appears in the logs"; fi
ok "logs checked for secret values and private keys"

if [[ "$FAILED" == 0 ]]; then echo "INSTALL CHECK: ALL PASSED"; else echo "INSTALL CHECK: FAILED"; exit 1; fi
